from typing import Dict, Type
from .backends.base import InferenceBackend
from .backends.mock import MockBackend
from .backends.llamacpp import LlamaCppBackend

class BackendRegistry:
    _backends: Dict[str, Type[InferenceBackend]] = {
        'mock': MockBackend,
        'llamacpp': LlamaCppBackend,
    }

    @classmethod
    def register(cls, name: str, backend_class: Type[InferenceBackend]):
        cls._backends[name] = backend_class

    @classmethod
    def get_backend(cls, name: str) -> Type[InferenceBackend]:
        if name not in cls._backends:
            raise ValueError(f"Backend '{name}' no está registrado.")
        return cls._backends[name]

# Registry global para la app
registry = BackendRegistry()
