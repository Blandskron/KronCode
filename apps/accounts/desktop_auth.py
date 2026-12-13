import secrets
import time
from threading import Lock

from django.contrib.auth import get_user_model, login
from django.http import Http404, HttpResponseForbidden
from django.shortcuts import render, redirect
from django.utils.cache import patch_cache_control
from django.utils.deprecation import MiddlewareMixin
from django.views.decorators.http import require_http_methods


_SCOPE_KEY = "kroncode.desktop_session"
_SESSION_KEY = "kroncode_desktop_launch"
_HANDSHAKE_PATH = "/accounts/desktop-handshake/"
_NONCE_LIFETIME = 30


class DesktopProfileError(RuntimeError):
    """El perfil seleccionado no es apto para el modo de autenticación solicitado."""


class DesktopSession:
    """Autorización en memoria de un único arranque del servidor Desktop."""

    def __init__(self, user_id, require_password):
        self.user_id = user_id
        self.require_password = require_password
        self._launch_id = secrets.token_urlsafe(32)
        self._lock = Lock()
        self._issued = False
        self._nonce = None
        self._deadline = 0.0

    def bootstrap_path(self):
        if self.require_password:
            return "/accounts/login/"
        with self._lock:
            if self._issued:
                raise RuntimeError("El código de este arranque ya se emitió.")
            self._issued = True
            self._nonce = secrets.token_urlsafe(32)
            self._deadline = time.monotonic() + _NONCE_LIFETIME
            return f"{_HANDSHAKE_PATH}#nonce={self._nonce}"

    def consume(self, candidate):
        if not isinstance(candidate, str) or len(candidate) != 43 or not candidate.isascii():
            return False
        with self._lock:
            if self._nonce is None or time.monotonic() >= self._deadline:
                self._nonce = None
                return False
            if not secrets.compare_digest(self._nonce, candidate):
                return False
            self._nonce = None
            return True

    def permits_user(self, user):
        return (
            user.is_authenticated and user.is_active and user.pk == self.user_id
            and (self.require_password or not (user.is_staff or user.is_superuser))
        )

    def mark_session(self, request):
        # Una cookie de otro arranque no debe reactivarse al autenticar al mismo usuario.
        request.session.cycle_key()
        request.session[_SESSION_KEY] = self._launch_id

    def permits_session(self, session, user):
        return session.get(_SESSION_KEY) == self._launch_id and self.permits_user(user)

    def permits_request(self, request):
        return self.permits_session(request.session, request.user)


def select_desktop_profile(username, require_password, registered_profile_id=None):
    users = get_user_model().objects
    if username:
        user = users.filter(username=username, is_active=True).first()
        if user is None:
            raise DesktopProfileError("El perfil Desktop seleccionado no existe o está inactivo.")
    elif registered_profile_id is not None:
        user = users.filter(pk=registered_profile_id, is_active=True).first()
        if user is None:
            raise DesktopProfileError("El perfil Desktop registrado no está disponible. Selecciona otro perfil local.")
    elif users.exists() or require_password:
        raise DesktopProfileError("Selecciona un perfil local con --desktop-user.")
    else:
        user = users.create_user(username="desktop")
    if require_password and not user.has_usable_password():
        raise DesktopProfileError("El perfil Desktop seleccionado necesita una contraseña local.")
    if not require_password and (user.is_staff or user.is_superuser):
        raise DesktopProfileError("Para usar un perfil administrador, activa el bloqueo por contraseña.")
    return user.pk


def desktop_session_for(request):
    return desktop_session_in_scope(getattr(request, "scope", {}))


def desktop_session_in_scope(scope):
    return scope.get(_SCOPE_KEY)


def bind_desktop_session(application, session):
    async def with_session(scope, receive, send):
        if scope["type"] in {"http", "websocket"}:
            scope = {**scope, _SCOPE_KEY: session}
        await application(scope, receive, send)

    return with_session


class DesktopSessionMiddleware(MiddlewareMixin):
    def process_request(self, request):
        session = desktop_session_for(request)
        if session is None:
            return HttpResponseForbidden("El servidor Desktop no está inicializado.")
        if request.path_info == "/api/core/ping/" and request.method in {"GET", "HEAD"}:
            return None
        if request.path_info == _HANDSHAKE_PATH:
            return None
        if request.path_info == "/accounts/login/" and session.require_password:
            return None
        if request.path_info == "/accounts/register/":
            return HttpResponseForbidden("El registro de cuentas está disponible en el modo web.")
        if not session.permits_request(request):
            return HttpResponseForbidden("Se requiere una sesión de este arranque de KronCode Desktop.")
        return None

    def process_response(self, request, response):
        patch_cache_control(response, no_store=True, private=True)
        return response


@require_http_methods(["GET", "POST"])
def desktop_handshake(request):
    session = desktop_session_for(request)
    if session is None:
        raise Http404()
    if session.require_password:
        return HttpResponseForbidden("Inicia sesión con la contraseña del perfil Desktop.")
    if request.method == "GET":
        response = render(request, "accounts/desktop_handshake.html")
        # Con `no-referrer`, WebKit envía `Origin: null` y el control de origen rechaza el enlace.
        # El código viaja en el fragmento, que nunca forma parte de Referer.
        response.headers["Referrer-Policy"] = "same-origin"
        return response

    if not session.consume(request.POST.get("nonce")):
        return HttpResponseForbidden("El código de acceso Desktop no es válido o ya se utilizó.")
    user = get_user_model().objects.filter(pk=session.user_id).first()
    if user is None or not session.permits_user(user):
        return HttpResponseForbidden("El perfil Desktop no está disponible.")
    login(request, user, backend="django.contrib.auth.backends.ModelBackend")
    session.mark_session(request)
    return redirect("profile")
