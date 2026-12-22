"""Ciclo del agente en 7 fases. Lo ejecuta `apps.agents.runner` fuera de la petición HTTP.

Cada llamada a `advance()` hace una unidad de trabajo: ejecutar un paso ya aprobado, pasar de
COMPRENDER a EXPLORAR o pedir al modelo la siguiente acción. Todo queda en `AgentStep` y en
`AgentEvent`, de modo que una sesión interrumpida se puede mostrar y reanudar.
"""

import re
import threading
import time
from contextlib import contextmanager

from django.db import transaction

from apps.agents import budgets
from apps.agents.budgets import Limit
from apps.agents.models import AgentEvent, AgentPlan, AgentSession, AgentStep
from apps.agents.state_machine import Phase, Signal, TransitionError, next_phase, transition
from apps.audit.utils import redact_secrets, redact_tool_args
from apps.inference.cancellation import CancellationToken
from apps.inference.contracts import ChatRequest
from apps.inference.exceptions import InferenceError
from apps.inference.gateway import InferenceGateway
from apps.projects.services import FileSystemException
from apps.runtime.tool_process import ToolCancelled, cancellation_scope
from apps.tools.permissions import ApprovalRequiredError, OperationMode
from apps.tools.registry import registry as tools_registry

MAX_CORRECTIONS = 3
VALIDATION_TOOLS = {"run_tests", "run_linter_or_build", "get_diagnostics"}
_DELTA_FLUSH = 160
_EXIT_CODE = re.compile(r"\AExit code: (-?\d+)")

PHASE_GUIDANCE = {
    Phase.EXPLORE: "Explora: lee los archivos y símbolos que necesites. Si la tarea requiere cambios, guarda un plan con write_plan.",
    Phase.PLAN: "Planifica: guarda o ajusta el plan con write_plan y después propone el primer cambio.",
    Phase.EXECUTE: "Ejecuta el plan: propone un cambio cada vez. Cuando termines los cambios, valida con run_tests, run_linter_or_build o get_diagnostics.",
    Phase.VALIDATE: "Valida: ejecuta las pruebas o diagnósticos. Si pasan, termina con TERMINADO y las evidencias.",
    Phase.CORRECT: "Corrige: la última validación falló. Analiza el error, propone la corrección y vuelve a validar.",
}
MODE_GUIDANCE = {
    OperationMode.ASK: "Modo Ask: sólo puedes leer. Responde con TERMINADO y tu respuesta.",
    OperationMode.PLAN: "Modo Plan: no puedes cambiar archivos. Explora y guarda el plan con write_plan.",
    OperationMode.AGENT: "Modo Agent: cada cambio o comando espera la aprobación de la persona.",
    OperationMode.AUTONOMOUS: "Modo Autonomous.",
}


def plan_text(plan):
    if not plan:
        return ""
    steps = "\n".join(f"{number}. {step}" for number, step in enumerate(plan["steps"], 1))
    return f"Plan vigente (revisado por la persona):\nObjetivo: {plan['objective']}\n{steps}"


def agent_context(task, history="", *, phase=Phase.EXPLORE, mode=OperationMode.AGENT, plan=None):
    from apps.projects.context_engine.repomap import count_tokens
    import json

    system_instruction = f"""Eres un Agente Autónomo de Código seguro.

Instrucciones: Si necesitas información o cambiar algo, usa una herramienta, una sola cada vez. Si has terminado, devuelve "TERMINADO: " seguido de tu conclusión y las evidencias. Si necesitas que la persona decida algo, devuelve "ESPERANDO: " seguido de la pregunta.

Fase actual: {Phase(phase).label}. {PHASE_GUIDANCE.get(Phase(phase), "")}
{MODE_GUIDANCE.get(OperationMode(mode), "")}"""

    plan_block = f"\n\n{plan_text(plan)}" if plan else ""
    user_instruction = f"""Tarea del usuario: {task}{plan_block}

Historial:
{history if history else '(sin pasos previos)'}"""

    # Pydantic repeats model and property names as titles. Keep validation
    # constraints and descriptions, but avoid spending context on these labels.
    tools = []
    for schema in tools_registry.get_all_schemas():
        function = schema["function"]
        parameters = function["parameters"]
        parameters.pop("title", None)
        for field in parameters.get("properties", {}).values():
            field.pop("title", None)
        tools.append(function)
    options = {
        "system_prompt": system_instruction,
        "instructions_tokens": count_tokens(user_instruction.replace(task, "", 1)) if task else count_tokens(user_instruction),
        "tool_schemas_tokens": count_tokens(json.dumps(tools, ensure_ascii=False)),
        "reserved_output_tokens": 500,
    }
    return user_instruction, tools, options


