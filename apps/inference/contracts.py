"""Contratos entre KronCode y cualquier motor de inferencia, local o remoto."""

import base64
import binascii
import math
from typing import Annotated, Any, Dict, List, Literal, Optional, Union

from pydantic import BaseModel, ConfigDict, Field, TypeAdapter, field_validator, model_validator


MAX_IMAGE_BYTES = 10 * 1024 * 1024
MAX_REQUEST_IMAGE_BYTES = 20 * 1024 * 1024
_IMAGE_SIGNATURES = {
    'image/png': lambda data: data.startswith(b'\x89PNG\r\n\x1a\n'),
    'image/jpeg': lambda data: data.startswith(b'\xff\xd8\xff'),
    'image/gif': lambda data: data.startswith((b'GIF87a', b'GIF89a')),
    'image/webp': lambda data: data[:4] == b'RIFF' and data[8:12] == b'WEBP',
}
_NAME = r'^[A-Za-z0-9_-]{1,64}$'


class Contract(BaseModel):
    """Contrato inmutable. Los errores de validación no repiten el valor recibido."""
    model_config = ConfigDict(frozen=True, extra='forbid', hide_input_in_errors=True)


# --------------------------------------------------------- Contenido y herramientas

class TextPart(Contract):
    type: Literal['text'] = 'text'
    text: str


class ImagePart(Contract):
    type: Literal['image'] = 'image'
    media_type: Literal['image/png', 'image/jpeg', 'image/gif', 'image/webp']
    data: str = Field(..., repr=False, max_length=4 * math.ceil(MAX_IMAGE_BYTES / 3), description="Imagen en base64.")

    @model_validator(mode='after')
    def _check_image(self):
        try:
            raw = base64.b64decode(self.data, validate=True)
        except (binascii.Error, ValueError):
            raise ValueError("La imagen no es base64 válido.") from None
        if len(raw) > MAX_IMAGE_BYTES:
            raise ValueError("La imagen supera el tamaño máximo.")
        if not _IMAGE_SIGNATURES[self.media_type](raw):
            raise ValueError("El contenido de la imagen no corresponde a su tipo.")
        return self

    @property
    def size(self):
        return len(self.data) * 3 // 4


ContentPart = Annotated[Union[TextPart, ImagePart], Field(discriminator='type')]


class ToolDefinition(Contract):
    name: str = Field(..., pattern=_NAME)
    description: str = ''
    parameters: Dict[str, Any] = Field(
        default_factory=lambda: {'type': 'object', 'properties': {}}, description="JSON Schema de los argumentos.",
    )

    @field_validator('parameters')
    @classmethod
    def _object_schema(cls, value):
        if value.get('type') != 'object':
            raise ValueError("Los argumentos deben describirse con un esquema de tipo object.")
        return value


class NamedToolChoice(Contract):
    name: str = Field(..., pattern=_NAME)


class ToolCall(Contract):
    id: str = Field(..., min_length=1)
    name: str = Field(..., pattern=_NAME)
    arguments: Dict[str, Any] = Field(default_factory=dict)
    signature: Optional[str] = Field(default=None, repr=False, description="Dato opaco que el proveedor exige devolver.")


class ResponseSchema(Contract):
    name: str = Field(..., pattern=_NAME)
    json_schema: Dict[str, Any]

    @classmethod
    def from_model(cls, model):
        return cls(name=model.__name__, json_schema=model.model_json_schema())


# ------------------------------------------------------------------------ Peticiones

class GenerationRequest(BaseModel):
    prompt: str = Field(..., description="El prompt o texto de entrada para el modelo.")
    max_tokens: int = Field(default=1024, description="Número máximo de tokens a generar.")
    temperature: float = Field(default=0.7, description="Temperatura para la generación.")
    stop_sequences: List[str] = Field(default_factory=list, description="Secuencias donde detener la generación.")
    stream: bool = Field(default=False, description="Si es True, retornará un generador de tokens.")


