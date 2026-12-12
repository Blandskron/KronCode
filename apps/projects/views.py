from django.shortcuts import render, redirect, get_object_or_404
from django.contrib.auth.decorators import login_required
from django.contrib import messages
from django.views.decorators.http import require_POST
from django.core.exceptions import ValidationError
from .forms import WorkspaceForm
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

@login_required
def project_detail(request, pk):
    workspace = get_object_or_404(Workspace, pk=pk, user=request.user)
    current_path = request.GET.get('path', '')
    query = request.GET.get('q', '')
    
    context = {
        'workspace': workspace,
        'current_path': current_path,
        'query': query,
    }

    try:
        if query:
            context['search_results'] = WorkspaceService.search_text(workspace, query)
        else:
            context['search_results'] = []
            tree = WorkspaceService.get_tree(workspace, current_path)
            context['tree'] = tree
    except FileSystemException as e:
        messages.error(request, str(e))
        context['search_results'] = []
        context['tree'] = []

    return render(request, 'projects/detail.html', context)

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
