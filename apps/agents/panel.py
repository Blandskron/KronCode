"""Datos y acciones del Panel Agéntico del IDE.

El panel lee el estado completo con `snapshot()` y se actualiza con los eventos SSE de la sesión.
Todo texto del agente o de una herramienta sale redactado; el navegador lo pinta con
`textContent`, nunca como HTML.
"""

from apps.audit.utils import redact_secrets, redact_tool_args
from apps.projects import files
from apps.projects.services import FileSystemException
from apps.tools.catalog.filesystem import proposal_texts
from apps.tools.permissions import OperationMode
from apps.tools.registry import registry as tools_registry

from . import budgets
from .checkpoints import BlobStore, CheckpointManager
from .models import AgentPlan, AgentSession, AgentStep
from .orchestrator import emit
from .state_machine import Phase

FILE_TOOLS = {"create_file", "apply_patch", "delete_file", "replace_file_content"}
MAX_TEXT = 6000
MAX_STEPS = 200
MAX_PLAN_STEPS = 100
MAX_PLAN_STEP = 1000
MAX_OBJECTIVE = 4000
MAX_COMMENT = 4000


class PanelError(Exception):
    """Acción no permitida en el estado actual. El mensaje se muestra a la persona."""


def _text(value, limit=MAX_TEXT):
    text = redact_secrets(value or "")
    return text if len(text) <= limit else text[:limit] + "\n… (truncado)"


def _args(step):
    args = redact_tool_args(step.tool_args)
    if isinstance(args, dict):
        args.pop("_expected_digest", None)
    return args


def _path(step):
    return step.tool_args.get("filepath") if isinstance(step.tool_args, dict) else None


def _pending_checkpoints(session):
    return session.checkpoints.filter(restored_at__isnull=True)


def public_step(step, session, restorable):
    waiting = session.status == "waiting_approval" and step.status == AgentStep.Status.PROPOSED
    file_change = step.tool_name in FILE_TOOLS
    return {
        "id": step.pk,
        "phase": step.phase,
        "phase_label": Phase(step.phase).label if step.phase in Phase.values else "",
        "status": step.status,
        "status_label": step.get_status_display(),
        "thought": _text(step.thought),
        "tool": redact_secrets(step.tool_name or ""),
        "args": _args(step),
        "result": _text(step.tool_result),
        "feedback": _text(step.rejection_feedback, MAX_COMMENT),
        "error_code": step.error_code or "",
        "duration_ms": step.duration_ms,
        "path": _path(step) if file_change else None,
        "file_change": file_change,
        "approvable": waiting,
        "reviewable": file_change and (waiting or step.pk in restorable or step.status == AgentStep.Status.DONE),
        "restorable": step.pk in restorable and session.status not in AgentSession.ACTIVE,
        "created_at": step.created_at.isoformat(),
    }


def snapshot(session):
    """Estado completo de la sesión para pintar el panel."""
    session.refresh_from_db()
    restorable = set(_pending_checkpoints(session).exclude(step=None).values_list("step_id", flat=True))
    steps = list(session.steps.order_by("-pk")[:MAX_STEPS])[::-1]
    plan = AgentPlan.objects.filter(session=session).values("objective", "steps").first()
    inactive = session.status not in AgentSession.ACTIVE
    return {
        "id": session.pk,
        "task": _text(session.task_description, MAX_COMMENT),
        "mode": session.mode,
        "mode_label": OperationMode(session.mode).label,
        "status": session.status,
        "status_label": session.get_status_display(),
        "phase": session.phase,
        "phase_label": session.get_phase_display(),
        "phases": [{"value": value, "label": label} for value, label in Phase.choices],
        "pause_reason": session.pause_reason,
        "pause_label": budgets.Limit(session.pause_reason).label if session.pause_reason else "",
        "usage": budgets.usage(session),
        "last_event": session.events.order_by("-pk").values_list("pk", flat=True).first() or 0,
        "plan": plan,
        "steps": [public_step(step, session, restorable) for step in steps],
        "files": sorted(set(session.checkpoints.values_list("relative_path", flat=True))),
        "actions": {
            "stop": session.status not in AgentSession.FINISHED,
            "resume": session.status == "paused_recoverable",
            "extend": session.status == "paused_budget",
            "rollback": inactive and bool(restorable or _pending_checkpoints(session).exists()),
            "edit_plan": inactive and plan is not None,
            "execute_plan": inactive and plan is not None and session.mode == OperationMode.PLAN,
        },
        "detail_url": f"/agents/{session.pk}/",
    }


# Revisión del cambio --------------------------------------------------------------------------


def _decoded(blob):
    return "" if blob is None else files._decode(blob)[0]


