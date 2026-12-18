from django.http import HttpResponseBadRequest
from django.shortcuts import render, redirect, get_object_or_404
from django.contrib.auth.decorators import login_required
from apps.inference.exceptions import ContextOverflowError
from .models import AgentSession, AgentStep
from apps.projects.models import Workspace
from apps.projects.services import FileSystemException
from apps.tools.permissions import OperationMode
from apps.tools.registry import registry
from apps.audit.utils import redact_secrets, redact_tool_args
from .orchestrator import AgentOrchestrator

@login_required
def session_list(request):
    sessions = AgentSession.objects.filter(user=request.user)
    return render(request, 'agents/list.html', {'sessions': sessions})

@login_required
def session_create(request):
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
            context_options = payload.assembly_options()
            session = AgentSession.objects.create(
                user=request.user,
                workspace=ws,
                mode=mode,
                task_description=task
            )
            # Iniciar primera iteración
            orchestrator = AgentOrchestrator(session)
            try:
                orchestrator.run_step(context_options=context_options)
            except ContextOverflowError as exc:
                session.status = "failed"
                session.save(update_fields=["status"])
                AgentStep.objects.create(session=session, thought=str(exc), is_approved=True)
            return redirect('session_detail', session.id)
    return redirect('session_list')

@login_required
def session_detail(request, pk):
    session = get_object_or_404(AgentSession, pk=pk, user=request.user)
    steps = list(session.steps.order_by("created_at", "pk"))
    for step in steps:
        step.thought = redact_secrets(step.thought or "")
        step.tool_name = redact_secrets(step.tool_name or "")
        step.tool_result = redact_secrets(step.tool_result or "")
        step.tool_args = redact_tool_args(step.tool_args)
        if isinstance(step.tool_args, dict):
            step.tool_args.pop("_expected_digest", None)
    return render(request, 'agents/detail.html', {'session': session, 'steps': steps})

@login_required
def session_approve(request, pk):
    session = get_object_or_404(AgentSession, pk=pk, user=request.user, workspace__user=request.user)
    if request.method != 'POST':
        return redirect('session_detail', session.pk)
    step_id = request.POST.get('step_id', '')
    if session.status == 'waiting_approval' and step_id.isascii() and step_id.isdecimal() and len(step_id) <= 18:
        pending = session.steps.filter(pk=int(step_id), is_approved=False, session__status='waiting_approval')
        step = pending.first()
        if step is None or not pending.update(is_approved=True):
            return redirect('session_detail', session.pk)
        if step.tool_name:
            args = dict(step.tool_args) if isinstance(step.tool_args, dict) else {}
            digest = args.pop("_expected_digest", None)
            try:
                step.tool_result = registry.execute_tool(
                    step.tool_name, args, workspace=session.workspace, user=request.user,
                    session=session, approved=True, expected_digest=digest, step=step,
                )
            except (FileSystemException, ValueError) as exc:
                step.tool_result = f"Error: {exc}"
            step.save(update_fields=['tool_result'])
        session.status = 'running'
        session.save(update_fields=['status'])
        AgentOrchestrator(session).run_step()
    elif session.status == 'running' and request.POST.get('action') == 'advance':
        AgentOrchestrator(session).run_step()
    return redirect('session_detail', session.id)
