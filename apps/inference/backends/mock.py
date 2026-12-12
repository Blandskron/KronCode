import hashlib
import time
from typing import Generator, Iterable, Optional, Union
from .base import InferenceBackend
from ..contracts import (
    ChatRequest, ContextWindowSpec, EmbeddingRequest, EmbeddingResult, GenerationRequest,
    GenerationResult, HealthResult, ModelCapabilities, NamedToolChoice, StreamEnd,
    StreamEvent, TextDelta, ToolCall, ToolCallEvent, UsageMetrics,
)
from ..exceptions import ModelNotLoadedError, UnsupportedCapabilityError

class MockBackend(InferenceBackend):
    """
    Backend de prueba que no requiere modelos reales. 
    Ideal para testing de la interfaz web y orquestador.
    """
    load_delay = 1
    stream_delay = 0.1
    chat_delay = 0.05

    def __init__(self):
        self.is_loaded = False
        self.current_model = None

    def load(self, model_path: str, **kwargs) -> None:
        self.is_loaded = True
        self.current_model = model_path
        time.sleep(self.load_delay) # Simula tiempo de carga

    def unload(self) -> None:
        self.is_loaded = False
        self.current_model = None

    def health(self) -> HealthResult:
        if not self.is_loaded:
            return HealthResult(status='error', error_message="No model loaded")
        return HealthResult(status='ok', model_name=self.current_model, memory_usage_mb=150.5)

    def generate(self, request: GenerationRequest) -> GenerationResult:
        if not self.is_loaded:
            return GenerationResult(
                text="", finish_reason='error', error_message="Model not loaded"
            )
        
        response = f"Soy una respuesta simulada al prompt: '{request.prompt[:20]}...'"
        tokens_count = len(response.split())
        return GenerationResult(
            text=response,
            finish_reason='stop',
            prompt_tokens=self.count_tokens(request.prompt),
            completion_tokens=tokens_count,
            total_tokens=self.count_tokens(request.prompt) + tokens_count
        )

    def stream(self, request: GenerationRequest) -> Generator[str, None, None]:
        if not self.is_loaded:
            yield "Error: Model not loaded."
            return
            
        response = f"Soy una respuesta simulada por stream al prompt: '{request.prompt[:20]}...'"
        words = response.split(' ')
        for word in words:
            yield word + " "
            time.sleep(self.stream_delay) # Simular latencia de tokens

    def chat(self, request: ChatRequest) -> GenerationResult:
        if not self.is_loaded:
            return GenerationResult(
                text="", finish_reason='error', error_message="Model not loaded"
            )

        last_user = next(
            (t.text for t in reversed(request.messages) if t.role == 'user'), ""
        )
        response = f"Respuesta simulada a: '{last_user[:40]}'"
        completion_tokens = self.count_tokens(response)
        prompt_tokens = sum(self.count_tokens(t.text) for t in request.messages)

        return GenerationResult(
            text=response,
            finish_reason='stop',
            prompt_tokens=prompt_tokens,
            completion_tokens=completion_tokens,
            total_tokens=prompt_tokens + completion_tokens,
        )

    def chat_stream(self, request: ChatRequest) -> Generator[str, None, None]:
        if not self.is_loaded:
            yield "Error: Model not loaded."
            return

        for word in self.chat(request).text.split(' '):
            yield word + " "
            time.sleep(self.chat_delay) # Simular latencia de tokens

    def count_tokens(self, text: str) -> int:
        return len(text.split()) # Aproximación burda por palabras


class DeterministicMockAdapter(MockBackend):
    """
    Adaptador para pruebas: sin esperas y con la misma salida para la misma entrada.

    `script` sustituye la respuesta por una lista de eventos. Una excepción en la
    lista se lanza en ese punto, por ejemplo un límite 429 a mitad de respuesta.
    """
    load_delay = stream_delay = chat_delay = 0
    embedding_dimension = 8

    def __init__(
        self, script: Optional[Iterable[Union[StreamEvent, Exception]]] = None,
        capabilities: Optional[ModelCapabilities] = None,
    ):
        super().__init__()
        self.script = None if script is None else list(script)
        self._capabilities = capabilities or ModelCapabilities(
            supports_native_tools=True, supports_grammar=True, supports_structured_output=True,
            supports_vision=True, supports_reasoning=True, supports_embeddings=True,
            context_window=ContextWindowSpec(trained=4096),
        )

    def capabilities(self) -> ModelCapabilities:
        return self._capabilities

    def _events(self, request, token):
        if not self.is_loaded:
            raise ModelNotLoadedError()
        if self.script is not None:
            for item in self.script:
                if isinstance(item, Exception):
                    raise item
                yield item
            return

        result = self.chat(request)
        usage = UsageMetrics(prompt_tokens=result.prompt_tokens, completion_tokens=result.completion_tokens)
        choice = request.tool_choice
        if choice == 'required' or isinstance(choice, NamedToolChoice):
            name = choice.name if isinstance(choice, NamedToolChoice) else request.tools[0].name
            yield ToolCallEvent(call=ToolCall(id='call_1', name=name))
            yield usage
            yield StreamEnd(finish_reason='tool_calls')
            return
        for piece in result.text.split(' '):
            yield TextDelta(delta=piece + ' ')
        yield usage
        yield StreamEnd(finish_reason='stop')

    def embed(self, request: EmbeddingRequest) -> EmbeddingResult:
        if not self._capabilities.supports_embeddings:
            raise UnsupportedCapabilityError("El modelo no genera embeddings.")
        if not self.is_loaded:
            raise ModelNotLoadedError()
        digests = (hashlib.sha256(text.encode('utf-8')).digest() for text in request.texts)
        return EmbeddingResult.normalized(
            [[byte + 1.0 for byte in digest[:self.embedding_dimension]] for digest in digests],
            prompt_tokens=sum(map(self.count_tokens, request.texts)),
        )
