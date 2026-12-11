from django.shortcuts import render, redirect
from django.contrib.auth.decorators import login_required
from django.contrib.auth import views as auth_views
from django.contrib import messages
from django.http import JsonResponse
from django.urls import reverse_lazy
from django.views.decorators.http import require_POST

from apps.tools.registry import registry as tools_registry
from .desktop_auth import desktop_session_for
from .forms import RegistrationForm, ThemeForm
from .models import UserPreferences


class LoginView(auth_views.LoginView):
    template_name = 'accounts/login.html'

    def get_context_data(self, **kwargs):
        return {**super().get_context_data(**kwargs), 'desktop_login': desktop_session_for(self.request) is not None}

    def form_valid(self, form):
        desktop = desktop_session_for(self.request)
        if desktop is not None and (not desktop.require_password or not desktop.permits_user(form.get_user())):
            form.add_error(None, 'La cuenta no corresponde al perfil de KronCode Desktop.')
            return self.form_invalid(form)
        response = super().form_valid(form)
        if desktop is not None:
            desktop.mark_session(self.request)
        messages.success(self.request, 'Sesión iniciada.')
        return response


class LogoutView(auth_views.LogoutView):
    next_page = 'login'

    def post(self, request, *args, **kwargs):
        response = super().post(request, *args, **kwargs)
        messages.success(request, 'Sesión cerrada.')
        return response


class PasswordChangeView(auth_views.PasswordChangeView):
    template_name = 'accounts/password_change.html'
    success_url = reverse_lazy('account_settings')

    def form_valid(self, form):
        response = super().form_valid(form)
        messages.success(self.request, 'Contraseña actualizada.')
        return response


@login_required
def account_settings(request):
    form = ThemeForm(instance=getattr(request.user, 'preferences', None))
    return render(request, 'accounts/settings.html', {'form': form})


@login_required
@require_POST
def save_theme(request):
    form = ThemeForm(request.POST)
    if form.is_valid():
        theme = form.cleaned_data['theme']
        UserPreferences.objects.update_or_create(user=request.user, defaults={'theme': theme})
        if request.headers.get('Accept') == 'application/json':
            return JsonResponse({'theme': theme})
        messages.success(request, 'Tema actualizado.')
        return redirect('account_settings')

    if request.headers.get('Accept') == 'application/json':
        return JsonResponse({'errors': form.errors}, status=400)
    return render(request, 'accounts/settings.html', {'form': form}, status=400)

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
        form = RegistrationForm(request.POST)
        if form.is_valid():
            form.save()
            messages.success(request, 'Cuenta creada exitosamente. Ahora puedes iniciar sesión.')
            return redirect('login')
    else:
        form = RegistrationForm()
    return render(request, 'accounts/register.html', {'form': form})
