from django.shortcuts import render, redirect
from django.contrib.auth.decorators import login_required
from django.contrib.auth.forms import UserCreationForm
from django.contrib import messages

from apps.tools.registry import registry as tools_registry

@login_required
def profile(request):
    threads = request.user.threads.all()[:5]
    tools = tools_registry.get_all_schemas()
    
    return render(request, 'accounts/profile.html', {
        'user': request.user,
        'threads': threads,
        'tools': tools
    })

def register(request):
    if request.method == 'POST':
        form = UserCreationForm(request.POST)
        if form.is_valid():
            form.save()
            messages.success(request, 'Cuenta creada exitosamente. Ahora puedes iniciar sesión.')
            return redirect('login')
    else:
        form = UserCreationForm()
    return render(request, 'accounts/register.html', {'form': form})
