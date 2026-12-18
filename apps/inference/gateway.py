"""Punto único de inferencia: elige el modelo de cada tarea y aplica la política de privacidad.

Nunca sustituye un modelo por otro. Si el elegido falla, el error llega a quien llamó.
"""

import atexit
from contextlib import closing, contextmanager
from dataclasses import dataclass, field
from pathlib import Path
from threading import Lock
from typing import Any

from django.conf import settings
from django.db.models import Q

from apps.accounts.vault import VaultError, vault
from apps.audit.models import AuditEvent
from apps.models_registry.models import LocalModel, ModelRoleAssignment, ProviderConfig

from .backends.anthropic import AnthropicMessagesAdapter
from .backends.base import collect, guarded_events
from .backends.gemini import GeminiAdapter
from .backends.openai_compatible import OpenAICompatibleAdapter
from .cancellation import CancellationToken
from .contracts import HealthResult, ModelPricing
from .exceptions import (
    AuthenticationProviderError, InferenceError, ModelNotLoadedError, PrivacyPolicyViolationError,
)
from .registry import registry
from .tool_adapter import stream_with_tools


_MAX_CLIENTS = 16


@dataclass(frozen=True)
class Route:
    """Modelo elegido para una tarea. `client` es None si el modelo se carga en este equipo."""
    role: str
    kind: str
    model: str
    label: str
    is_local: bool
    client: Any = field(default=None, repr=False)
    options: dict = field(default_factory=dict)

    @property
    def model_name(self):
        return Path(self.model).stem if self.client is None else self.model


class LocalEngine:
    """El único modelo que este proceso mantiene cargado.

    `lease` lo entrega a una petición cada vez: así nadie descarga el modelo que otra
    petición está usando.
    """

    def __init__(self):
        self._lock = Lock()
        self._backend = None
        self._kind = None

    @contextmanager
    def lease(self, kind, model, token=None, options=None):
        while not self._lock.acquire(timeout=0.1):
            if token is not None:
                token.raise_if_cancelled()
        try:
            yield self._ready(kind, model, token, options or {})
        finally:
            self._lock.release()

    def _ready(self, kind, model, token, options):
        try:
            backend_class = registry.get_backend(kind)
            if type(self._backend) is not backend_class:
                self._unload()
                self._backend, self._kind = backend_class(), kind
            if kind == "llama_server":
                self._backend.load(model, token=token, **options)
            elif kind == "llamacpp" or self._backend.health().status != "ok":
                # `load` no repite la carga de un modelo que ya está en memoria.
                self._backend.load(model, **options)
        except InferenceError:
            raise
        except Exception as error:
            raise ModelNotLoadedError(f"No se pudo cargar el modelo: {error}") from None
        return self._backend

    def _unload(self):
        backend, self._backend, self._kind = self._backend, None, None
        if backend is not None:
            backend.unload()

    def unload(self, timeout=-1):
        """Liberar la memoria. Devuelve False si una petición sigue usando el modelo."""
        if not self._lock.acquire(timeout=timeout):
            return False
        try:
            self._unload()
        finally:
            self._lock.release()
        return True

    @property
    def loaded_path(self):
        """Ruta del modelo cargado, o None."""
        backend = self._backend
        path = getattr(backend, "model_path", None)
        return str(path) if path and backend.health().status == "ok" else None

    def stop_process(self):
        """Cerrar llama-server al salir, sin esperar a una generación en curso."""
        if self._kind == "llama_server":
            self._backend.unload()

    def health(self):
        backend = self._backend
        if backend is None:
            return HealthResult(status="error", error_message="Ningún modelo cargado")
        return backend.health()


engine = LocalEngine()
atexit.register(engine.stop_process)

_clients = {}
_clients_lock = Lock()


def load_options(user, path):
    """Ajustes manuales guardados para un modelo del catálogo. Los propios prevalecen."""
    models = LocalModel.objects.filter(Q(user=user) | Q(user=None), file_path=path)
    model = max(models, key=lambda item: item.is_external, default=None)
    return dict(model.load_options) if model else {}


def build_client(provider, model, pricing=None):
    """Cliente HTTP de un proveedor. Consulta la clave en el llavero en cada petición."""
    ref = provider.keyring_ref

    def credential():
        try:
            return vault.get(ref)
        except VaultError as error:
            raise AuthenticationProviderError(str(error)) from None

    options = {"base_url": provider.base_url, "credential": credential, "pricing": pricing}
    if provider.kind == ProviderConfig.Kind.ANTHROPIC:
        return AnthropicMessagesAdapter(model, **options)
    if provider.kind == ProviderConfig.Kind.GEMINI:
        return GeminiAdapter(model, **options)
    return OpenAICompatibleAdapter(provider.kind, model, api_version=provider.api_version, **options)


