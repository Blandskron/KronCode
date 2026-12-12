import os
from typing import Generator, List, Optional
from .base import InferenceBackend
from ..contracts import ChatRequest, GenerationRequest, GenerationResult, HealthResult

try:
    from llama_cpp import Llama
    HAS_LLAMA_CPP = True
except ImportError:
    HAS_LLAMA_CPP = False

# En *completion* cruda llama.cpp solo se detiene con el `eos_token_id` del GGUF.
# En los modelos instruct de la familia Llama 3 ese id es `<|end_of_text|>`, pero
# lo que cierra un turno es `<|eot_id|>`, así que sin estas cadenas la generación
# continúa hasta agotar `max_tokens` inventando turnos nuevos.
RAW_COMPLETION_STOPS = ['<|eot_id|>', '<|end_of_text|>', '<|start_header_id|>']


class LlamaCppBackend(InferenceBackend):
    """
    Backend de integración con llama.cpp mediante llama-cpp-python.
    """
    def __init__(self):
        self.llm = None
        self.model_path = None

    def load(self, model_path: str, **kwargs) -> None:
        if not HAS_LLAMA_CPP:
            raise RuntimeError("llama-cpp-python no está instalado.")

        if not os.path.exists(model_path):
            raise FileNotFoundError(f"El modelo no existe en: {model_path}")

        # Configuración por defecto, personalizable via kwargs
        n_ctx = kwargs.get('n_ctx', 2048)
        n_gpu_layers = kwargs.get('n_gpu_layers', 0) # 0 para CPU only

        self.llm = Llama(
            model_path=model_path,
            n_ctx=n_ctx,
            n_gpu_layers=n_gpu_layers,
            verbose=False
        )
        self.model_path = model_path

    def unload(self) -> None:
        if self.llm:
            del self.llm
            self.llm = None
            self.model_path = None

    def health(self) -> HealthResult:
        if not HAS_LLAMA_CPP:
            return HealthResult(status='error', error_message="Librería faltante")
        if not self.llm:
            return HealthResult(status='error', error_message="Ningún modelo cargado")

        return HealthResult(status='ok', model_name=self.model_path)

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

        stream = self.llm.create_chat_completion(
            messages=self._messages(request),
            max_tokens=request.max_tokens,
            temperature=request.temperature,
            stop=self._stops(request.stop_sequences),
            stream=True,
        )

        for chunk in stream:
            # El primer fragmento solo anuncia el rol y no trae contenido.
            delta = chunk['choices'][0].get('delta') or {}
            piece = delta.get('content')
            if piece:
                yield piece

    # ------------------------------------------------- Completion cruda
    # Solo para texto libre. Quien la use debe asumir que el modelo no tiene
    # noción de turnos.

    def generate(self, request: GenerationRequest) -> GenerationResult:
        if not self.llm:
            return GenerationResult(text="", finish_reason='error', error_message="Modelo no cargado")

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
