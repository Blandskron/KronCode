"""
ASGI config for config project.

It exposes the ASGI callable as a module-level variable named ``application``.

For more information on this file, see
https://docs.djangoproject.com/en/5.2/howto/deployment/asgi/
"""

import os

from django.core.asgi import get_asgi_application
from apps.core.middleware import guard_local_asgi
from apps.core.static_asgi import serve_local_static

os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'config.settings')

application = guard_local_asgi(serve_local_static(get_asgi_application()))
