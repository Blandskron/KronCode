from abc import ABC, abstractmethod
from typing import Generator
from ..contracts import GenerationRequest, GenerationResult, HealthResult

class InferenceBackend(ABC):
    """
    Clase base abstracta para todos los motores de inferencia locales.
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
    def count_tokens(self, text: str) -> int:
        """Retorna la cantidad estimada de tokens para un texto dado."""
        pass
