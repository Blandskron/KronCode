import os

from .settings import *  # noqa: F403
from .settings import MIDDLEWARE as WEB_MIDDLEWARE


_port = int(os.environ["KRONCODE_DESKTOP_PORT"])
if not 1 <= _port <= 65535:
    raise ValueError("El puerto Desktop debe pertenecer al rango TCP.")

DEBUG = False
ALLOWED_HOSTS = ["127.0.0.1"]
CSRF_TRUSTED_ORIGINS = [f"http://127.0.0.1:{_port}"]
SESSION_COOKIE_NAME = "kroncode_desktop_session"
SESSION_COOKIE_HTTPONLY = True
SESSION_COOKIE_SAMESITE = "Strict"
SESSION_EXPIRE_AT_BROWSER_CLOSE = True
MIDDLEWARE = [*WEB_MIDDLEWARE, "apps.accounts.desktop_auth.DesktopSessionMiddleware"]
