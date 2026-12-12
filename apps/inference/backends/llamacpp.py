import ctypes
import os
import time
from contextlib import contextmanager
from threading import Lock
from typing import Generator, List, Optional

import psutil

from .base import InferenceBackend, ThinkTagSplitter
from ..cancellation import CancellationToken
from ..contracts import (
    ChatRequest, ContextWindowSpec, GenerationRequest, GenerationResult, HealthResult,
    ModelCapabilities, StreamEnd, UsageMetrics,
)
from ..exceptions import InferenceError, ModelNotLoadedError
from ..optimizer import load_model

try:
    from llama_cpp import Llama
    HAS_LLAMA_CPP = True
except ImportError:
    HAS_LLAMA_CPP = False

_GGML_Q8_0 = 8  # Valor de `GGML_TYPE_Q8_0`.

# En *completion* cruda llama.cpp solo se detiene con el `eos_token_id` del GGUF.
# En los modelos instruct de la familia Llama 3 ese id es `<|end_of_text|>`, pero
# lo que cierra un turno es `<|eot_id|>`, así que sin estas cadenas la generación
# continúa hasta agotar `max_tokens` inventando turnos nuevos.
RAW_COMPLETION_STOPS = ['<|eot_id|>', '<|end_of_text|>', '<|start_header_id|>']


