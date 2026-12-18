"""Worker del agente: ejecuta las sesiones en hilos de fondo del proceso de KronCode.

El modelo local vive en este proceso (`apps.inference.gateway.engine`), así que el agente comparte
el modelo cargado con el chat en lugar de cargar otra copia. Las vistas sólo cambian el estado y
encolan; nunca esperan al modelo ni a una herramienta.

- Sólo una sesión que puede cambiar archivos (`Agent`, `Autonomous`) trabaja a la vez en cada
  workspace. Las demás esperan `En cola`.
- Al arrancar, una sesión que quedó `queued` o `running` pasa a `paused_recoverable`. Un paso
  aprobado que no llegó a ejecutarse vuelve a pedir aprobación, y uno que se estaba ejecutando
  queda con error `interrupted`. Nada mutante se ejecuta sin una nueva confirmación.
"""

import logging
from collections import defaultdict
from threading import Lock, Thread

from django.db import connections, transaction

from apps.inference.cancellation import CancellationToken
from apps.tools.permissions import OperationMode

from .models import AgentSession, AgentStep
from .orchestrator import AgentOrchestrator, emit

logger = logging.getLogger(__name__)
MUTATING_MODES = (OperationMode.AGENT, OperationMode.AUTONOMOUS)


class AgentRunner:
    def __init__(self, *, threaded=True):
        self.threaded = threaded
        self._lock = Lock()
        self._jobs = {}
        self._workspaces = defaultdict(Lock)
        self._recovered = False

    # Operaciones ---------------------------------------------------------------------------

    def submit(self, session):
        """Encola una sesión en estado `queued`. Devuelve False si ya tiene un worker."""
        with self._lock:
            if session.pk in self._jobs:
                return False
            token = self._jobs[session.pk] = CancellationToken()
        # Después de registrarla: la recuperación sólo pausa sesiones sin worker.
        self.recover()
        if self.threaded:
            Thread(target=self._thread, args=(session.pk, token), name=f"agent-{session.pk}", daemon=True).start()
        else:
            self._thread(session.pk, token, close=False)
        return True

    def resume(self, session):
        """Reanuda una sesión en pausa. Si tiene un paso pendiente, vuelve a pedir su aprobación."""
        self.recover()
        pending = session.steps.filter(status=AgentStep.Status.PROPOSED).exists()
        target = "waiting_approval" if pending else "queued"
        if not AgentSession.objects.filter(pk=session.pk, status="paused_recoverable").update(status=target):
            return False
        emit(session, "session_status", status=target)
        if not pending:
            session.status = target
            self.submit(session)
        return True

    def cancel(self, session):
        """Detiene la sesión: el modelo y el árbol de procesos de la herramienta activa paran al momento."""
        with self._lock:
            token = self._jobs.get(session.pk)
        if token is not None:
            token.cancel()
        with transaction.atomic():
            updated = AgentSession.objects.filter(pk=session.pk).exclude(
                status__in=AgentSession.FINISHED,
            ).update(status="cancelled")
            if updated:
                AgentStep.objects.filter(
                    session=session, status__in=[AgentStep.Status.PROPOSED, AgentStep.Status.APPROVED],
                ).update(status=AgentStep.Status.FAILED, error_code="cancelled", is_approved=False)
        if updated:
            emit(session, "session_status", status="cancelled")
        return bool(updated)

    def extend(self, session):
        """Amplía el límite alcanzado y reanuda."""
        from .budgets import extend

        if not extend(session):
            return False
        emit(session, "session_status", status="queued", reason="budget_extended")
        self.submit(session)
        return True

    def is_active(self, session_id):
        with self._lock:
            return session_id in self._jobs

    def recover(self):
        """Deja en pausa lo que estaba en curso cuando KronCode se cerró."""
        with self._lock:
            if self._recovered:
                return
            self._recovered = True
            running = set(self._jobs)
        stale = list(AgentSession.objects.filter(status__in=AgentSession.ACTIVE).exclude(pk__in=running))
        for session in stale:
            with transaction.atomic():
                steps = AgentStep.objects.filter(session=session)
                steps.filter(status=AgentStep.Status.EXECUTING).update(
                    status=AgentStep.Status.FAILED, error_code="interrupted",
                    tool_result="KronCode se cerró durante la acción. Comprueba su efecto antes de repetirla.",
                )
                steps.filter(status=AgentStep.Status.APPROVED).update(
                    status=AgentStep.Status.PROPOSED, is_approved=False,
                )
                updated = AgentSession.objects.filter(
                    pk=session.pk, status__in=AgentSession.ACTIVE,
                ).update(status="paused_recoverable")
            if updated:
                emit(session, "session_status", status="paused_recoverable", reason="restart")

    # Interno -------------------------------------------------------------------------------

    def _thread(self, session_id, token, close=True):
        requeue = False
        try:
            self._run(session_id, token)
        except Exception:
            logger.exception("Fallo inesperado del worker del agente.")
            AgentSession.objects.filter(pk=session_id, status__in=AgentSession.ACTIVE).update(status="failed")
        finally:
            with self._lock:
                self._jobs.pop(session_id, None)
            # Una aprobación pudo llegar mientras el worker terminaba: no se queda en cola sin worker.
            requeue = not token.cancelled and AgentSession.objects.filter(pk=session_id, status="queued").exists()
            if close:
                connections.close_all()
        if requeue:
            self.submit(AgentSession.objects.get(pk=session_id))

    def _run(self, session_id, token):
        session = AgentSession.objects.select_related("workspace", "user").get(pk=session_id)
        lock = self._workspaces[session.workspace_id] if session.mode in MUTATING_MODES else None
        if lock is not None and not lock.acquire(blocking=False):
            emit(session, "session_status", status="queued", reason="workspace_busy")
            while not lock.acquire(timeout=0.2):
                if token.cancelled:
                    return
        try:
            if not AgentSession.objects.filter(pk=session_id, status="queued").update(status="running"):
                return
            session.status = "running"
            emit(session, "session_status", status="running")
            orchestrator = AgentOrchestrator(session, token)
            while not token.cancelled and orchestrator.advance():
                pass
        finally:
            if lock is not None:
                lock.release()


runner = AgentRunner()
