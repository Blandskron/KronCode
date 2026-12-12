"""Lectura segura de cabeceras GGUF v2 y v3, sin cargar tensores ni ejecutar plantillas.

El archivo se trata como entrada hostil: cada longitud y cada contador se comprueba antes
de reservar memoria, y nunca se leen más de `MAX_HEADER_BYTES`.

`scan_chat_template` es un filtro estático. Detiene los ataques conocidos, pero no sustituye
al entorno aislado de Jinja que debe usar el motor al aplicar la plantilla.
"""

import re
import struct
import unicodedata
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path


MAX_HEADER_BYTES = 16 * 2**20
MAX_METADATA_ENTRIES = 4096
MAX_TENSORS = 100_000
MAX_KEY_BYTES = 65_535
MAX_TEMPLATE_BYTES = 2**20
MAX_DIMENSIONS = 4
_WINDOW = 2**20

_STRING, _ARRAY = 8, 9
_SCALARS = {
    0: struct.Struct("<B"), 1: struct.Struct("<b"), 2: struct.Struct("<H"), 3: struct.Struct("<h"),
    4: struct.Struct("<I"), 5: struct.Struct("<i"), 6: struct.Struct("<f"), 7: struct.Struct("<?"),
    10: struct.Struct("<Q"), 11: struct.Struct("<q"), 12: struct.Struct("<d"),
}
_U32, _U64 = _SCALARS[4], _SCALARS[10]
_TENSOR_TAIL = struct.Struct("<IQ")
_TEMPLATE_KEY = "tokenizer.chat_template"

# `general.file_type`: enumeración `llama_ftype` de llama.cpp.
_FILE_TYPES = {
    0: "F32", 1: "F16", 2: "Q4_0", 3: "Q4_1", 7: "Q8_0", 8: "Q5_0", 9: "Q5_1", 10: "Q2_K",
    11: "Q3_K_S", 12: "Q3_K_M", 13: "Q3_K_L", 14: "Q4_K_S", 15: "Q4_K_M", 16: "Q5_K_S", 17: "Q5_K_M",
    18: "Q6_K", 19: "IQ2_XXS", 20: "IQ2_XS", 21: "Q2_K_S", 22: "IQ3_XS", 23: "IQ3_XXS", 24: "IQ1_S",
    25: "IQ4_NL", 26: "IQ3_S", 27: "IQ3_M", 28: "IQ2_S", 29: "IQ2_M", 30: "IQ4_XS", 31: "IQ1_M",
    32: "BF16", 36: "TQ1_0", 37: "TQ2_0", 38: "MXFP4",
}
_GUESSED_FILE_TYPE = 1024
# Enumeración `ggml_type`, para archivos que no declaran `general.file_type`.
_TENSOR_TYPES = {
    0: "F32", 1: "F16", 2: "Q4_0", 3: "Q4_1", 6: "Q5_0", 7: "Q5_1", 8: "Q8_0", 10: "Q2_K", 11: "Q3_K",
    12: "Q4_K", 13: "Q5_K", 14: "Q6_K", 16: "IQ2_XXS", 17: "IQ2_XS", 18: "IQ3_XXS", 19: "IQ1_S",
    20: "IQ4_NL", 21: "IQ3_S", 22: "IQ2_S", 23: "IQ2_M", 29: "IQ1_M", 30: "BF16", 34: "TQ1_0",
    35: "TQ2_0", 39: "MXFP4",
}

_SHARD = re.compile(r"(?P<base>.+)-(?P<number>\d{5})-of-(?P<total>\d{5})\.gguf", re.IGNORECASE)


class GGUFError(ValueError):
    """El archivo no es un GGUF utilizable. El mensaje se puede mostrar tal cual."""


class UnsafeTemplateError(GGUFError):
    """La plantilla de chat contiene construcciones para escapar de Jinja."""


# ------------------------------------------------------------------ Plantillas