class ChatTurn(Contract):
    role: Literal['system', 'user', 'assistant', 'tool'] = Field(..., description="Rol del turno.")
    content: Union[str, List[ContentPart]] = Field(..., description="Contenido del turno.")
    tool_calls: List[ToolCall] = Field(default_factory=list, description="Llamadas pedidas por el asistente.")
    tool_call_id: Optional[str] = Field(default=None, description="Llamada a la que responde un turno `tool`.")

    @model_validator(mode='after')
    def _check_turn(self):
        if (self.role == 'tool') != bool(self.tool_call_id):
            raise ValueError("Un turno `tool`, y sólo él, debe indicar `tool_call_id`.")
        if self.tool_calls and self.role != 'assistant':
            raise ValueError("Sólo el asistente puede pedir herramientas.")
        if self.images and self.role != 'user':
            raise ValueError("Sólo el usuario puede enviar imágenes.")
        return self

    @property
    def text(self):
        if isinstance(self.content, str):
            return self.content
        return '\n'.join(part.text for part in self.content if isinstance(part, TextPart))

    @property
    def images(self):
        return [] if isinstance(self.content, str) else [p for p in self.content if isinstance(p, ImagePart)]


class ChatRequest(Contract):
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
    seed: Optional[int] = Field(default=None, ge=0, description="Semilla, si el motor la admite.")
    tools: List[ToolDefinition] = Field(default_factory=list, description="Herramientas disponibles.")
    tool_choice: Union[Literal['auto', 'none', 'required'], NamedToolChoice] = 'auto'
    response_schema: Optional[ResponseSchema] = Field(default=None, description="Esquema de una respuesta estructurada.")

    @model_validator(mode='after')
    def _check_request(self):
        names = [tool.name for tool in self.tools]
        if len(names) != len(set(names)):
            raise ValueError("Hay herramientas con el mismo nombre.")
        if self.tool_choice == 'required' and not names:
            raise ValueError("`tool_choice` exige al menos una herramienta.")
        if isinstance(self.tool_choice, NamedToolChoice) and self.tool_choice.name not in names:
            raise ValueError("`tool_choice` nombra una herramienta que no está en la petición.")
        if sum(image.size for turn in self.messages for image in turn.images) > MAX_REQUEST_IMAGE_BYTES:
            raise ValueError("Las imágenes de la petición superan el tamaño máximo.")
        return self


class EmbeddingRequest(Contract):
    texts: List[Annotated[str, Field(min_length=1)]] = Field(..., min_length=1, max_length=2048)


# ------------------------------------------------------------------------ Resultados

class GenerationResult(BaseModel):
    text: str = Field(..., description="Texto generado.")
    tool_calls: List[ToolCall] = Field(default_factory=list, description="Llamadas a herramientas pedidas.")
    finish_reason: Literal['stop', 'length', 'tool_calls', 'cancelled', 'error'] = Field(..., description="Razón por la que se detuvo la generación.")
    prompt_tokens: int = Field(default=0, description="Tokens en el prompt.")
    completion_tokens: int = Field(default=0, description="Tokens generados.")
    total_tokens: int = Field(default=0, description="Total de tokens usados.")
    error_message: Optional[str] = Field(default=None, description="Mensaje de error si la generación falló.")


class HealthResult(BaseModel):
    status: Literal['ok', 'error', 'loading'] = Field(..., description="Estado del backend.")
    model_name: Optional[str] = Field(default=None, description="Nombre del modelo actualmente cargado.")
    memory_usage_mb: float = Field(default=0.0, description="Memoria usada por el backend en MB.")
    error_message: Optional[str] = Field(default=None, description="Mensaje de error si el estado es 'error'.")


