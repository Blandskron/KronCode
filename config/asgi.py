"""
ASGI config for config project.

It exposes the ASGI callable as a module-level variable named ``application``.
Las conexiones WebSocket de terminal (`/ws/projects/<id>/terminal/`) se atienden
antes de Django, que sólo sirve HTTP.

For more information on this file, see
https://docs.djangoproject.com/en/5.2/howto/deployment/asgi/
"""

import os

from django.core.asgi import get_asgi_application

os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'config.settings')

django_application = get_asgi_application()

from apps.core.middleware import guard_local_asgi
from apps.core.static_asgi import serve_local_static
from apps.runtime.terminal import terminal_router


def build_application(*, supervisor=None):
    """Aplicación local completa; `supervisor` custodia las shells de terminal."""
    return guard_local_asgi(serve_local_static(terminal_router(django_application, supervisor=supervisor)))


application = build_application()