class LlamaCppBackend(InferenceBackend):
    """
    Backend de integración con llama.cpp mediante llama-cpp-python.

    `Llama` no admite uso concurrente: cada generación toma `_lock` y las demás esperan.
    """
    def __init__(self):
        self.llm = None
        self.model_path = None
        self._options = {}
        self.plan = self._shape = None
        self._lock = Lock()
        self.load_count = 0

    def load(self, model_path: str, **kwargs) -> None:
        if not HAS_LLAMA_CPP:
            raise RuntimeError("llama-cpp-python no está instalado.")

        if not os.path.exists(model_path):
            raise FileNotFoundError(f"El modelo no existe en: {model_path}")

        with self._lock:
            if self.llm and (self.model_path, self._options) == (model_path, kwargs):
                return
            self._release()
            self._load(model_path, kwargs)

    def _load(self, model_path, kwargs):
        def start(plan):
            self.llm = Llama(
                model_path=model_path, n_ctx=plan.n_ctx, n_gpu_layers=plan.n_gpu_layers,
                n_threads=plan.n_threads, n_batch=plan.n_batch,
                type_k=_GGML_Q8_0 if plan.cache_type == "q8_0" else None, verbose=False,
            )

        self.plan, self._shape = load_model(
            model_path, self.engine_backends(), start,
            n_ctx=kwargs.get("n_ctx"), n_gpu_layers=kwargs.get("n_gpu_layers"))
        self._notice = self.plan.notice
        self.model_path = model_path
        self._options = dict(kwargs)
        self.load_count += 1

    @staticmethod
    def engine_backends():
        """None si la librería admite gráficas: no indica de qué tipo."""
        try:
            from llama_cpp import llama_supports_gpu_offload

            return None if llama_supports_gpu_offload() else frozenset()
        except ImportError:
            return frozenset()

    def unload(self) -> None:
        with self._lock:
            self._release()

    def _release(self):
        self.llm = None
        self.model_path = None

    @contextmanager
    def _exclusive(self, token: Optional[CancellationToken] = None):
        while not self._lock.acquire(timeout=0.1):
            if token:
                token.raise_if_cancelled()
        try:
            yield
        finally:
            self._lock.release()

    @contextmanager
    def _abortable(self, token):
        """Interrumpir también el procesamiento del prompt, no sólo entre tokens."""
        try:
            import llama_cpp

            install, kind = llama_cpp.llama_set_abort_callback, llama_cpp.ggml_abort_callback
            context = self.llm.ctx
        except (ImportError, AttributeError):
            yield
            return
        callback = kind(lambda _data: token.cancelled)
        install(context, callback, ctypes.c_void_p(None))
        try:
            yield
        finally:
            install(context, kind(0), ctypes.c_void_p(None))
            if token.cancelled:
                self.llm.reset()

    def health(self) -> HealthResult:
        if not HAS_LLAMA_CPP:
            return HealthResult(status='error', error_message="Librería faltante")
        if not self.llm:
            return HealthResult(status='error', error_message="Ningún modelo cargado")

        # El modelo vive en este proceso: se informa la memoria residente de todo KronCode.
        memory = psutil.Process().memory_info().rss / 2**20
        return HealthResult(status='ok', model_name=self.model_path, memory_usage_mb=memory)

    @staticmethod
    def _stops(requested: List[str], extra: List[str] = ()) -> Optional[List[str]]:
        """Une las paradas pedidas con las del motor, sin duplicar."""
        stops = list(requested)
        for candidate in extra:
            if candidate not in stops:
                stops.append(candidate)
        return stops or None

    @staticmethod
    def _finish_reason(raw) -> str:
        """`GenerationResult` solo admite stop/length/error; normalizamos."""
        return raw if raw in ('stop', 'length', 'error') else 'stop'

    # ------------------------------------------------------------------ Chat
    # Camino recomendado: llama-cpp-python aplica la plantilla embebida en el
    # GGUF (`tokenizer.chat_template`) y añade los tokens de fin de turno del
    # modelo al conjunto de parada.

    def _messages(self, request: ChatRequest) -> List[dict]:
        self.check_request(request)
        return [{'role': turn.role, 'content': turn.text} for turn in request.messages]

    def chat(self, request: ChatRequest) -> GenerationResult:
        if not self.llm:
            return GenerationResult(text="", finish_reason='error', error_message="Modelo no cargado")

        with self._exclusive():
            response = self.llm.create_chat_completion(
                messages=self._messages(request),
                max_tokens=request.max_tokens,
                temperature=request.temperature,
                stop=self._stops(request.stop_sequences),
            )

        choice = response['choices'][0]
        usage = response.get('usage') or {}
        content = (choice.get('message') or {}).get('content') or ""

        return GenerationResult(
            text=content.strip(),
            finish_reason=self._finish_reason(choice.get('finish_reason')),
            prompt_tokens=usage.get('prompt_tokens', 0),
            completion_tokens=usage.get('completion_tokens', 0),
            total_tokens=usage.get('total_tokens', 0),
        )

    def chat_stream(self, request: ChatRequest) -> Generator[str, None, None]:
        if not self.llm:
            yield "Error: Modelo no cargado"
            return

        with self._exclusive():
            for choice in self._chunks(request):
                # El primer fragmento solo anuncia el rol y no trae contenido.
                piece = (choice.get('delta') or {}).get('content')
                if piece:
                    yield piece

    def _chunks(self, request):
        for chunk in self.llm.create_chat_completion(
            messages=self._messages(request),
            max_tokens=request.max_tokens,
            temperature=request.temperature,
            stop=self._stops(request.stop_sequences),
            seed=request.seed,
            stream=True,
        ):
            yield chunk['choices'][0]

    def capabilities(self) -> ModelCapabilities:
        if self.plan is None:
            return ModelCapabilities()
        context = self.plan.n_ctx
        return ModelCapabilities(context_window=ContextWindowSpec(
            trained=self._shape.context_length or context, loaded=context))

    def _events(self, request, token):
        with self._exclusive(token):
            if not self.llm:
                raise ModelNotLoadedError()
            started, first, pieces, reason = time.monotonic(), None, 0, 'stop'
            think = ThinkTagSplitter()
            with self._abortable(token):
                try:
                    for choice in self._chunks(request):
                        token.raise_if_cancelled()
                        piece = (choice.get('delta') or {}).get('content')
                        if piece:
                            first = first or time.monotonic()
                            pieces += 1
                            yield from think.feed(piece)
                        if choice.get('finish_reason'):
                            reason = self._finish_reason(choice['finish_reason'])
                except RuntimeError:
                    token.raise_if_cancelled()
                    raise InferenceError("El modelo falló al generar la respuesta.") from None
            yield from think.flush()
            elapsed = time.monotonic() - first if first else 0
            yield UsageMetrics(
                prompt_tokens=max(0, getattr(self.llm, 'n_tokens', 0) - pieces), completion_tokens=pieces,
                ttft_ms=(first - started) * 1000 if first else None,
                tokens_per_second=pieces / elapsed if elapsed > 0.01 else None,
            )
            yield StreamEnd(finish_reason=reason)

    # ------------------------------------------------- Completion cruda
    # Solo para texto libre. Quien la use debe asumir que el modelo no tiene
    # noción de turnos.

    def generate(self, request: GenerationRequest) -> GenerationResult:
        if not self.llm:
            return GenerationResult(text="", finish_reason='error', error_message="Modelo no cargado")

        with self._exclusive():
            response = self.llm(
                request.prompt,
                max_tokens=request.max_tokens,
                temperature=request.temperature,
                stop=self._stops(request.stop_sequences, RAW_COMPLETION_STOPS),
            )

        choice = response['choices'][0]
        usage = response.get('usage') or {}

        return GenerationResult(
            text=choice['text'],
            finish_reason=self._finish_reason(choice.get('finish_reason')),
            prompt_tokens=usage.get('prompt_tokens', 0),
            completion_tokens=usage.get('completion_tokens', 0),
            total_tokens=usage.get('total_tokens', 0),
        )

    def stream(self, request: GenerationRequest) -> Generator[str, None, None]:
        if not self.llm:
            yield "Error: Modelo no cargado"
            return

        with self._exclusive():
            stream = self.llm(
                request.prompt,
                max_tokens=request.max_tokens,
                temperature=request.temperature,
                stop=self._stops(request.stop_sequences, RAW_COMPLETION_STOPS),
                stream=True
            )

            for output in stream:
                yield output['choices'][0]['text']

    def count_tokens(self, text: str) -> int:
        if not self.llm:
            return len(text.split()) # fallback
        return len(self.llm.tokenize(text.encode('utf-8')))
