"""Búsqueda de modelos GGUF en Hugging Face. Sólo se conecta cuando la persona lo pide."""

import re
from dataclasses import dataclass
from pathlib import PurePosixPath
from urllib.parse import quote, urlencode

from apps.inference.exceptions import (
    AuthenticationProviderError, InferenceError, ModelNotFoundError, ProviderUnreachableError, RateLimitProviderError,
)
from apps.inference.http import request_json

from .gguf_inspector import GGUFError, shard_name


HUB = "https://huggingface.co"
TIMEOUT = 15
MAX_RESULTS = 50
_REPO = re.compile(r"[A-Za-z0-9][\w.-]{0,95}/[A-Za-z0-9][\w.-]{0,95}", re.ASCII)
_SHA256 = re.compile(r"[0-9a-f]{64}")
_COMMIT = re.compile(r"[0-9a-f]{40}")
_QUANTIZATION = re.compile(
    r"(?:^|[-._/])((?:UD-)?(?:IQ|TQ|Q)\d(?:_[A-Z0-9]+)*|BF16|FP?16|FP?32|MXFP4)(?=[-._]|$)", re.IGNORECASE)


class HubError(Exception):
    """El mensaje se puede mostrar tal cual. `offline` indica que no hubo conexión."""

    def __init__(self, message, offline=False):
        super().__init__(message)
        self.offline = offline


@dataclass(frozen=True)
class HubRepository:
    id: str
    downloads: int
    likes: int
    license: str
    gated: bool


@dataclass(frozen=True)
class HubFile:
    path: str
    size: int
    sha256: str
    url: str


@dataclass(frozen=True)
class HubVariant:
    """Una cuantización del repositorio, en uno o varios archivos."""

    name: str
    quantization: str
    files: tuple[HubFile, ...]
    complete: bool

    @property
    def size(self):
        return sum(file.size for file in self.files)


@dataclass(frozen=True)
class HubModel:
    repository: HubRepository
    commit: str
    architecture: str
    context_length: int | None
    variants: tuple[HubVariant, ...]


def _text(value):
    return " ".join(value.split())[:200] if isinstance(value, str) else ""


def _count(value):
    return value if type(value) is int and value > 0 else 0


def _is_repository(value):
    return isinstance(value, str) and ".." not in value and _REPO.fullmatch(value) is not None


class HubClient:
    def __init__(self, token="", transport=None):
        self._token = token
        self._transport = transport

    def _get(self, path, expect):
        headers = {"Authorization": f"Bearer {self._token}"} if self._token else {}
        try:
            return request_json(
                "GET", HUB + path, expect=expect, headers=headers, timeout=TIMEOUT, transport=self._transport,
                secrets=(self._token,) if self._token else ())
        except (AuthenticationProviderError, ModelNotFoundError):
            # Hugging Face responde igual si el repositorio no existe y si es privado.
            raise HubError("El repositorio no existe o necesita una clave de Hugging Face con acceso.") from None
        except RateLimitProviderError:
            raise HubError("Hugging Face limitó las consultas. Espera unos minutos.") from None
        except ProviderUnreachableError:
            raise HubError(
                "No se pudo conectar con Hugging Face. Puedes importar un archivo o una carpeta de este equipo.",
                offline=True) from None
        except InferenceError as error:
            raise HubError(error.message) from None

    def search(self, text, limit=20):
        """Repositorios con archivos GGUF, los más descargados primero."""
        query = urlencode({
            "search": str(text).strip()[:200], "filter": "gguf", "sort": "downloads", "direction": -1,
            "limit": max(1, min(int(limit), MAX_RESULTS)), "full": "true"})
        return [self._repository(item) for item in self._get(f"/api/models?{query}", list)
                if isinstance(item, dict) and _is_repository(item.get("id"))]

    def model(self, repository):
        """Archivos GGUF de un repositorio, agrupados por cuantización."""
        if not _is_repository(repository):
            raise HubError("El nombre del repositorio no es válido.")
        data = self._get(f"/api/models/{repository}?blobs=true", dict)
        commit = str(data.get("sha"))
        if not _COMMIT.fullmatch(commit) or not _is_repository(data.get("id")):
            raise HubError("Hugging Face devolvió una respuesta que no se puede leer.")
        details = data["gguf"] if isinstance(data.get("gguf"), dict) else {}
        return HubModel(
            repository=self._repository(data), commit=commit, architecture=_text(details.get("architecture")),
            context_length=_count(details.get("context_length")) or None,
            variants=self._variants(data["id"], commit, data.get("siblings")))

    @staticmethod
    def _repository(data):
        card = data["cardData"] if isinstance(data.get("cardData"), dict) else {}
        tags = data["tags"] if isinstance(data.get("tags"), list) else []
        tagged = next((tag.removeprefix("license:") for tag in tags
                       if isinstance(tag, str) and tag.startswith("license:")), "")
        return HubRepository(
            id=data["id"], downloads=_count(data.get("downloads")), likes=_count(data.get("likes")),
            license=_text(card.get("license")) or _text(tagged), gated=bool(data.get("gated")))

    @staticmethod
    def _variants(repository, commit, siblings):
        groups = {}
        for item in siblings if isinstance(siblings, list) else []:
            path = item.get("rfilename") if isinstance(item, dict) else None
            blob = item.get("lfs") if isinstance(item, dict) else None
            if not isinstance(path, str) or not path.lower().endswith(".gguf") or not isinstance(blob, dict):
                continue
            # Sin hash no se puede verificar la descarga. Los proyectores de visión no son modelos.
            if not _SHA256.fullmatch(str(blob.get("sha256"))) or not _count(blob.get("size")) \
                    or "mmproj" in path.lower():
                continue
            # Fijar la revisión evita mezclar dos versiones del archivo al reanudar una descarga.
            file = HubFile(
                path=path, size=blob["size"], sha256=blob["sha256"],
                url=f"{HUB}/{repository}/resolve/{commit}/{quote(path)}")
            folder, _, name = path.rpartition("/")
            try:
                shard = shard_name(PurePosixPath(path))
            except GGUFError:
                continue
            base, number, total = shard or (name[:-5], 1, 1)
            groups.setdefault((f"{folder}/{base}" if folder else base, total), {})[number] = file
        variants = {}
        # Hay repositorios con la misma versión entera y en partes: se ofrece la entera.
        for (name, total), files in sorted(groups.items(), key=lambda group: group[0][1]):
            complete = len(files) == total
            if name in variants and (variants[name].complete or not complete):
                continue
            found = _QUANTIZATION.findall(name)
            variants[name] = HubVariant(
                name=name, quantization=found[-1].upper() if found else "",
                files=tuple(files[number] for number in sorted(files)), complete=complete)
        return tuple(sorted(variants.values(), key=lambda variant: (variant.size, variant.name)))
