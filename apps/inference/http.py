"""Cliente HTTP común de los adaptadores: destino, cancelación, SSE y errores."""

import ipaddress
import json
import logging
import math
import os
import socket
import time
from contextlib import contextmanager
from email.utils import parsedate_to_datetime
from functools import lru_cache
from urllib.parse import urlsplit

import httpx

from .contracts import RateLimitStatus
from .exceptions import (
    AuthenticationProviderError, ContextOverflowError, EndpointNotAllowedError, InferenceError,
    ModelNotFoundError, ProviderUnreachableError, QuotaExceededError, RateLimitProviderError, retry_delay,
)


# En INFO registran cada dirección y en DEBUG las cabeceras, que incluyen las claves.
for _name in ("httpx", "httpcore"):
    logging.getLogger(_name).setLevel(logging.WARNING)

CONNECT_TIMEOUT = 10
# Un modelo local puede tardar minutos en procesar un contexto largo antes de responder.
READ_TIMEOUT = 600
MAX_ERROR_BYTES = 64 * 1024
MAX_JSON_BYTES = 64 * 1024 * 1024
MAX_SSE_EVENT_BYTES = 16 * 1024 * 1024
MAX_ATTEMPTS = 3
MAX_RETRY_WAIT = 20
_METADATA_ADDRESSES = {ipaddress.ip_address(value) for value in ("100.100.100.200", "fd00:ec2::254")}
_CONTEXT_HINTS = (
    "context_length_exceeded", "exceed_context_size", "maximum context length", "context length",
    "prompt is too long", "input token count", "context window",
)
_QUOTA_HINTS = ("insufficient_quota", "insufficient balance", "credit balance", "billing")


# ---------------------------------------------------------------------------- Destino

def parse_endpoint(url):
    """Validar una URL base configurada por el usuario y devolverla normalizada."""
    try:
        parts = urlsplit(str(url).strip())
        host, port = parts.hostname, parts.port
    except ValueError:
        raise EndpointNotAllowedError("La dirección del proveedor no es válida.") from None
    if parts.scheme not in {"http", "https"} or not host:
        raise EndpointNotAllowedError("La dirección del proveedor debe comenzar por http:// o https://.")
    if parts.username is not None or parts.password is not None:
        raise EndpointNotAllowedError("La dirección del proveedor no puede contener credenciales.")
    if parts.query or parts.fragment:
        raise EndpointNotAllowedError("La dirección del proveedor no puede contener parámetros.")
    try:
        check_peer(host, parts.scheme)
    except ValueError:
        pass  # Es un nombre: la dirección real se comprueba al conectar.
    authority = f"[{host}]" if ":" in host else host
    return f"{parts.scheme}://{authority}{f':{port}' if port else ''}{parts.path.rstrip('/')}"


def is_loopback_url(url):
    host = urlsplit(url).hostname or ""
    if host == "localhost":
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


def check_peer(address, scheme, loopback_only=False):
    """Rechazar una dirección IP prohibida. Lanza ValueError si `address` no es una IP."""
    ip = ipaddress.ip_address(address.split("%", 1)[0])
    ip = getattr(ip, "ipv4_mapped", None) or ip
    if loopback_only:
        allowed = ip.is_loopback
    elif ip.is_link_local or ip.is_unspecified or ip.is_multicast or ip in _METADATA_ADDRESSES:
        allowed = False
    else:
        # Sin TLS, las claves y el código sólo pueden viajar dentro de la red propia.
        allowed = scheme == "https" or ip.is_loopback or ip.is_private
    if not allowed:
        raise EndpointNotAllowedError()


# --------------------------------------------------------------------------- Petición

@lru_cache(maxsize=1)
def _ssl_context():
    return httpx.create_ssl_context()