_ESCAPE = re.compile(r"\\(?:x([0-9a-fA-F]{2})|u([0-9a-fA-F]{4})|U([0-9a-fA-F]{8})|([0-7]{1,3})|N\{([^}]{1,80})\})")
_LITERAL_JOIN = re.compile(r"""['"][\s()~+]*['"]""")
_THREATS = (
    ("acceso a atributos internos de Python", re.compile(r"(?<![A-Za-z0-9_])__[A-Za-z]|[A-Za-z]__(?![A-Za-z0-9_])")),
    ("acceso a atributos internos de Python", re.compile(
        r"\b(?:func_globals|func_code|[gc]i_frame|[gc]i_code|cr_frame|cr_code|[ft]b?_(?:globals|builtins|frame|back)|mro)\b")),
    ("acceso dinámico a atributos", re.compile(r"\|\s*attr\b|\bgetattr\b|\bformat_map\b")),
    ("ejecución de procesos", re.compile(r"\bpopen\b|\bsubprocess\b|\bos\s*\.\s*system\b", re.IGNORECASE)),
    ("uso de objetos globales de Jinja", re.compile(r"\b(?:lipsum|cycler)\b")),
    ("texto construido para ocultar un nombre", re.compile(
        r"""(['"])_+\1\s*\*|\*\s*(['"])_+\2|(?<![=!<>])=\s*(['"])_+\3|%c""")),
    ("carga de otras plantillas", re.compile(r"\{%[-+]?\s*(?:include|import|from|extends)\b")),
)


def _unescape(match):
    hexadecimal = match[1] or match[2] or match[3]
    try:
        if hexadecimal:
            return chr(int(hexadecimal, 16))
        if match[4]:
            return chr(int(match[4], 8))
        return unicodedata.lookup(match[5])
    except (KeyError, ValueError, OverflowError):
        return match[0]


def scan_chat_template(template):
    """Motivos por los que una plantilla no es segura. Vacío si no se encontró ninguno.

    Se revisa el texto completo y no sólo las expresiones: delimitarlas mal permitiría
    esconder código entre comillas o bloques `raw`.
    """
    decoded = unicodedata.normalize("NFKC", _ESCAPE.sub(_unescape, template))
    joined = _LITERAL_JOIN.sub("", decoded)
    return tuple(dict.fromkeys(
        reason for reason, pattern in _THREATS
        if any(pattern.search(text) for text in (template, decoded, joined))
    ))


# -------------------------------------------------------------------- Cabecera

@dataclass(frozen=True)
class GGUFHeader:
    """Un archivo `.gguf`. Los datos ausentes son None o cadena vacía, nunca una suposición."""

    path: Path
    version: int
    file_size: int
    name: str = ""
    architecture: str = ""
    license: str = ""
    size_label: str = ""
    quantization: str = ""
    parameter_count: int = 0
    tensor_count: int = 0
    context_length: int | None = None
    block_count: int | None = None
    embedding_length: int | None = None
    head_count: int | None = None
    head_count_kv: int | None = None
    key_length: int | None = None
    value_length: int | None = None
    chat_template: str = field(default="", repr=False)
    declares_tools: bool = False
    declares_vision: bool = False
    template_threats: tuple[str, ...] = ()
    shard_index: int = 0
    shard_total: int = 1

    @property
    def status(self):
        return "unsafe_template" if self.template_threats else "ok"


