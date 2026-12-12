"""Ajustes de carga de un modelo GGUF según la memoria libre del equipo.

`plan_load` sólo calcula: sirve para cargar un modelo y para valorar uno que aún no se ha
descargado. `load_model` comprueba el archivo, carga con esos ajustes y, si falla la gráfica,
repite la carga en el procesador.
"""

import logging
from dataclasses import dataclass, replace

from apps.core.hardware import hardware
from apps.models_registry.gguf_inspector import GGUFError, require_loadable

from .exceptions import InferenceCancelledError, ModelNotLoadedError, OutOfMemoryInferenceError


logger = logging.getLogger(__name__)

GIB = 2**30
# Parte de la memoria libre que se usa: el resto queda para el sistema y otros programas.
GPU_SHARE, RAM_SHARE = 0.88, 0.75
# Memoria de trabajo del motor, en la gráfica y en la RAM.
COMPUTE_BUFFER = 512 * 2**20
CONTEXTS = (32768, 16384, 8192, 4096)
# Con parte del modelo en el procesador, un contexto mayor haría muy lenta cada respuesta.
CPU_CONTEXT = 8192
SMALL_RAM = 8 * GIB
# Para modelos que no describen sus capas: valores típicos, redondeados al alza.
DEFAULT_LAYERS = 32
DEFAULT_KV_RATIO = 32768

# Bytes por valor. `q8_0` guarda 32 valores en 34 bytes.
_CACHE_BYTES = {"f16": 2.0, "q8_0": 34 / 32}


@dataclass(frozen=True)
class ModelShape:
    """Datos del modelo que determinan su memoria. Sólo el tamaño es imprescindible."""

    name: str
    weights: int
    layers: int | None = None
    context_length: int | None = None
    # Valores por token de las claves y de los valores de la caché, sumando todas las capas.
    cache_keys: int | None = None
    cache_values: int | None = None

    @classmethod
    def from_model(cls, model):
        header = model.header
        keys = values = None
        if header.block_count and header.embedding_length:
            heads = header.head_count or 1
            # Sin dato de grupos (o si cambia en cada capa) se supone el caso que más ocupa.
            groups = header.head_count_kv or heads
            width = header.embedding_length // heads
            keys = header.block_count * groups * (header.key_length or width)
            values = header.block_count * groups * (header.value_length or width)
        return cls(
            name=model.name, weights=model.file_size, layers=header.block_count,
            context_length=header.context_length, cache_keys=keys, cache_values=values)

    def cache_size(self, n_ctx, cache_type="f16"):
        """Bytes de la caché KV. Sólo se comprimen las claves: no todas las versiones del motor
        admiten comprimir los valores."""
        if self.cache_keys is None or self.cache_values is None:
            keys = values = self.weights / DEFAULT_KV_RATIO / 4
        else:
            keys, values = self.cache_keys, self.cache_values
        return int(n_ctx * (keys * _CACHE_BYTES[cache_type] + values * _CACHE_BYTES["f16"]))


@dataclass(frozen=True)
class LoadPlan:
    # optimal: todo en la gráfica · hybrid: repartido · cpu: sólo procesador · risk: no cabe con margen
    rating: str
    n_ctx: int
    n_gpu_layers: int
    n_threads: int
    n_batch: int
    cache_type: str
    memory_required: int
    memory_available: int
    # La carga superaría la memoria libre y podría congelar el equipo.
    blocked: bool = False
    notice: str = ""


class _Memory:
    """Memoria utilizable por un motor que admite los aceleradores `backends` (None: cualquiera)."""

    def __init__(self, profile, backends, allow_integrated):
        usable = [gpu for gpu in profile.gpus
                  if gpu.memory_total and (backends is None or backends & set(gpu.backends))]
        dedicated = [gpu for gpu in usable if not gpu.shared_memory]
        # Una integrada por Vulkan no suele ser más rápida que el procesador: sólo si se pide.
        shared = [gpu for gpu in usable if gpu.shared_memory
                  and (allow_integrated or {"cuda", "metal"} & set(gpu.backends))]
        self.unified = bool(shared) and not dedicated
        # Sin dato de memoria libre se cuenta sólo con la mitad.
        free = [gpu.memory_total // 2 if gpu.memory_free is None else gpu.memory_free
                for gpu in dedicated or shared[:1]]
        self.has_gpu = bool(free)
        self.gpu_safe = sum(max(0, int(size * GPU_SHARE) - COMPUTE_BUFFER) for size in free)
        self.ram_safe = int(profile.ram_available * RAM_SHARE) - COMPUTE_BUFFER
        self.ram = profile.ram_available

    def fits(self, on_gpu, on_cpu):
        in_ram = on_gpu + on_cpu if self.unified else on_cpu
        return on_gpu <= self.gpu_safe and in_ram <= self.ram_safe