class _Connection:
    """Comprobar el destino real y cerrar el socket en cuanto se cancele la petición."""

    def __init__(self, url, token):
        self.scheme = urlsplit(url).scheme
        self.loopback_only = is_loopback_url(url)
        self.token = token
        self.stream = None
        self.release = None

    def trace(self, name, info):
        if name not in {"connection.connect_tcp.complete", "connection.start_tls.complete"}:
            return
        self.stream = info["return_value"]
        if name == "connection.connect_tcp.complete":
            # Se mira la IP conectada, no la del nombre: evita el DNS rebinding.
            try:
                check_peer(self.stream.get_extra_info("server_addr")[0], self.scheme, self.loopback_only)
            except Exception:
                self.stream.close()
                raise
        if self.token is not None and self.release is None:
            self.release = self.token.on_cancel(self.abort)

    def abort(self):
        connection = self.stream.get_extra_info("socket")
        try:
            socket.socket.shutdown(connection, socket.SHUT_RDWR)
        except OSError:
            pass
        if os.name == "nt":
            # En Windows, `shutdown` no despierta al hilo que espera datos; cerrar el descriptor, sí.
            # `detach` evita que ese hilo lo cierre otra vez cuando ya pertenezca a otra conexión.
            try:
                descriptor = connection.detach()
                if descriptor != -1:
                    socket.close(descriptor)
            except OSError:
                pass


@contextmanager
def open_response(
    method, url, *, headers=None, payload=None, token=None, timeout=None, transport=None, secrets=(), accept=(200,),
):
    """Abrir una respuesta en streaming y normalizar los errores de red y de estado.

    `accept` son los códigos que se entregan a quien llama. Las redirecciones nunca se siguen solas.
    """
    connection = _Connection(url, token)
    limits = httpx.Timeout(timeout or READ_TIMEOUT, connect=min(timeout or CONNECT_TIMEOUT, CONNECT_TIMEOUT))
    if token is not None:
        token.raise_if_cancelled()
    try:
        with httpx.Client(
            transport=transport, timeout=limits, verify=_ssl_context(),
            trust_env=not connection.loopback_only, follow_redirects=False,
        ) as client, client.stream(
            method, url, json=payload, headers={"User-Agent": "KronCode", **(headers or {})},
            extensions={"trace": connection.trace},
        ) as response:
            if response.status_code not in accept:
                raise http_error(response, secrets)
            yield response
    except httpx.TimeoutException:
        raise ProviderUnreachableError("El proveedor no respondió a tiempo.") from None
    except (httpx.HTTPError, httpx.InvalidURL):
        raise ProviderUnreachableError() from None
    finally:
        if connection.release is not None:
            connection.release()


def request_json(method, url, *, expect=dict, **options):
    with open_response(method, url, **options) as response:
        body = _read(response, MAX_JSON_BYTES + 1)
    try:
        if len(body) > MAX_JSON_BYTES:
            raise ValueError
        data = json.loads(body)
        if not isinstance(data, expect):
            raise ValueError
    except ValueError:
        raise InferenceError("El proveedor devolvió una respuesta que no se puede leer.") from None
    return data


def _read(response, limit):
    body = bytearray()
    for chunk in response.iter_bytes():
        body += chunk
        if len(body) >= limit:
            break
    return bytes(body[:limit])


def with_retries(attempt, token):
    """Repetir un stream ante un límite o una sobrecarga, sólo si todavía no emitió nada."""
    for number in range(MAX_ATTEMPTS):
        emitted = False
        try:
            for event in attempt():
                emitted = True
                yield event
            return
        except InferenceError as error:
            delay = None
            if not emitted and error.status in {429, 503, 529} and number + 1 < MAX_ATTEMPTS:
                delay = retry_delay(error, number, maximum=MAX_RETRY_WAIT)
            if delay is None:
                raise
        token.wait(delay)
        token.raise_if_cancelled()


# -------------------------------------------------------------------------------- SSE