def _client(assignment):
    """Reutilizar el cliente para no volver a preguntar las capacidades en cada petición."""
    provider = assignment.provider
    prices = assignment.input_price, assignment.output_price
    key = (provider.pk, provider.kind, provider.base_url, provider.api_version, provider.keyring_ref,
           assignment.model, *prices)
    with _clients_lock:
        client = _clients.get(key)
        if client is None:
            pricing = None if None in prices else ModelPricing(
                input_per_million=prices[0], output_per_million=prices[1])
            if len(_clients) >= _MAX_CLIENTS:
                _clients.clear()
            client = _clients[key] = build_client(provider, assignment.model, pricing)
    return client


class InferenceGateway:
    def __init__(self, user, workspace=None):
        self.user = user
        self.workspace = workspace

    def route(self, role="chat"):
        """Elegir el modelo de una tarea sin abrir conexiones. No aplica la política de privacidad."""
        role = ModelRoleAssignment.Role(role).value
        assignment = ModelRoleAssignment.objects.select_related("provider").filter(user=self.user, role=role).first()
        if assignment is None:
            return self._local(role, settings.INFERENCE_BACKEND, settings.LLM_MODEL_PATH, "Local")
        provider = assignment.provider
        if not provider.is_enabled:
            raise ModelNotLoadedError(f"El proveedor «{provider.name}» está desactivado.")
        if provider.kind in ProviderConfig.IN_PROCESS:
            return self._local(role, provider.kind, assignment.model, provider.name)
        client = _client(assignment)
        return Route(role, provider.kind, assignment.model, provider.name, client.is_local, client)

    def _local(self, role, kind, model, label):
        options = load_options(self.user, model)
        if role == "embeddings" and kind == "llama_server":
            options["embeddings"] = True  # El servidor sólo los calcula si se inicia con esta opción.
        return Route(role, kind, model, label, True, options=options)

    def authorize(self, route):
        """Aplicar la política del workspace y dejar constancia de todo envío fuera del equipo."""
        if route.is_local:
            return
        blocked = self.workspace is not None and self.workspace.local_only
        place = f", workspace {self.workspace.pk}" if self.workspace is not None else ""
        AuditEvent.objects.create(
            user=self.user, action="inference",
            description=f"{'Envío bloqueado' if blocked else 'Envío'} a un proveedor remoto: "
                        f"{route.kind}, modelo {route.model}, tarea {route.role}{place}",
        )
        if blocked:
            raise PrivacyPolicyViolationError()

    @contextmanager
    def _backend(self, role, token=None):
        route = self.route(role)
        self.authorize(route)
        if route.client is not None:
            yield route.client
        else:
            with engine.lease(route.kind, route.model, token, route.options) as backend:
                yield backend

    def stream_events(self, request, role="chat", token=None, *, prepare=None):
        """Emitir la respuesta como eventos tipados, terminados siempre por un único `StreamEnd`.

        `prepare(backend, request)` puede ajustar la petición con el modelo ya disponible, por
        ejemplo para recortar el historial a su ventana.
        """
        token = token or CancellationToken()

        def events():
            with self._backend(role, token) as backend:
                ready = prepare(backend, request) if prepare else request
                with closing(stream_with_tools(backend, ready, token)) as stream:
                    yield from stream

        return guarded_events(events, token)

    def chat(self, request, role="chat", token=None, *, prepare=None):
        return collect(self.stream_events(request, role, token, prepare=prepare))

    def embed(self, request):
        with self._backend("embeddings") as backend:
            return backend.embed(request)

    def health(self, role="chat"):
        """Estado del modelo elegido, sin cargarlo ni contactar con un proveedor remoto."""
        try:
            route = self.route(role)
        except InferenceError as error:
            return HealthResult(status="error", error_message=error.message)
        return self._health(route)

    @staticmethod
    def _health(route):
        if route.client is None:
            return engine.health()
        if route.is_local:
            return route.client.health()
        return HealthResult(status="ok", model_name=route.model)

    def describe(self, role="chat"):
        """Estado del modelo elegido para mostrarlo. No incluye rutas del equipo."""
        try:
            route = self.route(role)
        except InferenceError as error:
            return {"status": "error", "model": "", "provider": "", "is_local": True, "memory_mb": None,
                    "detail": error.message}
        health = self._health(route)
        loaded = health.status == "ok"
        # El motor local puede tener cargado el modelo de otra tarea.
        model = Path(health.model_name).stem if loaded and route.client is None and health.model_name else route.model_name
        return {
            "status": health.status, "model": model, "provider": route.label, "is_local": route.is_local,
            "memory_mb": round(health.memory_usage_mb) or None, "detail": health.error_message or "",
        }
