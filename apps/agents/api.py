"""API JSON del Panel Agéntico (`/api/agents/`). Las mismas acciones que la página de la sesión."""

import json

from django.contrib.auth.decorators import login_required
from django.http import JsonResponse
from django.shortcuts import get_object_or_404
from django.views.decorators.http import require_GET, require_POST

from apps.projects.models import Workspace
from apps.projects.services import FileSystemException
from apps.tools.permissions import OperationMode

from . import panel
from .models import AgentSession, AgentStep
from .orchestrator import AgentOrchestrator, emit
from .panel import PanelError
from .runner import runner

_MAX_BODY = 512 * 1024
_MAX_FEEDBACK = 4000


def _error(message, status=400, **extra):
    return JsonResponse({"error": message, **extra}, status=status)


def _body(request):
    if len(request.body) > _MAX_BODY:
        raise PanelError("La petición es demasiado grande.")
    try:
        data = json.loads(request.body or b"{}")
    except ValueError as exc:
        raise PanelError("La petición no es JSON válido.") from exc
    if not isinstance(data, dict):
        raise PanelError("La petición debe ser un objeto JSON.")
    return data


def _id(value):
    text = str(value)
    return int(text) if text.isascii() and text.isdecimal() and len(text) <= 18 else None


def _session(request, pk):
    # Antes de cambiar el estado: la recuperación tras un reinicio no debe pausar esta acción.
    runner.recover()
    return get_object_or_404(AgentSession, pk=pk, user=request.user, workspace__user=request.user)


def _step(session, value):
    step_id = _id(value)
    if step_id is None:
        raise PanelError("Indica el paso.")
    return get_object_or_404(AgentStep, pk=step_id, session=session)


def _snapshot(session, status=200, **extra):
    return JsonResponse({"session": panel.snapshot(session), **extra}, status=status)


def _handled(view):
    def wrapper(request, *args, **kwargs):
        try:
            return view(request, *args, **kwargs)
        except PanelError as exc:
            return _error(str(exc), 409)
    wrapper.__name__ = view.__name__
    wrapper.__doc__ = view.__doc__
    return wrapper


@login_required
@require_POST
@_handled
def create(request):
    """Crea una sesión con la tarea, el modo y el contexto del panel."""
    from apps.projects.context_engine.inputs import ContextInput

    data = _body(request)
    workspace = get_object_or_404(Workspace, pk=_id(data.get("workspace_id", "")) or 0, user=request.user)
    task = str(data.get("task_description", "")).strip()
    if not task or len(task) > 20_000:
        return _error("Describe la tarea para el agente.")
    try:
        mode = OperationMode(data.get("mode", OperationMode.AGENT))
    except ValueError:
        return _error("El modo de la sesión no es válido.")
    if mode == OperationMode.AUTONOMOUS:
        return _error("No hay aislamiento verificado. Elige Agent y revisa las aprobaciones.")
    try:
        context = ContextInput.model_validate(data.get("context") or {})
    except ValueError:
        return _error("Revisa el contexto de la tarea.")
    runner.recover()
    session = AgentSession.objects.create(
        user=request.user, workspace=workspace, mode=mode, task_description=task, status="queued",
        context_options=context.model_dump(mode="json"),
    )
    emit(session, "session_status", status="queued")
    runner.submit(session)
    return _snapshot(session, 201)


@login_required
@require_GET
def detail(request, pk):
    session = get_object_or_404(AgentSession, pk=pk, user=request.user)
    return _snapshot(session)


@login_required
@require_POST
@_handled
def approve(request, pk):
    session = _session(request, pk)
    step = _step(session, _body(request).get("step_id", ""))
    if not AgentOrchestrator.approve(session, step.pk):
        raise PanelError("Este paso ya no espera aprobación.")
    runner.submit(session)
    return _snapshot(session)


@login_required
@require_POST
@_handled
def reject(request, pk):
    session = _session(request, pk)
    data = _body(request)
    step = _step(session, data.get("step_id", ""))
    feedback = str(data.get("feedback", "")).strip()[:_MAX_FEEDBACK]
    if not AgentOrchestrator.reject(session, step.pk, feedback):
        raise PanelError("Este paso ya no espera aprobación.")
    runner.submit(session)
    return _snapshot(session)


@login_required
@require_POST
def cancel(request, pk):
    """`POST /api/agents/sessions/<id>/cancel/`: detiene el modelo y la herramienta en curso.

    Responde sólo el estado, sin esperar al worker que se está deteniendo; el panel lee el resto después.
    """
    session = _session(request, pk)
    cancelled = runner.cancel(session)
    session.refresh_from_db(fields=["status"])
    return JsonResponse({"cancelled": cancelled, "status": session.status})


@login_required
@require_POST
@_handled
def resume(request, pk):
    session = _session(request, pk)
    if session.status != "paused_recoverable":
        raise PanelError("La sesión no está en pausa.")
    runner.resume(session)
    return _snapshot(session)


@login_required
@require_POST
@_handled
def extend(request, pk):
    session = _session(request, pk)
    if not runner.extend(session):
        raise PanelError("La sesión no está detenida por un límite.")
    return _snapshot(session)


@login_required
@require_POST
@_handled
def rollback(request, pk):
    """Restaura desde un paso (incluido) o toda la sesión. Si alguien editó después, no cambia nada."""
    session = _session(request, pk)
    data = _body(request)
    step = _step(session, data["step_id"]) if data.get("step_id") not in (None, "") else None
    try:
        result = panel.restore(session, step)
    except FileSystemException as exc:
        raise PanelError(f"No se pudo restaurar. {exc}") from exc
    if not result.ok:
        conflicts = [{"path": item.relative_path, "reason": item.reason, "diff": item.diff} for item in result.conflicts]
        return _error("No se restauró nada: algunos archivos cambiaron después del agente.", 409,
                      conflicts=conflicts, session=panel.snapshot(session))
    if step is None:
        runner.cancel(session)
    return _snapshot(session, restored=result.restored)


@login_required
@require_GET
@_handled
def change(request, pk, step_id):
    """Texto actual y propuesto (o anterior y aplicado) de un paso, para el Diff Editor."""
    session = get_object_or_404(AgentSession, pk=pk, user=request.user, workspace__user=request.user)
    step = get_object_or_404(AgentStep, pk=step_id, session=session)
    return JsonResponse(panel.step_change(session, step))


@login_required
@require_POST
@_handled
def plan(request, pk):
    session = _session(request, pk)
    data = _body(request)
    panel.save_plan(session, data.get("objective"), data.get("steps"))
    return _snapshot(session)


@login_required
@require_POST
@_handled
def execute_plan(request, pk):
    """Ejecuta en modo Agent el plan revisado de una sesión Plan."""
    session = _session(request, pk)
    data = _body(request)
    created = panel.execute_plan(session, data.get("objective"), data.get("steps"), str(data.get("comment", "")))
    runner.submit(created)
    return _snapshot(created, 201)
