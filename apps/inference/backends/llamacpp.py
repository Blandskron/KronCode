import os
from typing import Generator
from .base import InferenceBackend
from ..contracts import GenerationRequest, GenerationResult, HealthResult

try:
    from llama_cpp import Llama
    HAS_LLAMA_CPP = True
except ImportError:
    HAS_LLAMA_CPP = False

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

    def generate(self, request: GenerationRequest) -> GenerationResult:
        if not self.llm:
            return GenerationResult(text="", finish_reason='error', error_message="Modelo no cargado")
        
        response = self.llm(
            request.prompt,
            max_tokens=request.max_tokens,
            temperature=request.temperature,
            stop=request.stop_sequences,
        )
        
        return GenerationResult(
            text=response['choices'][0]['text'],
            finish_reason=response['choices'][0]['finish_reason'],
            prompt_tokens=response['usage']['prompt_tokens'],
            completion_tokens=response['usage']['completion_tokens'],
            total_tokens=response['usage']['total_tokens']
        )

    def stream(self, request: GenerationRequest) -> Generator[str, None, None]:
        if not self.llm:
            yield "Error: Modelo no cargado"
            return
            
        stream = self.llm(
            request.prompt,
            max_tokens=request.max_tokens,
            temperature=request.temperature,
            stop=request.stop_sequences,
            stream=True
        )
        
        for output in stream:
            yield output['choices'][0]['text']

    def count_tokens(self, text: str) -> int:
        if not self.llm:
            return len(text.split()) # fallback
        return len(self.llm.tokenize(text.encode('utf-8')))
