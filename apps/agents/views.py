from django.shortcuts import render, redirect, get_object_or_404
from django.contrib.auth.decorators import login_required
from .models import AgentSession
from apps.projects.models import Workspace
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
            session = AgentSession.objects.create(
                user=request.user,
                workspace=ws,
                task_description=task
            )
            # Iniciar primera iteración
            orchestrator = AgentOrchestrator(session)
            orchestrator.run_step()
            return redirect('session_detail', session.id)
    return redirect('session_list')

@login_required
def session_detail(request, pk):
    session = get_object_or_404(AgentSession, pk=pk, user=request.user)
    return render(request, 'agents/detail.html', {'session': session})

@login_required
def session_approve(request, pk):
    session = get_object_or_404(AgentSession, pk=pk, user=request.user)
    if request.method == 'POST':
        # Hay pasos pendientes?
        pending_steps = session.steps.filter(is_approved=False)
        for step in pending_steps:
            # Si era una herramienta de edición, ejecutarla de verdad
            if step.tool_name == 'replace_file_content':
                from apps.tools.registry import registry
                tool = registry.get_tool(step.tool_name)
                args = step.tool_args
                args['workspace_id'] = session.workspace.id
                args['dry_run'] = False
                # Re-ejecutar en modo real y sobreescribir el diff por el éxito
                step.tool_result = tool['func'](args)
                
            step.is_approved = True
            step.save()
            
        session.status = 'running'
        session.save()
        
        # Correr siguiente iteración inmediatamente
        orchestrator = AgentOrchestrator(session)
        orchestrator.run_step()
        
    return redirect('session_detail', session.id)
