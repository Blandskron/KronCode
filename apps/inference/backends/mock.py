import time
from typing import Generator
from .base import InferenceBackend
from ..contracts import GenerationRequest, GenerationResult, HealthResult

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

    def count_tokens(self, text: str) -> int:
        return len(text.split()) # Aproximación burda por palabras
