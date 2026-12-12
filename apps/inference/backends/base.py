from abc import ABC, abstractmethod
from contextlib import closing
import logging
from typing import Generator, Iterator, Optional
from ..cancellation import CancellationToken
from ..contracts import (
    ChatRequest, EmbeddingRequest, EmbeddingResult, GenerationRequest, GenerationResult,
    HealthResult, ModelCapabilities, StreamEnd, StreamError, StreamEvent, TextDelta,
)
from ..exceptions import InferenceCancelledError, InferenceError, ModelNotLoadedError, UnsupportedCapabilityError


logger = logging.getLogger(__name__)


class InferenceBackend(ABC):
    """
    Clase base abstracta para todos los motores de inferencia locales.

    Hay dos caminos y no son intercambiables:

    - `generate` / `stream` son *completion* cruda: el prompt llega ya formado y
      el backend no añade nada. Solo para texto libre.
    - `chat` / `chat_stream` reciben turnos con rol y es el backend quien aplica
      la plantilla de chat del modelo. Es el camino correcto para cualquier
      modelo instruct, porque incluye sus tokens de fin de turno y por tanto la
      generación se detiene donde debe.

    `stream_events` es la versión tipada de `chat_stream`: además de texto puede
    emitir razonamiento, herramientas, métricas y errores, y admite cancelación.
    """

    @abstractmethod
    def load(self, model_path: str, **kwargs) -> None:
        """Carga el modelo en memoria."""
        pass

    @abstractmethod
    def unload(self) -> None:
        """Descarga el modelo de memoria."""
        pass

    @abstractmethod
    def health(self) -> HealthResult:
        """Retorna el estado de salud del backend."""
        pass

    @abstractmethod
    def generate(self, request: GenerationRequest) -> GenerationResult:
        """Genera una respuesta completa de forma síncrona."""
        pass

    @abstractmethod
    def stream(self, request: GenerationRequest) -> Generator[str, None, None]:
        """Retorna un generador que emite tokens uno a uno."""
        pass

    @abstractmethod
    def chat(self, request: ChatRequest) -> GenerationResult:
        """Genera una respuesta aplicando la plantilla de chat del modelo."""
        pass

    @abstractmethod
    def chat_stream(self, request: ChatRequest) -> Generator[str, None, None]:
        """Igual que `chat`, pero emitiendo el contenido token a token."""
        pass

    def capabilities(self) -> ModelCapabilities:
        """Capacidades verificadas del modelo actual."""
        return ModelCapabilities()

    def embed(self, request: EmbeddingRequest) -> EmbeddingResult:
        raise UnsupportedCapabilityError("El modelo no genera embeddings.")

    def check_request(self, request: ChatRequest) -> None:
        """Rechazar lo que el modelo no admite, en lugar de descartarlo en silencio."""
        supported = self.capabilities()
        uses_tools = any(turn.tool_calls or turn.role == 'tool' for turn in request.messages)
        if any(turn.images for turn in request.messages) and not supported.supports_vision:
            raise UnsupportedCapabilityError("El modelo no admite imágenes.")
        if (request.tools or uses_tools) and not supported.supports_native_tools:
            raise UnsupportedCapabilityError("El modelo no admite herramientas nativas.")
        if request.response_schema and not supported.supports_structured_output:
            raise UnsupportedCapabilityError("El modelo no admite respuestas estructuradas.")

    def stream_events(
        self, request: ChatRequest, token: Optional[CancellationToken] = None,
    ) -> Iterator[StreamEvent]:
        """Emitir eventos tipados y terminar siempre con un único `StreamEnd`.

        Los adaptadores implementan `_events`; aquí se normalizan la cancelación,
        los errores y el cierre.
        """
        token = token or CancellationToken()
        try:
            token.raise_if_cancelled()
            self.check_request(request)
            with closing(self._events(request, token)) as events:
                for event in events:
                    token.raise_if_cancelled()
                    yield event
                    if isinstance(event, StreamEnd):
                        return
            token.raise_if_cancelled()
        except Exception as error:
            # Abortar el cliente suele provocar un error de red: sigue siendo una cancelación.
            if token.cancelled or isinstance(error, InferenceCancelledError):
                yield StreamEnd(finish_reason='cancelled')
                return
            if not isinstance(error, InferenceError):
                # El mensaje original puede contener cabeceras o rutas.
                logger.error("Fallo inesperado del adaptador de inferencia: %s", type(error).__name__)
                error = InferenceError()
            yield StreamError(
                code=error.code, message=error.message, retryable=error.retryable,
                retry_after_seconds=error.retry_after_seconds,
            )
            yield StreamEnd(finish_reason='error')
            return
        yield StreamEnd(finish_reason='stop')

    def _events(self, request: ChatRequest, token: CancellationToken) -> Generator[StreamEvent, None, None]:
        """Adaptar los motores que sólo emiten texto."""
        if self.health().status != 'ok':
            raise ModelNotLoadedError()
        with closing(self.chat_stream(request)) as pieces:
            for piece in pieces:
                yield TextDelta(delta=piece)

    @abstractmethod
    def count_tokens(self, text: str) -> int:
        """Retorna la cantidad estimada de tokens para un texto dado."""
        pass