def step_change(session, step):
    """Texto antes y después de un cambio de archivo: propuesto (se recalcula) o ya aplicado."""
    if step.tool_name not in FILE_TOOLS:
        raise PanelError("Este paso no cambia archivos.")
    path = _path(step)
    if step.status == AgentStep.Status.PROPOSED:
        args = dict(step.tool_args) if isinstance(step.tool_args, dict) else {}
        expected = args.pop("_expected_digest", None)
        try:
            texts, digest = proposal_texts(step.tool_name, tools_registry.prepare_args(step.tool_name, args), session.workspace)
        except (FileSystemException, ValueError) as exc:
            raise PanelError(f"No se pudo preparar la comparación. {exc}") from exc
        return {"path": path, "applied": False, "stale": digest != expected, **texts}
    checkpoints = list(step.checkpoints.order_by("pk"))
    if not checkpoints:
        raise PanelError("El cambio de este paso no se aplicó o ya no se conserva.")
    blobs = BlobStore(session.workspace)
    first, last = checkpoints[0], checkpoints[-1]
    try:
        original = _decoded(blobs.get(first.sha256_before) if first.existed_before else None)
        modified = _decoded(blobs.get(last.sha256_after) if last.sha256_after else None)
    except (FileSystemException, OSError) as exc:
        raise PanelError("No se pudo leer la copia guardada del cambio.") from exc
    return {
        "path": first.relative_path, "applied": True, "stale": False, "original": original, "modified": modified,
        "created": not first.existed_before, "deleted": last.sha256_after is None,
        "restored": all(item.restored_at for item in checkpoints),
    }


# Reversión ------------------------------------------------------------------------------------


def restore(session, step=None):
    """Revierte desde `step` (incluido) hasta el final, o toda la sesión. Nunca pisa ediciones posteriores."""
    if session.status in AgentSession.ACTIVE:
        raise PanelError("Detén la sesión antes de restaurar archivos.")
    result = CheckpointManager(session).rollback_session(since_step=step)
    if result.ok and result.restored:
        emit(session, "session_rolled_back", files=result.restored, step=step.pk if step else None)
        if step is not None and session.status not in AgentSession.FINISHED:
            # El agente debe saber que los archivos ya no tienen sus cambios desde ese paso.
            AgentStep.objects.create(
                session=session, phase=session.phase,
                thought=f"La persona restauró {', '.join(result.restored)} al estado anterior a uno de tus cambios. "
                        "Vuelve a leer esos archivos antes de continuar.",
            )
    return result


# Plan -----------------------------------------------------------------------------------------


def clean_plan(objective, steps):
    objective = (objective or "").strip()
    if not isinstance(steps, list):
        raise PanelError("Los pasos del plan deben ser una lista.")
    steps = [str(item).strip() for item in steps if str(item).strip()]
    if not objective or len(objective) > MAX_OBJECTIVE:
        raise PanelError(f"Escribe el objetivo del plan, con hasta {MAX_OBJECTIVE} caracteres.")
    if not steps or len(steps) > MAX_PLAN_STEPS or any(len(item) > MAX_PLAN_STEP for item in steps):
        raise PanelError(f"El plan necesita entre 1 y {MAX_PLAN_STEPS} pasos de hasta {MAX_PLAN_STEP} caracteres.")
    return objective, steps


def save_plan(session, objective, steps):
    if session.status in AgentSession.ACTIVE:
        raise PanelError("Espera a que el agente termine el plan para editarlo.")
    objective, steps = clean_plan(objective, steps)
    if not AgentPlan.objects.filter(session=session).update(objective=objective, steps=steps):
        raise PanelError("Esta sesión no tiene plan.")
    emit(session, "plan_updated", plan={"objective": objective, "steps": steps}, by="person")


def execute_plan(session, objective, steps, comment=""):
    """Crea una sesión Agent que ejecuta el plan revisado. La sesión Plan queda como estaba."""
    if session.mode != OperationMode.PLAN:
        raise PanelError("Sólo se ejecuta el plan de una sesión en modo Plan.")
    save_plan(session, objective, steps)
    plan = AgentPlan.objects.get(session=session)
    comment = (comment or "").strip()[:MAX_COMMENT]
    task = session.task_description
    if comment:
        task += f"\n\nComentarios de la persona sobre el plan: {comment}"
    created = AgentSession.objects.create(
        user=session.user, workspace=session.workspace, mode=OperationMode.AGENT, task_description=task,
        status="queued", context_options=session.context_options,
    )
    AgentPlan.objects.create(session=created, objective=plan.objective, steps=plan.steps)
    emit(created, "session_status", status="queued", source=session.pk)
    emit(session, "plan_executed", agent_session=created.pk)
    return created