class _Reader:
    """Lectura secuencial con una ventana: en memoria sólo está el tramo en uso."""

    def __init__(self, stream, size):
        self.stream, self.size = stream, size
        self.data, self.position = b"", 0
        self.start = 0  # Posición en el archivo del primer byte de `data`.

    @property
    def offset(self):
        return self.start + self.position

    def require(self, size):
        """Comprobar que quedan `size` bytes dentro del archivo y del límite, sin leerlos."""
        end = self.offset + size
        if end > self.size:
            raise GGUFError("El archivo GGUF está incompleto o dañado.")
        if end > MAX_HEADER_BYTES:
            raise GGUFError("La cabecera del archivo GGUF supera el tamaño permitido.")

    def fill(self, size):
        """Dejar disponibles los `size` bytes siguientes."""
        self.require(size)
        if self.position + size <= len(self.data):
            return
        offset, pending = self.offset, self.data[self.position:]
        self.stream.seek(offset + len(pending))
        self.data = pending + self.stream.read(max(size - len(pending), _WINDOW))
        self.start, self.position = offset, 0
        if size > len(self.data):
            raise GGUFError("El archivo GGUF está incompleto o dañado.")

    def take(self, size):
        self.fill(size)
        start = self.position
        self.position += size
        return self.data[start:self.position]

    def unpack(self, layout):
        return layout.unpack(self.take(layout.size))

    def string(self, limit, what):
        length, = self.unpack(_U64)
        if length > limit:
            raise GGUFError(f"El archivo GGUF declara {what} demasiado largo.")
        try:
            return self.take(length).decode("utf-8")
        except UnicodeDecodeError:
            raise GGUFError(f"El archivo GGUF contiene {what} que no es texto válido.") from None

    def skip(self, size):
        self.require(size)
        self.position += size

    def skip_strings(self, count):
        """Recorrer `count` cadenas.

        Los vocabularios tienen cientos de miles y dominan el tiempo total, así que se avanza
        de ocho en ocho. Un bloque que se sale de la ventana se repite cadena a cadena.
        """
        read = _U64.unpack_from
        while count:
            data, position, blocks, index = self.data, self.position, count // 8, 0
            try:
                for index in range(blocks):
                    here = position
                    here += read(data, here)[0] + 8
                    here += read(data, here)[0] + 8
                    here += read(data, here)[0] + 8
                    here += read(data, here)[0] + 8
                    here += read(data, here)[0] + 8
                    here += read(data, here)[0] + 8
                    here += read(data, here)[0] + 8
                    here += read(data, here)[0] + 8
                    position = here
            except (struct.error, OverflowError):
                blocks = index
            self.position = position
            count -= blocks * 8
            if count:
                length, = self.unpack(_U64)
                self.skip(length)
                count -= 1
        self.require(0)

    def skip_array(self):
        kind, = self.unpack(_U32)
        count, = self.unpack(_U64)
        layout = _SCALARS.get(kind)
        if layout is None and kind != _STRING:
            raise GGUFError("El archivo GGUF usa una lista de un tipo no admitido.")
        # Cada cadena ocupa al menos los 8 bytes de su longitud.
        minimum = count * (layout.size if layout else 8)
        self.require(minimum)
        if layout:
            self.position += minimum
        else:
            self.skip_strings(count)


def _metadata(reader, count):
    values = {}
    seen = set()
    for _ in range(count):
        key = reader.string(MAX_KEY_BYTES, "un nombre de metadato")
        # Con claves repetidas, el motor podría usar una plantilla distinta de la revisada.
        if key in seen:
            raise GGUFError("El archivo GGUF repite un metadato.")
        seen.add(key)
        kind, = reader.unpack(_U32)
        template = key.startswith(_TEMPLATE_KEY)
        if template and kind != _STRING and key != _TEMPLATE_KEY + "s":
            raise GGUFError("La plantilla de chat del archivo GGUF no es texto.")
        if kind in _SCALARS:
            values[key], = reader.unpack(_SCALARS[kind])
        elif kind == _STRING:
            if template or key.startswith(("general.", "split.")):
                values[key] = reader.string(MAX_TEMPLATE_BYTES, "un texto")
            else:
                length, = reader.unpack(_U64)
                reader.skip(length)
        elif kind == _ARRAY:
            reader.skip_array()
        else:
            raise GGUFError("El archivo GGUF usa un tipo de metadato desconocido.")
    return values


def _tensors(reader, count):
    """Elementos por tipo y desplazamiento del último tensor."""
    elements, last = Counter(), 0
    for _ in range(count):
        reader.string(MAX_KEY_BYTES, "un nombre de tensor")
        dimensions, = reader.unpack(_U32)
        if not 1 <= dimensions <= MAX_DIMENSIONS:
            raise GGUFError("El archivo GGUF describe un tensor no válido.")
        size = 1
        for dimension in reader.unpack(struct.Struct(f"<{dimensions}Q")):
            size *= dimension
        if not 0 < size < 2**63:
            raise GGUFError("El archivo GGUF describe un tensor no válido.")
        kind, offset = reader.unpack(_TENSOR_TAIL)
        elements[kind] += size
        last = max(last, offset)
    return elements, last


