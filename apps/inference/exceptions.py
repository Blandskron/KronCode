"""Errores normalizados de inferencia, iguales para cualquier proveedor."""

import random
import re

from apps.audit.utils import redact_secrets


_MAX_MESSAGE = 500
_AUTH_HEADER = re.compile(
    r"""((?:proxy-)?authorization|(?:x-)?(?:goog-)?api[-_]?key)["']?\s*[:=]\s*[^\r\n,;}]+""", re.IGNORECASE,
)
_QUERY_KEY = re.compile(r"([?&](?:key|api[-_]?key|access_token|token)=)[^&\s\"'#]+", re.IGNORECASE)
_CONTROL = re.compile(r"[\x00-\x1f\x7f]+")


def sanitize_provider_message(message, secrets=()):
    """Limpiar el texto de un proveedor antes de mostrarlo o registrarlo.

    `secrets` son las claves usadas en la petición: se eliminan aunque su formato no
    sea reconocible.
    """
    text = str(message)
    for secret in sorted(filter(None, secrets), key=len, reverse=True):
        text = text.replace(secret, "[REDACTED]")
    text = _QUERY_KEY.sub(r"\1[REDACTED]", text)
    text = _AUTH_HEADER.sub(r"\1=[REDACTED]", text)
    text = _CONTROL.sub(" ", redact_secrets(text)).strip()
    return text if len(text) <= _MAX_MESSAGE else text[:_MAX_MESSAGE - 1] + "…"


class InferenceError(Exception):
    code = "inference_error"
    retryable = False
    default_message = "La inferencia falló."

    def __init__(self, message=None, *, status=None, retry_after_seconds=None, secrets=()):
        self.message = sanitize_provider_message(message or self.default_message, secrets)
        self.status = status
        self.retry_after_seconds = retry_after_seconds
        super().__init__(self.message)


class InferenceCancelledError(InferenceError):
    code = "cancelled"
    default_message = "La petición se canceló."


class ModelNotLoadedError(InferenceError):
    code = "model_not_loaded"
    default_message = "No hay ningún modelo cargado."


class OutOfMemoryInferenceError(InferenceError):
    code = "out_of_memory"
    default_message = "No hay memoria suficiente para el modelo."


class ContextOverflowError(InferenceError):
    code = "context_overflow"
    default_message = "La conversación supera la ventana de contexto del modelo."


class UnsupportedCapabilityError(InferenceError):
    code = "unsupported_capability"
    default_message = "El modelo no admite esta función."


class AuthenticationProviderError(InferenceError):
    code = "authentication"
    default_message = "El proveedor rechazó la credencial."


class RateLimitProviderError(InferenceError):
    code = "rate_limit"
    retryable = True
    default_message = "El proveedor limitó las peticiones."


class QuotaExceededError(InferenceError):
    code = "quota_exceeded"
    default_message = "La cuenta del proveedor no tiene saldo o cuota."


class ModelNotFoundError(InferenceError):
    code = "model_not_found"
    default_message = "El proveedor no encontró el modelo."


class ContentFilteredError(InferenceError):
    code = "content_filtered"
    default_message = "El proveedor bloqueó la respuesta con su filtro de contenido."


class InvalidToolCallError(InferenceError):
    code = "invalid_tool_call"
    default_message = "El modelo pidió una herramienta con un formato no válido."


class EndpointNotAllowedError(InferenceError):
    code = "endpoint_not_allowed"
    default_message = "KronCode no permite conectar con esa dirección."


class PrivacyPolicyViolationError(InferenceError):
    code = "privacy_policy"
    default_message = "Este workspace sólo permite modelos locales. Elige uno o cambia su política de privacidad."


class ProviderUnreachableError(InferenceError):
    code = "provider_unreachable"
    retryable = True
    default_message = "No se pudo contactar con el proveedor."


def retry_delay(error, attempt, *, base=1.0, maximum=60.0, rng=random.random):
    """Segundos de espera antes del reintento `attempt` (desde 0), o None si no procede.

    Nunca espera menos de lo que pide `Retry-After`. Si pide más que `maximum`, no reintenta.
    """
    if not isinstance(error, InferenceError) or not error.retryable:
        return None
    requested = error.retry_after_seconds or 0
    if requested > maximum:
        return None
    backoff = min(maximum, base * 2 ** min(attempt, 30))
    return max(requested, backoff * (0.5 + rng() / 2))
