import asyncio
import json
import time

from asgiref.sync import sync_to_async
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.http import HttpResponseBadRequest, JsonResponse, StreamingHttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_GET, require_POST

from apps.audit.utils import redact_secrets, redact_tool_args
from apps.projects.models import Workspace
from apps.projects.services import FileSystemException
from apps.tools.permissions import OperationMode

from . import budgets
from .checkpoints import CheckpointManager
from .models import AgentEvent, AgentSession, AgentStep
from .orchestrator import AgentOrchestrator, emit
from .runner import runner

EVENT_INTERVAL = 0.3
HEARTBEAT = 15
_MAX_FEEDBACK = 4000


def _step_id(request):
    value = request.POST.get('step_id', '')
    if value.isascii() and value.isdecimal() and len(value) <= 18:
        return int(value)
    return None


@login_required
def session_list(request):
    runner.recover()
    sessions = AgentSession.objects.filter(user=request.user)
    return render(request, 'agents/list.html', {'sessions': sessions})


@login_required
def session_create(request):
    runner.recover()
    if request.method == 'POST':
        ws_id = request.POST.get('workspace_id')
        task = request.POST.get('task_description')
        if ws_id and task:
            ws = get_object_or_404(Workspace, id=ws_id, user=request.user)
            from apps.projects.context_engine.inputs import ContextInput

            try:
                mode = OperationMode(request.POST.get("mode", OperationMode.AGENT))
            except ValueError:
                return HttpResponseBadRequest("El modo de la sesión no es válido.")
            if mode == OperationMode.AUTONOMOUS:
                return HttpResponseBadRequest("No hay aislamiento verificado. Elige Agent y revisa las aprobaciones.")
            try:
                payload = ContextInput.model_validate_json(request.POST.get("context", "{}"))
            except ValueError:
                return HttpResponseBadRequest("Revisa el contexto de la tarea.")
            session = AgentSession.objects.create(
                user=request.user, workspace=ws, mode=mode, task_description=task, status="queued",
                context_options=payload.model_dump(mode="json"),
            )
            emit(session, "session_status", status="queued")
            runner.submit(session)
            return redirect('session_detail', session.id)
    return redirect('session_list')


@login_required
def session_detail(request, pk):
    runner.recover()
    session = get_object_or_404(AgentSession, pk=pk, user=request.user)
    steps = list(session.steps.order_by("created_at", "pk"))
    for step in steps:
        step.thought = redact_secrets(step.thought or "")
        step.tool_name = redact_secrets(step.tool_name or "")
        step.tool_result = redact_secrets(step.tool_result or "")
        step.rejection_feedback = redact_secrets(step.rejection_feedback or "")
        step.tool_args = redact_tool_args(step.tool_args)
        if isinstance(step.tool_args, dict):
            step.tool_args.pop("_expected_digest", None)
    last_event = session.events.order_by("-pk").values_list("pk", flat=True).first() or 0
    usage = budgets.usage(session)
    return render(request, 'agents/detail.html', {
        'session': session, 'steps': steps, 'last_event': last_event,
        'is_active': session.status in AgentSession.ACTIVE,
        'can_stop': session.status not in AgentSession.FINISHED,
        'can_rollback': session.status not in AgentSession.ACTIVE and session.checkpoints.filter(
            restored_at__isnull=True).exists(),
        'usage': usage, 'pause_label': budgets.Limit(session.pause_reason).label if session.pause_reason else "",
    })


def _owned_session(request, pk):
    # Antes de cambiar el estado: la recuperación tras un reinicio no debe pausar esta acción.
    runner.recover()
    return get_object_or_404(AgentSession, pk=pk, user=request.user, workspace__user=request.user)


@login_required
def session_approve(request, pk):
    session = _owned_session(request, pk)
    if request.method != 'POST':
        return redirect('session_detail', session.pk)
    step_id = _step_id(request)
    if step_id is not None and AgentOrchestrator.approve(session, step_id):
        runner.submit(session)
    return redirect('session_detail', session.id)