def _text(values, key):
    value = values.get(key)
    return " ".join(value.split())[:200] if isinstance(value, str) else ""


def _positive(values, key):
    value = values.get(key)
    return value if type(value) is int and value > 0 else None


def _quantization(values, elements):
    declared = values.get("general.file_type")
    if type(declared) is int and declared >= 0:
        known = _FILE_TYPES.get(declared & ~_GUESSED_FILE_TYPE)
        if known:
            return known
    for kind, _ in elements.most_common(1):
        return _TENSOR_TYPES.get(kind, "")
    return ""


def inspect_header(path):
    """Leer la cabecera de un archivo. Lanza `GGUFError` si no es válida."""
    path = Path(path)
    if not path.is_file():
        raise GGUFError("No se encontró el archivo GGUF.")
    try:
        with path.open("rb") as stream:
            size = stream.seek(0, 2)
            stream.seek(0)
            return _parse(path, _Reader(stream, size))
    except OSError:
        raise GGUFError("No se pudo leer el archivo GGUF.") from None


def _parse(path, reader):
    if reader.size < 4 or reader.unpack(struct.Struct("<4s")) != (b"GGUF",):
        raise GGUFError("El archivo no tiene formato GGUF.")
    version, = reader.unpack(_U32)
    if version and not version & 0xFFFF:
        raise GGUFError("KronCode no admite archivos GGUF con orden de bytes big-endian.")
    if version not in (2, 3):
        raise GGUFError(f"KronCode no admite la versión {version} de GGUF.")
    tensor_count, = reader.unpack(_U64)
    entries, = reader.unpack(_U64)
    if tensor_count > MAX_TENSORS or entries > MAX_METADATA_ENTRIES:
        raise GGUFError("El archivo GGUF declara demasiados elementos.")

    values = _metadata(reader, entries)
    elements, last_offset = _tensors(reader, tensor_count)
    alignment = values.get("general.alignment", 32)
    if type(alignment) is not int or not 8 <= alignment <= 2**20 or alignment % 8:
        raise GGUFError("El archivo GGUF declara una alineación no válida.")
    start = -(-reader.offset // alignment) * alignment
    if tensor_count and start + last_offset >= reader.size:
        raise GGUFError("El archivo GGUF está incompleto: faltan datos del modelo.")

    index = values.get("split.no", 0)
    total = values.get("split.count", 0) or 1
    if type(index) is not int or type(total) is not int or not 0 <= index < total:
        raise GGUFError("El archivo GGUF no indica correctamente a qué parte corresponde.")
    architecture = _text(values, "general.architecture")
    if not architecture and index == 0:
        raise GGUFError("El archivo GGUF no indica la arquitectura del modelo.")

    templates = [value for key, value in values.items() if key.startswith(_TEMPLATE_KEY)]
    threats = tuple(dict.fromkeys(reason for text in templates for reason in scan_chat_template(text)))
    return GGUFHeader(
        path=path, version=version, file_size=reader.size,
        name=_text(values, "general.name"), architecture=architecture,
        license=_text(values, "general.license"), size_label=_text(values, "general.size_label"),
        quantization=_quantization(values, elements),
        parameter_count=sum(elements.values()), tensor_count=tensor_count,
        context_length=_positive(values, f"{architecture}.context_length"),
        block_count=_positive(values, f"{architecture}.block_count"),
        embedding_length=_positive(values, f"{architecture}.embedding_length"),
        head_count=_positive(values, f"{architecture}.attention.head_count"),
        head_count_kv=_positive(values, f"{architecture}.attention.head_count_kv"),
        key_length=_positive(values, f"{architecture}.attention.key_length"),
        value_length=_positive(values, f"{architecture}.attention.value_length"),
        chat_template=values.get(_TEMPLATE_KEY, ""),
        declares_tools=any(re.search(r"\btools\b", text) for text in templates),
        declares_vision=values.get("clip.has_vision_encoder") is True or any(
            re.search(r"""['"]image(?:_url)?['"]""", text) for text in templates),
        template_threats=threats, shard_index=index, shard_total=total,
    )


# --------------------------------------------------------------------- Modelos

@dataclass(frozen=True)
class GGUFModel:
    """Un modelo completo, en uno o varios archivos."""

    name: str
    header: GGUFHeader
    files: tuple[Path, ...]
    missing_files: tuple[str, ...] = ()
    file_size: int = 0
    parameter_count: int = 0
    template_threats: tuple[str, ...] = ()

    @property
    def status(self):
        if self.template_threats:
            return "unsafe_template"
        return "incomplete" if self.missing_files else "ok"

    @property
    def entry_point(self):
        """Archivo que se entrega al motor: él localiza las demás partes."""
        return self.files[0]


def _shard_name(path):
    match = _SHARD.fullmatch(path.name)
    if match is None:
        return None
    number, total = int(match["number"]), int(match["total"])
    if not 1 <= number <= total:
        raise GGUFError("El nombre del archivo GGUF no indica una parte válida.")
    return match["base"], number, total


def inspect_model(path):
    """Inspeccionar el modelo al que pertenece `path`, con todas sus partes."""
    path = Path(path)
    shard = _shard_name(path)
    if shard is None:
        header = inspect_header(path)
        if header.shard_total > 1:
            raise GGUFError("El archivo es una parte de un modelo dividido y su nombre no indica cuál.")
        return GGUFModel(
            name=header.name or path.stem, header=header, files=(path,), file_size=header.file_size,
            parameter_count=header.parameter_count, template_threats=header.template_threats,
        )

    base, _, total = shard
    if not path.is_file():
        raise GGUFError("No se encontró el archivo GGUF.")
    # Se listan los archivos presentes: `total` sale del nombre y podría ser enorme.
    present = {}
    for sibling in _gguf_files(path.parent):
        try:
            found = _shard_name(sibling)
        except GGUFError:
            continue
        if found and (found[0], found[2]) == (base, total):
            present[found[1]] = sibling
    headers = []
    for number, sibling in sorted(present.items()):
        header = inspect_header(sibling)
        if (header.shard_index, header.shard_total) != (number - 1, total):
            raise GGUFError(f"El contenido de {sibling.name} no corresponde a la parte que indica su nombre.")
        headers.append(header)
    return GGUFModel(
        name=headers[0].name or base, header=headers[0], files=tuple(header.path for header in headers),
        missing_files=tuple(
            f"{base}-{number:05d}-of-{total:05d}.gguf" for number in range(1, total + 1) if number not in present),
        file_size=sum(header.file_size for header in headers),
        parameter_count=sum(header.parameter_count for header in headers),
        template_threats=tuple(dict.fromkeys(
            reason for header in headers for reason in header.template_threats)),
    )


def require_loadable(path):
    """Devolver el modelo, o explicar por qué no debe cargarse."""
    model = inspect_model(path)
    if model.template_threats:
        raise UnsafeTemplateError(
            f"La plantilla de chat del modelo no es segura: {', '.join(model.template_threats)}.")
    if model.missing_files:
        count = len(model.missing_files)
        more = f" y {count - 3} más" if count > 3 else ""
        raise GGUFError(f"Al modelo le faltan partes: {', '.join(model.missing_files[:3])}{more}.")
    return model


def _gguf_files(folder):
    try:
        return sorted(item for item in Path(folder).iterdir() if item.suffix.lower() == ".gguf" and item.is_file())
    except OSError:
        raise GGUFError("No se pudo leer la carpeta de modelos.") from None


def inspect_folder(folder):
    """Modelos de una carpeta, sin subcarpetas, y los archivos que no se pudieron leer."""
    models, errors, reviewed = [], {}, set()
    for path in _gguf_files(folder):
        if path in reviewed:
            continue
        try:
            model = inspect_model(path)
        except GGUFError as error:
            errors[path] = str(error)
            continue
        reviewed.update(model.files)
        models.append(model)
    return models, errors
