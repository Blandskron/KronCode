import time
from typing import Generator
from .base import InferenceBackend
from ..contracts import ChatRequest, GenerationRequest, GenerationResult, HealthResult

class MockBackend(InferenceBackend):
    """
    Backend de prueba que no requiere modelos reales. 
    Ideal para testing de la interfaz web y orquestador.
    """
    def __init__(self):
        self.is_loaded = False
        self.current_model = None

    def load(self, model_path: str, **kwargs) -> None:
        self.is_loaded = True
        self.current_model = model_path
        time.sleep(1) # Simula tiempo de carga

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
            time.sleep(0.1) # Simular latencia de tokens

    def chat(self, request: ChatRequest) -> GenerationResult:
        if not self.is_loaded:
            return GenerationResult(
                text="", finish_reason='error', error_message="Model not loaded"
            )

        last_user = next(
            (t.content for t in reversed(request.messages) if t.role == 'user'), ""
        )
        response = f"Respuesta simulada a: '{last_user[:40]}'"
        completion_tokens = self.count_tokens(response)
        prompt_tokens = sum(self.count_tokens(t.content) for t in request.messages)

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
            time.sleep(0.05) # Simular latencia de tokens

    def count_tokens(self, text: str) -> int:
        return len(text.split()) # Aproximación burda por palabras
