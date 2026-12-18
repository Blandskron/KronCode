from django.contrib import admin
from django.urls import path, include
from django.views.generic import RedirectView

urlpatterns = [
    path('admin/', admin.site.urls),
    path('api/core/', include('apps.core.urls')),
    path('api/projects/<int:pk>/fs/', include('apps.projects.editor_urls')),
    path('api/agents/', include('apps.agents.api_urls')),
    path('accounts/', include('apps.accounts.urls')),
    path('chat/', include('apps.chat.urls')),
    path('projects/', include('apps.projects.urls')),
    path('agents/', include('apps.agents.urls')),
    path('models/', include('apps.models_registry.urls')),
    path('audit/', include('apps.audit.urls')),
    path('runtime/', include('apps.runtime.urls')),
    path('', RedirectView.as_view(url='/chat/', permanent=False)),
]
