import re

from django.conf import settings
from django.http import HttpResponseForbidden
from django.http.request import validate_host
from django.utils.deprecation import MiddlewareMixin


CSP = (
    "default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; "
    "img-src 'self' data: blob:; font-src 'self' data:; "
    "connect-src 'self' ws://127.0.0.1:*; worker-src 'self' blob:; "
    "frame-ancestors 'none'; object-src 'none'; base-uri 'self'"
)
_AUTHORITY = re.compile(r"(localhost|127\.0\.0\.1)(?::([0-9]{1,5}))?", re.IGNORECASE | re.ASCII)
_SAFE_METHODS = {"GET", "HEAD", "OPTIONS", "TRACE"}
_DEFAULT_PORTS = {"http": 80, "https": 443}
_FORBIDDEN = b"Forbidden"


def _authority(value, default_port):
    match = _AUTHORITY.fullmatch(value or "")
    if not match:
        return None
    name, port_text = match.groups()
    port = int(port_text) if port_text else default_port
    if not 1 <= port <= 65535:
        return None
    return name.lower(), port


def _allowed_request(method, scheme, host, origin, server_port):
    default_port = _DEFAULT_PORTS.get(scheme)
    if default_port is None:
        return False
    authority = _authority(host, default_port)
    if authority is None or not validate_host(authority[0], settings.ALLOWED_HOSTS):
        return False
    if server_port is not None and str(authority[1]) != str(server_port):
        return False
    if method in _SAFE_METHODS:
        return True
    prefix = f"{scheme}://"
    return bool(origin and origin.startswith(prefix) and _authority(origin[len(prefix):], default_port) == authority)


class SecurityHeadersAndHostMiddleware(MiddlewareMixin):
    def process_request(self, request):
        if not _allowed_request(
            request.method, request.scheme, request.META.get("HTTP_HOST"),
            request.META.get("HTTP_ORIGIN"), request.META.get("SERVER_PORT"),
        ):
            return HttpResponseForbidden(_FORBIDDEN, content_type="text/plain")
        return None

    def process_response(self, request, response):
        if response.headers.get("Content-Type", "").split(";", 1)[0] == "text/html":
            response.headers["Content-Security-Policy"] = CSP
        return response


def guard_local_asgi(application, *, desktop_authority=None):
    async def guarded(scope, receive, send):
        if scope["type"] not in {"http", "websocket"}:
            return await application(scope, receive, send)

        headers = scope.get("headers", ())
        hosts = [value.decode("latin-1") for name, value in headers if name.lower() == b"host"]
        origins = [value.decode("latin-1") for name, value in headers if name.lower() == b"origin"]
        websocket = scope["type"] == "websocket"
        scheme = scope.get("scheme", "ws" if websocket else "http")
        scheme = {"ws": "http", "wss": "https"}.get(scheme, scheme)
        server = scope.get("server")
        method = "CONNECT" if websocket else scope["method"]
        origin = origins[0] if origins else None
        strict = desktop_authority is None or (
            hosts == [desktop_authority]
            and (websocket or not any(name.lower() == b"upgrade" for name, _ in headers))
            and (method in _SAFE_METHODS or origin == f"http://{desktop_authority}")
        )
        if strict and len(hosts) == 1 and len(origins) <= 1 and _allowed_request(
            method, scheme, hosts[0], origin,
            server[1] if server else None,
        ):
            return await application(scope, receive, send)

        if websocket:
            await send({"type": "websocket.close", "code": 4403})
        else:
            await send({
                "type": "http.response.start", "status": 403,
                "headers": [(b"content-type", b"text/plain"), (b"content-length", str(len(_FORBIDDEN)).encode())],
            })
            await send({"type": "http.response.body", "body": _FORBIDDEN})

    return guarded