def iter_sse(chunks):
    """Convertir bytes en pares `(evento, datos)`.

    Sólo `\\n` separa líneas: `str.splitlines` cortaría un JSON que contenga U+2028.
    """
    buffer, event, data, size = bytearray(), "", [], 0
    for chunk in chunks:
        buffer += chunk
        if len(buffer) + size > MAX_SSE_EVENT_BYTES:
            raise InferenceError("El proveedor envió un evento demasiado grande.")
        *lines, rest = bytes(buffer).split(b"\n")
        buffer = bytearray(rest)
        for raw in lines:
            line = raw.rstrip(b"\r").decode("utf-8", "replace")
            if not line:
                if data:
                    yield event, "\n".join(data)
                event, data, size = "", [], 0
                continue
            field, _, value = line.partition(":")
            value = value.removeprefix(" ")
            if field == "event":
                event = value
            elif field == "data":
                data.append(value)
                size += len(raw)
    # Algunos servidores cierran sin la línea vacía final.
    last = bytes(buffer).rstrip(b"\r").decode("utf-8", "replace")
    if last.startswith("data:"):
        data.append(last[5:].removeprefix(" "))
    if data:
        yield event, "\n".join(data)


def iter_sse_json(response):
    """Emitir `(evento, objeto)`. La marca `[DONE]` llega como `("[DONE]", {})`."""
    for event, data in iter_sse(response.iter_bytes()):
        if data.strip() == "[DONE]":
            yield "[DONE]", {}
            return
        try:
            value = json.loads(data)
        except ValueError:
            raise InferenceError("El proveedor envió un evento que no se puede leer.") from None
        if isinstance(value, dict):
            yield event, value


# ---------------------------------------------------------------------------- Errores

def _error_fields(body):
    """Extraer texto y código de los formatos de error habituales."""
    try:
        data = json.loads(body)
    except ValueError:
        return "", ""
    if isinstance(data, list) and data:
        data = data[0]
    detail = data.get("error", data) if isinstance(data, dict) else data
    if isinstance(detail, dict):
        code = " ".join(str(detail.get(key) or "") for key in ("code", "type", "status", "param"))
        return str(detail.get("message") or ""), code
    return str(detail or ""), ""


def _retry_after(headers):
    value = headers.get("retry-after")
    if not value:
        return None
    try:
        seconds = float(value)
    except ValueError:
        try:
            seconds = parsedate_to_datetime(value).timestamp() - time.time()
        except (TypeError, ValueError):
            return None
    return max(0.0, seconds) if math.isfinite(seconds) else None


def provider_error(status, message, code="", *, headers=None, secrets=()):
    """Elegir el error normalizado para una respuesta de error del proveedor."""
    text = f"{message} {code}".lower()
    options = {"status": status, "secrets": secrets}
    if status in {401, 403} or "api key not valid" in text:
        return AuthenticationProviderError(message, **options)
    if status == 402 or any(hint in text for hint in _QUOTA_HINTS):
        return QuotaExceededError(message, **options)
    if status == 429:
        return RateLimitProviderError(message, retry_after_seconds=_retry_after(headers or {}), **options)
    if status in {400, 413} and any(hint in text for hint in _CONTEXT_HINTS):
        return ContextOverflowError(**options)
    if status == 404:
        return ModelNotFoundError(message, **options)
    if status == 408 or status >= 500:
        return ProviderUnreachableError(
            message or f"El proveedor falló con el código {status}.",
            retry_after_seconds=_retry_after(headers or {}), **options,
        )
    if 300 <= status < 400:
        return EndpointNotAllowedError("El proveedor redirige a otra dirección.", **options)
    return InferenceError(message or f"El proveedor rechazó la petición con el código {status}.", **options)


def http_error(response, secrets=()):
    try:
        body = _read(response, MAX_ERROR_BYTES)
    except httpx.HTTPError:
        body = b""
    message, code = _error_fields(body)
    return provider_error(response.status_code, message, code, headers=response.headers, secrets=secrets)


def rate_limit_status(headers, prefix="x-ratelimit-remaining-", requests="requests", tokens="tokens"):
    def number(name):
        value = headers.get(prefix + name, "")
        return int(value) if value.isascii() and value.isdecimal() else None

    status = RateLimitStatus(remaining_requests=number(requests), remaining_tokens=number(tokens))
    return status if status != RateLimitStatus() else None