def plan_load(shape, profile, backends=None, *, n_ctx=None, n_gpu_layers=None):
    """Elegir los ajustes más rápidos que caben con margen.

    `n_ctx` y `n_gpu_layers` fijan un ajuste a mano. Nunca anulan el bloqueo por falta de memoria.
    """
    memory = _Memory(profile, backends, allow_integrated=bool(n_gpu_layers))
    layers = (shape.layers or DEFAULT_LAYERS) + 1  # La capa de salida también se puede mover.

    def contexts(limit):
        if n_ctx:
            return (n_ctx,)
        limit = min(limit, shape.context_length or limit)
        return tuple(size for size in CONTEXTS if size <= limit) or (limit,)

    def split(context, cache, on_gpu):
        size = shape.weights + shape.cache_size(context, cache)
        part = size * on_gpu // layers
        return part, size - part

    def most_layers(context, cache):
        if not memory.has_gpu:
            return 0
        return min(layers, memory.gpu_safe * layers // max(1, sum(split(context, cache, 0))))

    cpu_limit = min(CONTEXTS) if profile.ram_total <= SMALL_RAM else CPU_CONTEXT

    def attempts():
        if n_gpu_layers is not None:
            fixed = min(max(0, n_gpu_layers), layers) if memory.has_gpu else 0
            limit = max(CONTEXTS) if fixed == layers else cpu_limit
            yield from ((context, cache, fixed) for cache in _CACHE_BYTES for context in contexts(limit))
            return
        if memory.has_gpu:
            yield from ((context, cache, layers) for cache in _CACHE_BYTES for context in contexts(max(CONTEXTS)))
            if not memory.unified:
                for cache in _CACHE_BYTES:
                    for context in contexts(CPU_CONTEXT):
                        if found := most_layers(context, cache):
                            yield context, cache, found
        yield from ((context, cache, 0) for cache in _CACHE_BYTES for context in contexts(cpu_limit))

    for context, cache, on_gpu in attempts():
        if memory.fits(*split(context, cache, on_gpu)):
            rating = "optimal" if on_gpu == layers else "hybrid" if on_gpu else "cpu"
            break
    else:
        # `attempts` termina en su opción más ligera: sólo falta repartirla.
        rating = "risk"
        if n_gpu_layers is None and not memory.unified:
            on_gpu = most_layers(context, cache)

    in_gpu, in_ram = split(context, cache, on_gpu)
    required = in_gpu + in_ram + COMPUTE_BUFFER
    # Lo que va a una gráfica propia no ocupa RAM.
    available = memory.ram + (0 if memory.unified else in_gpu)
    notice = ""
    if rating == "risk":
        notice = (f"«{shape.name}» ocupa casi toda la memoria libre. El equipo puede ir lento: "
                  "cierra otros programas o elige un modelo más pequeño.")
    elif n_gpu_layers and not memory.has_gpu:
        notice = "El motor no encontró ninguna gráfica utilizable. El modelo se cargó en el procesador."
    return LoadPlan(
        rating=rating, n_ctx=context, n_gpu_layers=on_gpu, n_threads=max(1, profile.cpu.physical_cores - 1),
        n_batch=256 if profile.ram_total <= SMALL_RAM else 512, cache_type=cache, memory_required=required,
        memory_available=available, blocked=required > available, notice=notice)


def _gigabytes(size):
    return f"{size / GIB:.1f}".replace(".", ",") + " GB"


def _require_memory(shape, plan):
    if plan.blocked:
        raise OutOfMemoryInferenceError(
            f"«{shape.name}» necesita unos {_gigabytes(plan.memory_required)} de memoria y hay "
            f"{_gigabytes(plan.memory_available)} libres. Cierra otros programas o elige un modelo más pequeño.")


def load_model(path, backends, start, *, n_ctx=None, n_gpu_layers=None):
    """Cargar con `start(plan)` y devolver el plan usado y los datos del modelo."""
    try:
        shape = ModelShape.from_model(require_loadable(path))
    except GGUFError as error:
        raise ModelNotLoadedError(str(error)) from None
    plan = plan_load(shape, hardware.profile(refresh=True), backends, n_ctx=n_ctx, n_gpu_layers=n_gpu_layers)
    _require_memory(shape, plan)
    try:
        start(plan)
        return plan, shape
    except InferenceCancelledError:
        raise
    except Exception as error:
        if not plan.n_gpu_layers:
            raise
        logger.warning("Falló la carga en la gráfica (%s). Se repite en el procesador.", type(error).__name__)
    plan = plan_load(shape, hardware.profile(), frozenset(), n_ctx=n_ctx)
    _require_memory(shape, plan)
    start(plan)
    reason = "La gráfica falló al cargar el modelo. Se cargó en el procesador y responderá más despacio."
    return replace(plan, notice=f"{reason} {plan.notice}".strip()), shape