@login_required
@require_POST
def session_reject(request, pk):
    session = _owned_session(request, pk)
    step_id = _step_id(request)
    feedback = request.POST.get('feedback', '').strip()[:_MAX_FEEDBACK]
    if step_id is not None and AgentOrchestrator.reject(session, step_id, feedback):
        runner.submit(session)
    return redirect('session_detail', session.id)


@login_required
@require_POST
def session_resume(request, pk):
    session = _owned_session(request, pk)
    runner.resume(session)
    return redirect('session_detail', session.id)


@login_required
@require_POST
def session_cancel(request, pk):
    session = _owned_session(request, pk)
    if runner.cancel(session):
        messages.success(request, "Detuviste la sesión. Los cambios ya aplicados siguen en los archivos.")
    return redirect('session_detail', session.id)


@login_required
@require_POST
def api_session_cancel(request, pk):
    """`POST /api/agents/sessions/<id>/cancel/`: detiene el modelo y la herramienta en curso."""
    session = _owned_session(request, pk)
    cancelled = runner.cancel(session)
    session.refresh_from_db(fields=["status"])
    return JsonResponse({"cancelled": cancelled, "status": session.status})


@login_required
@require_POST
def session_extend(request, pk):
    session = _owned_session(request, pk)
    if not runner.extend(session):
        messages.error(request, "La sesión no está detenida por un límite.")
    return redirect('session_detail', session.id)


@login_required
@require_POST
def session_rollback(request, pk):
    """Revierte los cambios de archivo de la sesión y la cierra. Nunca pisa ediciones posteriores."""
    session = _owned_session(request, pk)
    if session.status in AgentSession.ACTIVE:
        messages.error(request, "Detén la sesión antes de revertir sus cambios.")
        return redirect('session_detail', session.id)
    try:
        result = CheckpointManager(session).rollback_session()
    except FileSystemException as exc:
        messages.error(request, f"No se pudo revertir. {exc}")
        return redirect('session_detail', session.id)
    if not result.ok:
        files = ", ".join(conflict.relative_path for conflict in result.conflicts)
        messages.error(request, f"No se revirtió nada: cambiaron después del agente {files}. Revísalos antes.")
        return redirect('session_detail', session.id)
    runner.cancel(session)
    emit(session, "session_rolled_back", files=result.restored)
    messages.success(request, f"Se revirtieron {len(result.restored)} archivos y la sesión quedó cerrada.")
    return redirect('session_detail', session.id)


def _last_event_id(request):
    value = request.headers.get("Last-Event-ID") or request.GET.get("after", "0")
    return int(value) if value.isascii() and value.isdecimal() and len(value) <= 18 else 0


@login_required
@require_GET
def session_events(request, pk):
    """Eventos de la sesión por SSE desde `Last-Event-ID`. Termina cuando el worker se detiene."""
    session = get_object_or_404(AgentSession, pk=pk, user=request.user)
    response = StreamingHttpResponse(_events(session.pk, _last_event_id(request)), content_type='text/event-stream')
    response['Cache-Control'] = 'no-cache'
    response['X-Accel-Buffering'] = 'no'
    return response


def _batch(session_id, after):
    events = list(AgentEvent.objects.filter(session_id=session_id, pk__gt=after).order_by("pk")[:200])
    status = AgentSession.objects.filter(pk=session_id).values_list("status", flat=True).first()
    return events, status


async def _events(session_id, after):
    sent = time.monotonic()
    while True:
        events, status = await sync_to_async(_batch)(session_id, after)
        for event in events:
            after = event.pk
            yield f"id: {event.pk}\nevent: {event.kind}\ndata: {json.dumps(event.payload, ensure_ascii=False)}\n\n"
            sent = time.monotonic()
        if not events and status not in AgentSession.ACTIVE:
            yield f"event: idle\ndata: {json.dumps({'status': status})}\n\n"
            return
        if time.monotonic() - sent >= HEARTBEAT:
            yield ": \n\n"
            sent = time.monotonic()
        if not events:
            await asyncio.sleep(EVENT_INTERVAL)