def emit(session, kind, **payload):
    return AgentEvent.objects.create(session=session, kind=kind, payload=payload)


def _public_args(args):
    args = redact_tool_args(args)
    if isinstance(args, dict):
        args.pop("_expected_digest", None)
    return args


LIMIT_MESSAGES = {
    Limit.ITERATIONS: "Alcancé el límite de iteraciones de la sesión.",
    Limit.TOKENS: "La siguiente llamada al modelo superaría el presupuesto de tokens.",
    Limit.COST: "La siguiente llamada al modelo superaría el presupuesto de costo.",
    Limit.TIMEOUT: "Se agotó el tiempo de trabajo de la sesión.",
    Limit.LOOP: "Estaba repitiendo la misma acción con el mismo resultado.",
}


def validation_passed(name, result):
    if name == "get_diagnostics":
        return result.strip() == "Sin errores de sintaxis."
    match = _EXIT_CODE.match(result or "")
    return bool(match) and match.group(1) == "0"


class AgentOrchestrator:
    def __init__(self, session: AgentSession, token: CancellationToken | None = None):
        self.session = session
        self.token = token or CancellationToken()
        self.gateway = InferenceGateway(session.user, session.workspace)
        self.timed_out = False

    # Bucle ---------------------------------------------------------------------------------

    def advance(self):
        """Hace una unidad de trabajo. Devuelve True si queda trabajo inmediato."""
        session = self.session
        session.refresh_from_db()
        if session.status != "running" or self.token.cancelled:
            return False
        approved = session.steps.filter(status=AgentStep.Status.APPROVED).order_by("pk").first()
        limit = budgets.check_before_step(session)
        if approved is not None:
            # Un paso ya aprobado no consume iteraciones ni tokens: sólo lo frena el tiempo.
            if limit == Limit.TIMEOUT:
                self.pause(limit)
            else:
                self.execute_step(approved)
        elif session.phase == Phase.UNDERSTAND:
            self.move(Signal.CONTEXT_READY)
        elif limit is not None:
            self.pause(limit)
        else:
            self.think()
        session.refresh_from_db(fields=["status", "phase"])
        return session.status == "running"

    def run_step(self):
        """Una iteración completa del modelo, sin worker. La usan las pruebas y las herramientas."""
        if self.session.phase == Phase.UNDERSTAND and self.session.status == "running":
            self.move(Signal.CONTEXT_READY)
        return self.advance()

    # Fases ---------------------------------------------------------------------------------

    def move(self, signal):
        session = self.session
        target = next_phase(session.phase, signal)
        previous = transition(session, target)
        if previous is not None:
            emit(session, "phase_changed", previous=previous, phase=target)
        return target

    def set_status(self, status, *, expected=None):
        query = AgentSession.objects.filter(pk=self.session.pk)
        if expected is not None:
            query = query.filter(status=expected)
        changed = query.update(status=status)
        if changed:
            self.session.status = status
            emit(self.session, "session_status", status=status)
        return bool(changed)

    def fail(self, message, code):
        AgentStep.objects.create(
            session=self.session, phase=self.session.phase, thought=message, error_code=code,
            status=AgentStep.Status.FAILED,
        )
        self.set_status("failed", expected="running")

    def pause(self, limit):
        """Detiene la sesión en `paused_budget`. La persona puede ampliar el límite o revertir."""
        session = self.session
        AgentStep.objects.create(
            session=session, phase=session.phase, thought=LIMIT_MESSAGES[limit], error_code=f"limit_{limit}",
        )
        if AgentSession.objects.filter(pk=session.pk, status="running").update(
            status="paused_budget", pause_reason=limit,
        ):
            session.refresh_from_db()
            emit(session, "budget_exceeded", limit=limit, usage=budgets.usage(session))
            emit(session, "session_status", status="paused_budget", reason=limit)

    @contextmanager
    def step_scope(self):
        """Token del paso: se cancela con la sesión o al agotar el tiempo restante. Suma el tiempo activo."""
        step = CancellationToken()
        unlink = self.token.on_cancel(step.cancel)
        timer = threading.Timer(budgets.remaining_seconds(self.session), step.cancel)
        timer.daemon = True
        timer.start()
        started = time.monotonic()
        try:
            with cancellation_scope(step):
                yield step
        finally:
            timer.cancel()
            unlink()
            budgets.record(self.session, elapsed_ms=round((time.monotonic() - started) * 1000))
            self.timed_out = step.cancelled and not self.token.cancelled

    def finish(self, summary):
        session = self.session
        self.move(Signal.FINISHED)
        validations = list(session.events.filter(kind="validation_result").values_list("payload", flat=True))
        changed = sorted(set(session.checkpoints.values_list("relative_path", flat=True)))
        plan = AgentPlan.objects.filter(session=session).values("objective", "steps").first()
        self.set_status("completed", expected="running")
        emit(session, "session_completed", summary=summary, validations=validations, files=changed, plan=plan)

    # Modelo --------------------------------------------------------------------------------

    def history(self):
        lines = []
        for step in self.session.steps.exclude(status=AgentStep.Status.PROPOSED).order_by("pk"):
            if step.thought:
                lines.append(f"Pensamiento previo: {redact_secrets(step.thought)}")
            if not step.tool_name:
                continue
            args = _public_args(step.tool_args)
            if step.status == AgentStep.Status.REJECTED:
                lines.append(
                    f"La persona rechazó {redact_secrets(step.tool_name)} con {args}. No se aplicó. "
                    f"Motivo: {redact_secrets(step.rejection_feedback) or 'sin comentario'}. Replantea el plan."
                )
                continue
            lines.append(f"Acción previa: Llamada a {redact_secrets(step.tool_name)} con {args}")
            if step.error_code == "interrupted":
                lines.append("Resultado previo: KronCode se cerró durante la acción. Comprueba su efecto antes de repetirla.")
            else:
                lines.append(f"Resultado previo: {redact_secrets(step.tool_result or '')}")
        return "\n".join(lines)

    def request(self):
        session = self.session
        plan = AgentPlan.objects.filter(session=session).values("objective", "steps").first()
        user_instruction, tools, options = agent_context(
            session.task_description, self.history(), phase=session.phase, mode=session.mode, plan=plan,
        )
        system_instruction = options["system_prompt"]
        assembly = None
        if session.context_options is not None:
            from apps.projects.context_engine import assemble_context
            from apps.projects.context_engine.inputs import ContextInput

            context = ContextInput.model_validate(session.context_options).assembly_options()
            assembly = assemble_context(
                session.workspace, session.task_description,
                gateway=self.gateway, role="agent", **options, **context,
            )
            system_instruction += "\n\n" + assembly.context_text
        request = ChatRequest(
            messages=[
                {'role': 'system', 'content': system_instruction},
                {'role': 'user', 'content': user_instruction},
            ],
            max_tokens=500,
            tools=tools,
        )

        def prepare(backend, request):
            from apps.inference.exceptions import ContextOverflowError, PrivacyPolicyViolationError
            from apps.inference.backends.base import estimate_tokens

            if assembly.destination_is_local and not getattr(backend, "is_local", True):
                raise PrivacyPolicyViolationError()
            window = backend.capabilities().context_window
            limit = window.effective if window else assembly.effective_n_ctx
            count = backend.count_tokens if getattr(backend, "is_local", True) else estimate_tokens
            used = sum(count(turn.text) + 8 for turn in request.messages)
            if used + options["tool_schemas_tokens"] + request.max_tokens > limit:
                raise ContextOverflowError()
            return request

        return request, prepare if assembly else None, options

    def think(self):
        session = self.session
        started = time.monotonic()
        text, pending, calls, tokens, error, reason = [], "", [], 0, None, "stop"
        cost = None
        try:
            request, prepare, options = self.request()
        except InferenceError as exc:
            request, error, reason = None, exc.message, "error"
        price = None
        if request is not None:
            try:
                price = budgets.pricing(session, self.gateway.route("agent"))
            except (InferenceError, ValueError):
                price = None
            prompt_estimate, completion_estimate = budgets.estimate_request(request, options["tool_schemas_tokens"])
            limit = budgets.check_before_call(session, prompt_estimate, completion_estimate, price)
            if limit is not None:
                self.pause(limit)
                return
        try:
            events = () if request is None else self._stream(request, prepare)
            for event in events:
                if event.type == "text_delta":
                    text.append(event.delta)
                    pending += event.delta
                    # Se corta en un espacio para no partir una credencial entre dos eventos.
                    cut = pending.rfind(" ") + 1 if len(pending) >= _DELTA_FLUSH else 0
                    if cut:
                        emit(session, "thought_delta", delta=pending[:cut])
                        pending = pending[cut:]
                elif event.type == "tool_call":
                    calls.append(event.call)
                elif event.type == "usage":
                    tokens = event.prompt_tokens + event.completion_tokens
                    cost = event.estimated_cost_usd
                    if cost is None and price is not None:
                        cost = price.estimate(event.prompt_tokens, event.completion_tokens)
                elif event.type == "error":
                    error = event.message
                elif event.type == "end":
                    reason = event.finish_reason
        except InferenceError as exc:
            error, reason = exc.message, "error"
        if pending:
            emit(session, "thought_delta", delta=pending)
        response_text = "".join(text).strip()
        if request is not None:
            if not tokens:
                # El backend no informó el uso: se cuenta la estimación, que tiende a contar de más.
                tokens = prompt_estimate + budgets.estimate_tokens(response_text)
            budgets.record(session, tokens=tokens, cost=cost or 0.0)
        if reason == "cancelled":
            if self.timed_out:
                self.pause(Limit.TIMEOUT)
            return
        step = AgentStep(
            session=session, phase=session.phase, thought=response_text or None, tokens_used=tokens,
            duration_ms=round((time.monotonic() - started) * 1000),
        )
        AgentSession.objects.filter(pk=session.pk).update(iterations=session.iterations + 1)
        session.iterations += 1

        if reason == "error" or error:
            step.thought = f"No se pudo consultar el modelo. {error or ''}".strip()
            step.status, step.error_code = AgentStep.Status.FAILED, "model_error"
            step.save()
            self.set_status("failed", expected="running")
        elif calls:
            # Cada paso propone una sola acción. El modelo puede pedir las demás después.
            self.propose(step, calls[0].name, calls[0].arguments)
        elif response_text.startswith("TERMINADO:"):
            step.save()
            self.finish(response_text.removeprefix("TERMINADO:").strip())
        elif budgets.repeats_text(session, response_text):
            step.save()
            self.pause(Limit.LOOP)
        elif response_text.startswith("ESPERANDO:"):
            step.status, step.is_approved = AgentStep.Status.PROPOSED, False
            step.save()
            self.set_status("waiting_approval", expected="running")
            emit(session, "tool_proposed", step=step.pk, tool=None, question=response_text)
        else:
            step.save()

    def _stream(self, request, prepare):
        with self.step_scope() as token:
            yield from self.gateway.stream_events(request, role="agent", token=token, prepare=prepare)

    # Herramientas --------------------------------------------------------------------------

    def signal_for(self, name):
        tool = tools_registry.get_tool(name) or {}
        if name in VALIDATION_TOOLS:
            return Signal.VALIDATION_STARTED
        if name == "write_plan":
            return None  # La fase cambia cuando el plan queda guardado.
        if tool.get("mutating") or tool.get("file_change"):
            return Signal.CHANGE_PROPOSED
        return None

    def propose(self, step, name, args):
        session = self.session
        step.tool_name = redact_secrets(str(name))[:100]
        try:
            normalized = tools_registry.prepare_args(name, args)
        except (ValueError, TypeError):
            normalized = args
        if budgets.repeats_call(session, name, normalized):
            # Tercera llamada idéntica con el mismo resultado: no se ejecuta.
            step.tool_args = _public_args(args) if isinstance(args, dict) else None
            step.status, step.error_code = AgentStep.Status.FAILED, "loop_detected"
            step.tool_result = "No se ejecutó: repetía la misma acción con el mismo resultado."
            step.save()
            self.pause(Limit.LOOP)
            return
        signal = self.signal_for(name)
        if signal is not None and session.mode not in (OperationMode.ASK, OperationMode.PLAN):
            try:
                step.phase = self.move(signal)
            except TransitionError:
                pass
        started = time.monotonic()
        try:
            preview = (tools_registry.get_tool(name) or {}).get("file_change", False)
            with self.step_scope():
                result = tools_registry.execute_tool(
                    name, args, workspace=session.workspace, user=session.user, session=session, preview=preview,
                )
            step.tool_args = tools_registry.prepare_args(name, args)
            if not preview:
                step.tool_result = result
                step.duration_ms = (step.duration_ms or 0) + round((time.monotonic() - started) * 1000)
                step.save()
                emit(session, "tool_executed", step=step.pk, tool=step.tool_name, args=step.tool_args,
                     result=str(result)[:4000], ok=True)
                self.after_tool(step, name, result)
                return
            step.tool_result, digest = result
            step.tool_args["_expected_digest"] = digest
        except ApprovalRequiredError as exc:
            step.tool_args = exc.validated
            step.tool_result = str(exc)
        except ToolCancelled as exc:
            self.stopped(step, exc)
            return
        except (FileSystemException, OSError, ValueError) as exc:
            step.tool_result = redact_secrets(f"Error: {exc}")
            step.status, step.error_code = AgentStep.Status.FAILED, "tool_error"
            step.save()
            emit(session, "tool_executed", step=step.pk, tool=step.tool_name, result=step.tool_result, ok=False)
            return
        step.status, step.is_approved = AgentStep.Status.PROPOSED, False
        step.save()
        self.set_status("waiting_approval", expected="running")
        emit(session, "tool_proposed", step=step.pk, tool=step.tool_name, args=step.tool_args,
             preview=(step.tool_result or "")[:8000])

    def stopped(self, step, exc):
        """La herramienta se detuvo por cancelación o por tiempo: su árbol de procesos ya terminó."""
        step.tool_result = str(exc) if not self.timed_out else "La herramienta se detuvo al agotarse el tiempo de la sesión."
        step.status = AgentStep.Status.FAILED
        step.error_code = "timeout" if self.timed_out else "cancelled"
        if step.pk:
            step.save(update_fields=["tool_result", "status", "error_code"])
        else:
            step.save()
        emit(self.session, "tool_executed", step=step.pk, tool=step.tool_name, result=step.tool_result, ok=False)
        if self.timed_out:
            self.pause(Limit.TIMEOUT)

    def execute_step(self, step):
        """Ejecuta un paso aprobado. Si no tiene herramienta, sólo lo da por respondido."""
        session = self.session
        if not AgentStep.objects.filter(pk=step.pk, status=AgentStep.Status.APPROVED).update(
            status=AgentStep.Status.EXECUTING,
        ):
            return
        if not step.tool_name:
            AgentStep.objects.filter(pk=step.pk).update(status=AgentStep.Status.DONE)
            return
        args = dict(step.tool_args) if isinstance(step.tool_args, dict) else {}
        digest = args.pop("_expected_digest", None)
        started = time.monotonic()
        ok = True
        try:
            with self.step_scope():
                result = tools_registry.execute_tool(
                    step.tool_name, args, workspace=session.workspace, user=session.user,
                    session=session, approved=True, expected_digest=digest, step=step,
                )
        except ToolCancelled as exc:
            self.stopped(step, exc)
            return
        except (FileSystemException, ValueError) as exc:
            result, ok = f"Error: {exc}", False
        step.tool_result = result
        step.status = AgentStep.Status.DONE if ok else AgentStep.Status.FAILED
        step.error_code = "" if ok else "tool_error"
        step.duration_ms = round((time.monotonic() - started) * 1000)
        step.save(update_fields=["tool_result", "status", "error_code", "duration_ms"])
        emit(session, "tool_executed", step=step.pk, tool=step.tool_name, args=_public_args(step.tool_args),
             result=str(result)[:4000], ok=ok)
        if ok:
            self.after_tool(step, step.tool_name, result)

    def after_tool(self, step, name, result):
        session = self.session
        if name == "write_plan":
            plan = AgentPlan.objects.filter(session=session).values("objective", "steps").first()
            emit(session, "plan_updated", step=step.pk, plan=plan)
            if session.mode == OperationMode.PLAN:
                self.finish("Plan listo para revisar.")
            elif session.mode != OperationMode.ASK:
                self.move(Signal.PLAN_WRITTEN)
            return
        if name not in VALIDATION_TOOLS or session.mode in (OperationMode.ASK, OperationMode.PLAN):
            return
        passed = validation_passed(name, str(result))
        emit(session, "validation_result", step=step.pk, tool=name, passed=passed)
        if passed:
            AgentSession.objects.filter(pk=session.pk).update(corrections=0)
            session.corrections = 0
            return
        with transaction.atomic():
            AgentSession.objects.filter(pk=session.pk).update(corrections=session.corrections + 1)
            session.corrections += 1
        if session.corrections > MAX_CORRECTIONS:
            self.fail("La validación falló demasiadas veces seguidas. Revisa los cambios.", "too_many_corrections")
            return
        self.move(Signal.VALIDATION_FAILED)

    # Decisiones humanas --------------------------------------------------------------------

    @staticmethod
    def approve(session, step_id):
        """Aprueba un paso pendiente. El worker lo ejecuta. Devuelve False si ya no estaba pendiente."""
        with transaction.atomic():
            updated = AgentStep.objects.filter(
                pk=step_id, session=session, status=AgentStep.Status.PROPOSED,
                session__status="waiting_approval",
            ).update(status=AgentStep.Status.APPROVED, is_approved=True)
            if not updated or not AgentSession.objects.filter(
                pk=session.pk, status="waiting_approval",
            ).update(status="queued"):
                transaction.set_rollback(True)
                return False
        emit(session, "step_approved", step=step_id)
        return True

    @staticmethod
    def reject(session, step_id, feedback):
        """Rechaza un paso pendiente sin aplicarlo y vuelve a PLANIFICAR con el motivo."""
        with transaction.atomic():
            updated = AgentStep.objects.filter(
                pk=step_id, session=session, status=AgentStep.Status.PROPOSED,
                session__status="waiting_approval",
            ).update(status=AgentStep.Status.REJECTED, rejection_feedback=redact_secrets(feedback)[:4000])
            if not updated or not AgentSession.objects.filter(
                pk=session.pk, status="waiting_approval",
            ).update(status="queued"):
                transaction.set_rollback(True)
                return False
        session.refresh_from_db(fields=["phase", "status"])
        emit(session, "step_rejected", step=step_id, feedback=redact_secrets(feedback)[:4000])
        try:
            target = next_phase(session.phase, Signal.REJECTED)
            previous = transition(session, target)
            if previous is not None:
                emit(session, "phase_changed", previous=previous, phase=target)
        except TransitionError:
            pass
        return True


AgentOrchestrator.prepare_tool_step = AgentOrchestrator.propose