class EmbeddingResult(Contract):
    """Vectores en el orden de los textos, todos finitos y de la misma dimensión."""
    vectors: List[List[float]] = Field(..., min_length=1, repr=False)
    dimension: int = Field(..., gt=0)
    prompt_tokens: int = Field(default=0, ge=0)

    @model_validator(mode='after')
    def _check_vectors(self):
        for vector in self.vectors:
            if len(vector) != self.dimension or not all(map(math.isfinite, vector)):
                raise ValueError("Los vectores deben ser finitos y tener la dimensión declarada.")
        return self

    @classmethod
    def normalized(cls, vectors, **fields):
        """Crear el resultado con vectores de longitud 1."""
        unit = []
        for vector in vectors:
            length = math.hypot(*vector)
            if not length or not math.isfinite(length):
                raise ValueError("No se puede normalizar un vector nulo o no finito.")
            unit.append([value / length for value in vector])
        return cls(vectors=unit, dimension=len(unit[0]) if unit else 0, **fields)


# --------------------------------------------------------- Capacidades, uso y costos

class ContextWindowSpec(Contract):
    trained: int = Field(..., gt=0, description="Ventana con la que se entrenó el modelo.")
    loaded: Optional[int] = Field(default=None, gt=0, description="Ventana cargada en memoria.")

    @property
    def effective(self):
        return min(self.trained, self.loaded or self.trained)


class ModelCapabilities(Contract):
    """Lo no declarado se considera no admitido."""
    supports_native_tools: bool = False
    supports_grammar: bool = False
    supports_structured_output: bool = False
    supports_vision: bool = False
    supports_reasoning: bool = False
    supports_embeddings: bool = False
    context_window: Optional[ContextWindowSpec] = None


class RateLimitStatus(Contract):
    remaining_requests: Optional[int] = Field(default=None, ge=0)
    remaining_tokens: Optional[int] = Field(default=None, ge=0)
    reset_after_seconds: Optional[float] = Field(default=None, ge=0)


class ModelPricing(Contract):
    """Precio en USD por millón de tokens."""
    input_per_million: float = Field(..., ge=0, allow_inf_nan=False)
    output_per_million: float = Field(..., ge=0, allow_inf_nan=False)

    def estimate(self, prompt_tokens, completion_tokens):
        return (prompt_tokens * self.input_per_million + completion_tokens * self.output_per_million) / 1_000_000


# ------------------------------------------------------------------ Eventos de stream
# Un stream termina siempre con un único `StreamEnd`. Si falla, lo precede un `StreamError`.

class TextDelta(Contract):
    type: Literal['text_delta'] = 'text_delta'
    delta: str


class ReasoningDelta(Contract):
    type: Literal['reasoning_delta'] = 'reasoning_delta'
    delta: str


class ToolCallEvent(Contract):
    """Llamada completa: los adaptadores reúnen los fragmentos del proveedor."""
    type: Literal['tool_call'] = 'tool_call'
    call: ToolCall


class UsageMetrics(Contract):
    type: Literal['usage'] = 'usage'
    prompt_tokens: int = Field(default=0, ge=0)
    completion_tokens: int = Field(default=0, ge=0)
    ttft_ms: Optional[float] = Field(default=None, ge=0)
    tokens_per_second: Optional[float] = Field(default=None, ge=0)
    estimated_cost_usd: Optional[float] = Field(default=None, ge=0, description="None si se desconoce el precio.")
    rate_limit: Optional[RateLimitStatus] = None


class StreamError(Contract):
    type: Literal['error'] = 'error'
    code: str
    message: str
    retryable: bool = False
    retry_after_seconds: Optional[float] = Field(default=None, ge=0)


class StreamEnd(Contract):
    type: Literal['end'] = 'end'
    finish_reason: Literal['stop', 'length', 'tool_calls', 'cancelled', 'error']


StreamEvent = Annotated[
    Union[TextDelta, ReasoningDelta, ToolCallEvent, UsageMetrics, StreamError, StreamEnd], Field(discriminator='type'),
]
STREAM_EVENT = TypeAdapter(StreamEvent)
