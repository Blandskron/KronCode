from django.shortcuts import render, redirect, get_object_or_404
from django.contrib.auth.decorators import login_required
from django.contrib import messages
from .models import Workspace
from .services import WorkspaceService, FileSystemException

@login_required
def project_list(request):
    workspaces = request.user.workspaces.all()
    if request.method == 'POST':
        name = request.POST.get('name')
        root_path = request.POST.get('root_path')
        if name and root_path:
            try:
                ws = Workspace(user=request.user, name=name, root_path=root_path)
                ws.full_clean()
                ws.save()
                messages.success(request, 'Workspace registrado correctamente.')
                return redirect('project_detail', ws.id)
            except Exception as e:
                messages.error(request, f'Error al registrar: {e}')
    
    return render(request, 'projects/list.html', {'workspaces': workspaces})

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

    if query:
        # Búsqueda
        results = WorkspaceService.search_text(workspace, query)
        context['search_results'] = results
    else:
        # Explorador de archivos
        try:
            tree = WorkspaceService.get_tree(workspace, current_path)
            context['tree'] = tree
        except FileSystemException as e:
            messages.error(request, str(e))
            context['tree'] = []

    return render(request, 'projects/detail.html', context)

@login_required
def project_delete(request, pk):
    workspace = get_object_or_404(Workspace, pk=pk, user=request.user)
    if request.method == 'POST':
        workspace.delete()
        messages.success(request, 'Workspace eliminado de Blandskron.')
    return redirect('project_list')
