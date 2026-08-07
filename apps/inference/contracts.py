from pydantic import BaseModel, Field
from typing import Optional, List, Dict, Any, Literal

class GenerationRequest(BaseModel):
    prompt: str = Field(..., description="El prompt o texto de entrada para el modelo.")
    max_tokens: int = Field(default=1024, description="Número máximo de tokens a generar.")
    temperature: float = Field(default=0.7, description="Temperatura para la generación.")
    stop_sequences: List[str] = Field(default_factory=list, description="Secuencias donde detener la generación.")
    stream: bool = Field(default=False, description="Si es True, retornará un generador de tokens.")

class ChatTurn(BaseModel):
    role: Literal['system', 'user', 'assistant'] = Field(..., description="Rol del turno.")
    content: str = Field(..., description="Contenido del turno.")

class ChatRequest(BaseModel):
    """
    Petición conversacional: el backend es quien aplica la plantilla de chat del
    modelo. Nunca se debe formatear el diálogo a mano en las vistas, porque cada
    familia de modelos usa sus propios tokens de turno y un formato ajeno hace
    que el modelo se dedique a completar el guion en lugar de responder.
    """
    messages: List[ChatTurn] = Field(..., min_length=1, description="Historial en orden cronológico.")
    max_tokens: int = Field(default=1024, description="Número máximo de tokens a generar.")
    temperature: float = Field(default=0.7, description="Temperatura para la generación.")
    stop_sequences: List[str] = Field(default_factory=list, description="Secuencias de parada adicionales a las del modelo.")
    stream: bool = Field(default=False, description="Si es True, retornará un generador de tokens.")

class GenerationResult(BaseModel):
    text: str = Field(..., description="Texto generado.")
    finish_reason: Literal['stop', 'length', 'error'] = Field(..., description="Razón por la que se detuvo la generación.")
    prompt_tokens: int = Field(default=0, description="Tokens en el prompt.")
    completion_tokens: int = Field(default=0, description="Tokens generados.")
    total_tokens: int = Field(default=0, description="Total de tokens usados.")
    error_message: Optional[str] = Field(default=None, description="Mensaje de error si la generación falló.")

class HealthResult(BaseModel):
    status: Literal['ok', 'error', 'loading'] = Field(..., description="Estado del backend.")
    model_name: Optional[str] = Field(default=None, description="Nombre del modelo actualmente cargado.")
    memory_usage_mb: float = Field(default=0.0, description="Memoria usada por el backend en MB.")
    error_message: Optional[str] = Field(default=None, description="Mensaje de error si el estado es 'error'.")
