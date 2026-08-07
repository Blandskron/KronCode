from abc import ABC, abstractmethod
from typing import Generator
from ..contracts import ChatRequest, GenerationRequest, GenerationResult, HealthResult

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

    @abstractmethod
    def count_tokens(self, text: str) -> int:
        """Retorna la cantidad estimada de tokens para un texto dado."""
        pass
