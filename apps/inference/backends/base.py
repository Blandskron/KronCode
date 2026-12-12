from abc import ABC, abstractmethod
from contextlib import closing
import json
import logging
import math
from typing import Generator, Iterator, Optional
from ..cancellation import CancellationToken
from pydantic import ValidationError
from ..contracts import (
    ChatRequest, EmbeddingRequest, EmbeddingResult, GenerationRequest, GenerationResult,
    HealthResult, ModelCapabilities, ReasoningDelta, StreamEnd, StreamError, StreamEvent, TextDelta, ToolCall,
)
from ..exceptions import (
    InferenceCancelledError, InferenceError, InvalidToolCallError, ModelNotLoadedError, UnsupportedCapabilityError,
)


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

    # Aviso para la persona sobre la última carga, por ejemplo si falló la gráfica.
    _notice = ""

    def take_notice(self) -> str:
        """Devolver el aviso de carga una sola vez."""
        notice, self._notice = self._notice, ""
        return notice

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

        def events():
            self.check_request(request)
            return self._events(request, token)

        return guarded_events(events, token)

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


def guarded_events(events, token) -> Iterator[StreamEvent]:
    """Normalizar la cancelación, los errores y el cierre del stream que crea `events()`."""
    try:
        token.raise_if_cancelled()
        with closing(events()) as stream:
            for event in stream:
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


class EventBackend(InferenceBackend):
    """Base de los adaptadores que implementan `_events`; el resto se deriva de ahí."""

    is_local = True

    def load(self, model_path: str = '', **kwargs) -> None:
        pass

    def unload(self) -> None:
        pass

    def _events(self, request, token):
        raise NotImplementedError

    def chat(self, request: ChatRequest) -> GenerationResult:
        return collect(self.stream_events(request))

    def chat_stream(self, request: ChatRequest) -> Generator[str, None, None]:
        self.check_request(request)
        with closing(self._events(request, CancellationToken())) as events:
            for event in events:
                if isinstance(event, TextDelta):
                    yield event.delta

    def generate(self, request: GenerationRequest) -> GenerationResult:
        return self.chat(self._as_chat(request))

    def stream(self, request: GenerationRequest) -> Generator[str, None, None]:
        return self.chat_stream(self._as_chat(request))

    @staticmethod
    def _as_chat(request):
        return ChatRequest(
            messages=[{'role': 'user', 'content': request.prompt}], max_tokens=request.max_tokens,
            temperature=request.temperature, stop_sequences=request.stop_sequences,
        )

    def count_tokens(self, text: str) -> int:
        return estimate_tokens(text)


def estimate_tokens(text):
    """Estimación prudente sin tokenizador: tiende a contar de más."""
    return math.ceil(len(text.encode('utf-8', 'replace')) / 3)


def collect(events) -> GenerationResult:
    """Reunir un stream de eventos en un resultado completo."""
    text, calls, usage, error, reason = [], [], None, None, 'stop'
    for event in events:
        if event.type == 'text_delta':
            text.append(event.delta)
        elif event.type == 'tool_call':
            calls.append(event.call)
        elif event.type == 'usage':
            usage = event
        elif event.type == 'error':
            error = event.message
        elif event.type == 'end':
            reason = event.finish_reason
    prompt, completion = (usage.prompt_tokens, usage.completion_tokens) if usage else (0, 0)
    return GenerationResult(
        text=''.join(text), tool_calls=calls, finish_reason=reason, error_message=error,
        prompt_tokens=prompt, completion_tokens=completion, total_tokens=prompt + completion,
    )


def build_tool_call(call_id, name, arguments) -> ToolCall:
    """Crear una llamada a partir de los argumentos en JSON que envía el modelo."""
    try:
        return ToolCall(id=call_id, name=name, arguments=json.loads(arguments) if arguments.strip() else {})
    except (ValueError, ValidationError):
        raise InvalidToolCallError() from None


class ThinkTagSplitter:
    """Separar el razonamiento `<think>…</think>` con el que algunos modelos empiezan su texto."""

    _OPEN, _CLOSE = '<think>', '</think>'

    def __init__(self):
        self._buffer = ''
        self._state = 'start'

    def feed(self, text):
        if self._state == 'text':
            yield TextDelta(delta=text)
            return
        self._buffer += text
        if self._state == 'start':
            opening = self._buffer.lstrip()
            if self._OPEN.startswith(opening[:len(self._OPEN)]) and len(opening) < len(self._OPEN):
                return
            if not opening.startswith(self._OPEN):
                yield from self._release(TextDelta)
                return
            self._state, self._buffer = 'thinking', opening[len(self._OPEN):]
        thought, closed, rest = self._buffer.partition(self._CLOSE)
        if closed:
            if thought:
                yield ReasoningDelta(delta=thought)
            self._buffer = rest.lstrip()
            yield from self._release(TextDelta)
            return
        # Se retiene el final si puede ser el comienzo de la etiqueta de cierre.
        keep = next((n for n in range(len(self._CLOSE) - 1, 0, -1) if thought.endswith(self._CLOSE[:n])), 0)
        ready, self._buffer = thought[:len(thought) - keep], thought[len(thought) - keep:]
        if ready:
            yield ReasoningDelta(delta=ready)

    def _release(self, kind):
        self._state, pending, self._buffer = 'text', self._buffer, ''
        if pending:
            yield kind(delta=pending)

    def flush(self):
        yield from self._release(ReasoningDelta if self._state == 'thinking' else TextDelta)


def merge_turns(turns, convert, roles):
    """Unir los turnos seguidos del mismo rol, como exigen Anthropic y Gemini.

    Omite los roles que no estén en `roles` y los turnos sin contenido.
    """
    merged = []
    for turn in turns:
        parts = convert(turn) if turn.role in roles else []
        if not parts:
            continue
        role = roles[turn.role]
        if merged and merged[-1][0] == role:
            merged[-1][1].extend(parts)
        else:
            merged.append((role, list(parts)))
    return merged
