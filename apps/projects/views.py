from django.shortcuts import render, redirect, get_object_or_404
from django.contrib.auth.decorators import login_required
from django.contrib import messages
from django.http import HttpResponse, JsonResponse
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_POST
from django.core.exceptions import ValidationError
from apps.audit.models import AuditEvent
from apps.audit.utils import redact_secrets
from apps.audit.views import ACTION_LABELS
from apps.inference.exceptions import InferenceError
from apps.inference.gateway import InferenceGateway
from apps.models_registry.models import ModelRoleAssignment
from .forms import LayoutForm, WorkspaceForm
from .models import Workspace
from .services import WorkspaceService, FileSystemException

@login_required
def project_list(request):
    workspaces = request.user.workspaces.all()
    form = WorkspaceForm(
        request.POST if request.method == 'POST' else None,
        instance=Workspace(user=request.user),
    )
    if form.is_bound and form.is_valid():
        try:
            workspace = form.save()
        except ValidationError as exc:
            form.add_error(None, exc)
        else:
            messages.success(request, 'Workspace registrado correctamente.')
            return redirect('project_detail', workspace.pk)

    return render(request, 'projects/list.html', {'workspaces': workspaces, 'form': form})

def _crumbs(path):
    parts = [part for part in path.replace('\\', '/').split('/') if part]
    return [{'name': part, 'path': '/'.join(parts[:index])} for index, part in enumerate(parts, 1)]


def _models(user, workspace):
    """Modelo elegido para cada tarea, sin cargarlo ni contactar con su proveedor."""
    gateway = InferenceGateway(user, workspace)
    items = []
    for role in (ModelRoleAssignment.Role.AGENT, ModelRoleAssignment.Role.CHAT):
        item = {'role': role.label}
        try:
            route = gateway.route(role)
        except InferenceError as error:
            item['error'] = error.message
        else:
            item.update(
                name=route.model_name, provider=route.label, is_local=route.is_local,
                # Las conversaciones no pertenecen a un workspace: su regla sólo afecta al agente.
                blocked=role == ModelRoleAssignment.Role.AGENT and workspace.local_only and not route.is_local,
            )
        items.append(item)
    return items


@login_required
@never_cache
def project_detail(request, pk):
    """IDE de un workspace."""
    workspace = get_object_or_404(Workspace, pk=pk, user=request.user)
    current_path = request.GET.get('path', '')
    query = request.GET.get('q', '').strip()
    layout = LayoutForm.restore(workspace.layout)
    if request.GET.get('view') in dict(LayoutForm.VIEWS):
        layout.update(view=request.GET['view'], side_open=True)

    tree = results = None
    try:
        tree = WorkspaceService.get_tree(workspace, current_path)
        if query:
            results = WorkspaceService.search_text(workspace, query)
    except FileSystemException as e:
        messages.error(request, str(e))

    events = list(AuditEvent.objects.filter(user=request.user).order_by('-created_at', '-pk')[:8])
    for event in events:
        event.description = redact_secrets(event.description)
        event.action_label = ACTION_LABELS.get(event.action, event.get_action_display())

    return render(request, 'ide/workspace.html', {
        'workspace': workspace,
        'layout': layout,
        'limits': LayoutForm.LIMITS,
        'panel_views': LayoutForm.PANEL_VIEWS,
        'current_path': current_path,
        'crumbs': _crumbs(current_path),
        'tree': tree,
        'query': query,
        'results': results,
        'sessions': workspace.agentsession_set.filter(user=request.user)[:10],
        'models': _models(request.user, workspace),
        'events': events,
    })


@login_required
@require_POST
def project_layout(request, pk):
    """Guardar la disposición del IDE de un workspace."""
    workspace = get_object_or_404(Workspace, pk=pk, user=request.user)
    form = LayoutForm(request.POST)
    if not form.is_valid():
        return JsonResponse({'errors': form.errors}, status=400)
    # `update` evita validar de nuevo la carpeta, que puede no estar disponible.
    Workspace.objects.filter(pk=workspace.pk).update(layout=form.cleaned_data)
    return HttpResponse(status=204)


@login_required
@require_POST
def project_privacy(request, pk):
    """Permitir o prohibir que el contenido de un workspace salga del equipo."""
    workspace = get_object_or_404(Workspace, pk=pk, user=request.user)
    local_only = request.POST.get('local_only') != 'false'
    Workspace.objects.filter(pk=workspace.pk).update(local_only=local_only)
    if local_only:
        messages.success(request, f'«{workspace.name}» sólo usará modelos locales.')
    else:
        messages.warning(request, f'«{workspace.name}» puede enviar contenido a proveedores remotos.')
    return redirect('project_list')

@login_required
def project_delete(request, pk):
    workspace = get_object_or_404(Workspace, pk=pk, user=request.user)
    if request.method == 'POST':
        workspace.delete()
        messages.success(request, 'Workspace eliminado de KronCode.')
    return redirect('project_list')
