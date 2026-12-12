"""Administrar los modelos de este equipo: registrar, descargar, cargar, asignar, medir y eliminar.

Los modelos de la carpeta de KronCode los ven todas las cuentas. Los que están en otra carpeta
se enlazan sin copiarlos y sólo los ve quien los enlazó.
"""

import os
import shutil
import time
from functools import lru_cache
from pathlib import Path

from django.conf import settings
from django.db import transaction
from django.db.models import Q
from django.db.utils import DatabaseError

from apps.accounts.vault import VaultError, mask, vault
from apps.audit.models import AuditEvent
from apps.core.hardware import hardware
from apps.inference import gateway
from apps.inference.backends.llama_server import engine_backends, find_llama_server
from apps.inference.backends.llamacpp import HAS_LLAMA_CPP, LlamaCppBackend
from apps.inference.exceptions import InferenceError
from apps.inference.http import request_json
from apps.inference.optimizer import ModelShape, plan_load
from apps.projects.services import CanonicalPathGuard, FileSystemException
from apps.runtime.downloader import DISK_MARGIN, DownloadError, downloads

from . import benchmark
from .gguf_inspector import GGUFError, inspect_folder, inspect_model
from .hf_client import HubClient, HubError
from .models import LocalModel, ModelRoleAssignment, ProviderConfig


MAX_DEPTH = 5
MAX_FOLDERS = 2000
BUSY_TIMEOUT = 2
MIN_CONTEXT, MAX_CONTEXT = 256, 2**20
# Los dispositivos del motor no cambian a menudo y preguntarlos inicia un proceso.
DEVICES_TTL = 60
# Arquitectura de los proyectores de visión: acompañan a un modelo, no son uno.
_PROJECTOR = "clip"


class ModelManagerError(Exception):
    """La operación no se puede hacer. El mensaje se puede mostrar tal cual."""


class HubUnavailable(ModelManagerError):
    """No hay conexión con Hugging Face."""


# ------------------------------------------------------------------- Registro

def visible_models(user):
    return LocalModel.objects.filter(Q(user=user) | Q(user=None))


def _is_projector(model):
    return model.header.architecture.lower() == _PROJECTOR


def _record(user, model, **extra):
    """Crear o actualizar la ficha de un modelo con los datos de su cabecera."""
    header, shape = model.header, ModelShape.from_model(model)
    values = {
        "name": model.name[:200], "file_size": model.file_size, "file_count": len(model.files),
        "status": model.status, "architecture": header.architecture, "parameters": header.size_label,
        "quantization": header.quantization, "license": header.license, "context_length": header.context_length,
        "capabilities": {"tools": header.declares_tools, "vision": header.declares_vision,
                         "embeddings": "bert" in header.architecture.lower()},
        "shape": {"layers": shape.layers, "cache_keys": shape.cache_keys, "cache_values": shape.cache_values},
        **extra,
    }
    return LocalModel.objects.update_or_create(user=user, file_path=str(model.entry_point), defaults=values)[0]


def _folders(root):
    """La carpeta y sus subcarpetas, sin seguir enlaces ni entrar en las ocultas."""
    count = 0
    for current, names, _ in os.walk(root, followlinks=False):
        count += 1
        if count > MAX_FOLDERS:
            raise ModelManagerError("La carpeta contiene demasiadas subcarpetas. Elige una más concreta.")
        path = Path(current)
        deep = len(path.relative_to(root).parts) >= MAX_DEPTH
        names[:] = [] if deep else sorted(
            name for name in names
            if not name.startswith(".") and not (path / name).is_symlink() and not (path / name).is_junction())
        yield path


def _inspect_tree(root):
    models, errors = [], []
    for folder in _folders(root):
        try:
            found, failed = inspect_folder(folder)
        except GGUFError as error:
            errors.append({"file": folder.name, "error": str(error)})
            continue
        models += [model for model in found if not _is_projector(model)]
        errors += [{"file": path.name, "error": message} for path, message in failed.items()]
    return models, errors


def scan():
    """Poner al día el catálogo de la carpeta de KronCode. Devuelve los archivos que no se pudieron leer."""
    root = settings.LOCAL_PATHS.models
    models, errors = _inspect_tree(root.resolve()) if root.is_dir() else ([], [])
    with transaction.atomic():
        found = [_record(None, model).pk for model in models]
        known = {str(part) for model in models for part in model.files}
        for model in LocalModel.objects.filter(user=None).exclude(pk__in=found):
            # Un archivo que sigue ahí pero no se pudo leer conserva su ficha: guarda ajustes y medición.
            if model.file_path in known or not Path(model.file_path).is_file():
                model.delete()
    return errors


def register_download(path, *, source="", sha256=""):
    """Registrar un archivo recién descargado y verificado."""
    model = inspect_model(path)
    if _is_projector(model):
        return None
    with transaction.atomic():
        # Las partes de un modelo terminan en cualquier orden: la ficha pasa a la primera disponible.
        hashes = {Path(path).name: sha256}
        for other in LocalModel.objects.filter(user=None, file_path__in=[str(part) for part in model.files]):
            hashes = {**other.file_hashes, **hashes}
            if other.file_path != str(model.entry_point):
                other.delete()
        return _record(None, model, source=source, file_hashes=hashes)


def _external_path(path):
    path = Path(str(path).strip())
    if not path.is_absolute():
        raise ModelManagerError("Indica la ruta completa del archivo o de la carpeta.")
    try:
        is_folder = path.is_dir()
        root = CanonicalPathGuard.resolve_root(path if is_folder else path.parent)
    except (FileSystemException, OSError, ValueError):
        raise ModelManagerError("No se puede usar esa ruta.") from None
    managed = settings.LOCAL_PATHS.models.resolve()
    if root.is_relative_to(managed) or (is_folder and managed.is_relative_to(root)):
        raise ModelManagerError("Esa ruta incluye la carpeta de modelos de KronCode, que ya está en el catálogo.")
    return root if is_folder else root / path.name


def link(user, path):
    """Enlazar un archivo o todos los modelos de una carpeta, sin copiarlos.

    Devuelve los modelos enlazados y los archivos que no se pudieron leer.
    """
    path = _external_path(path)
    if path.is_dir():
        models, errors = _inspect_tree(path)
        if not models and not errors:
            raise ModelManagerError("No hay modelos GGUF en esa carpeta.")
    else:
        if path.suffix.lower() != ".gguf":
            raise ModelManagerError("Elige un archivo con extensión .gguf.")
        try:
            models, errors = [inspect_model(path)], []
        except GGUFError as error:
            raise ModelManagerError(str(error)) from None
        if _is_projector(models[0]):
            raise ModelManagerError("Ese archivo es un proyector de visión, no un modelo.")
    with transaction.atomic():
        return [_record(user, model) for model in models], errors


def _check_visible(user, model):
    if model.is_external and model.user_id != user.pk:
        raise ModelManagerError("El modelo no existe.")


def remove(user, model, *, delete_files=False, confirmation=""):
    """Quitar un modelo del catálogo.

    Uno externo sólo se desenlaza. Para borrar sus archivos hay que pedirlo y escribir además el
    nombre del archivo en `confirmation`.
    """
    _check_visible(user, model)
    path = Path(model.file_path)
    if not model.is_external and not delete_files:
        raise ModelManagerError("El modelo está en la carpeta de KronCode: quitarlo borra sus archivos. Confírmalo.")
    if delete_files and model.is_external and confirmation != path.name:
        raise ModelManagerError(f"Para borrar un archivo externo, escribe su nombre: {path.name}")
    roles = [ModelRoleAssignment.Role(role).label for role in ModelRoleAssignment.objects.filter(
        user=user, model=model.file_path, provider__kind__in=ProviderConfig.IN_PROCESS).values_list("role", flat=True)]
    if roles:
        raise ModelManagerError(f"El modelo está asignado a: {', '.join(roles)}. Elige otro antes de quitarlo.")
    if delete_files:
        if ModelRoleAssignment.objects.filter(
                model=model.file_path, provider__kind__in=ProviderConfig.IN_PROCESS).exists():
            raise ModelManagerError("Otra cuenta de este equipo usa el modelo. No se borraron sus archivos.")
        files = _deletable_files(model, path)
        if gateway.engine.loaded_path == model.file_path:
            release()
        try:
            for file in files:
                file.unlink(missing_ok=True)
        except OSError:
            raise ModelManagerError("No se pudieron borrar todos los archivos. Puede que otro programa los use.") from None
        AuditEvent.objects.create(
            user=user, action="system", description=f"Archivos de modelo borrados: {path.name} ({len(files)})")
    model.delete()


def _deletable_files(model, path):
    if not path.exists():
        return ()
    try:
        root = CanonicalPathGuard.resolve_root(path.parent)
        if not model.is_external and not root.is_relative_to(settings.LOCAL_PATHS.models.resolve()):
            raise FileSystemException
        files = inspect_model(path).files
    except GGUFError:
        files = (path,)  # Un archivo dañado también se puede borrar.
    except (FileSystemException, OSError):
        raise ModelManagerError("No se pueden borrar los archivos de esa ruta.") from None
    if any(file.suffix.lower() != ".gguf" or file.is_symlink() for file in files):
        raise ModelManagerError("KronCode sólo borra archivos GGUF directos, no enlaces.")
    return files


# ----------------------------------------------------------------- Memoria

def local_kind():
    """Motor que carga los modelos del catálogo."""
    kind = settings.INFERENCE_BACKEND
    return kind if kind in ProviderConfig.IN_PROCESS else ProviderConfig.Kind.LLAMA_SERVER.value


def _backends():
    """Aceleradores que admite el motor instalado."""
    if local_kind() == ProviderConfig.Kind.LLAMACPP:
        return LlamaCppBackend.engine_backends()
    executable = find_llama_server()
    return _devices(str(executable), int(time.monotonic() // DEVICES_TTL)) if executable else frozenset()


@lru_cache(maxsize=1)
def _devices(executable, _period):
    return engine_backends([executable])


def _require_ready(model):
    if model.status != LocalModel.Status.OK:
        raise ModelManagerError(f"El modelo no se puede usar: {model.get_status_display().lower()}.")
    if not Path(model.file_path).is_file():
        raise ModelManagerError("El archivo del modelo ya no está en su carpeta.")


def load(user, model, token=None):
    """Cargar un modelo en memoria y devolver el aviso de carga, si lo hay.

    Sustituye al que hubiera, sin reiniciar KronCode.
    """
    _check_visible(user, model)
    _require_ready(model)
    try:
        with gateway.engine.lease(local_kind(), model.file_path, token, model.load_options) as backend:
            return backend.take_notice()
    except InferenceError as error:
        raise ModelManagerError(error.message) from None


def release():
    """Liberar la memoria del modelo cargado."""
    if not gateway.engine.unload(timeout=BUSY_TIMEOUT):
        raise ModelManagerError("El modelo está respondiendo. Espera a que termine o detén la respuesta.")


def set_load_options(user, model, *, n_ctx=None, n_gpu_layers=None):
    """Guardar ajustes manuales. None deja que KronCode los elija. Se aplican en la próxima petición."""
    _check_visible(user, model)
    for value, low, high, name in (
        (n_ctx, MIN_CONTEXT, MAX_CONTEXT, "El contexto"), (n_gpu_layers, 0, 10_000, "El número de capas"),
    ):
        if value is not None and (type(value) is not int or not low <= value <= high):
            raise ModelManagerError(f"{name} debe estar entre {low} y {high}.")
    values = {"n_ctx": n_ctx, "n_gpu_layers": n_gpu_layers}
    model.load_options = {name: value for name, value in values.items() if value is not None}
    model.save(update_fields=["load_options"])


def _plan(plan):
    return {
        "rating": plan.rating, "blocked": plan.blocked, "n_ctx": plan.n_ctx, "n_gpu_layers": plan.n_gpu_layers,
        "memory_required": plan.memory_required, "memory_available": plan.memory_available,
    }


def catalog(user, pk=None):
    """Modelos visibles, o sólo el indicado, con su estado y cómo funcionarían ahora en este equipo."""
    models = visible_models(user)
    models = list(models if pk is None else models.filter(pk=pk))
    if not models:
        return []
    profile, backends, loaded = hardware.profile(), _backends(), gateway.engine.loaded_path
    roles = {}
    for role in ModelRoleAssignment.objects.filter(user=user, provider__kind__in=ProviderConfig.IN_PROCESS):
        roles.setdefault(role.model, []).append(role.role)
    entries = []
    for model in models:
        shape = ModelShape(model.name, model.file_size, context_length=model.context_length, **model.shape)
        entries.append({
            "id": model.pk, "name": model.name, "file_name": Path(model.file_path).name, "file_size": model.file_size,
            "file_count": model.file_count, "architecture": model.architecture, "parameters": model.parameters,
            "quantization": model.quantization, "license": model.license, "context_length": model.context_length,
            "capabilities": model.capabilities, "source": model.source, "is_external": model.is_external,
            "status": model.status, "is_available": Path(model.file_path).is_file(),
            "is_loaded": model.file_path == loaded, "roles": sorted(roles.get(model.file_path, [])),
            "load_options": model.load_options, "benchmark": model.last_benchmark,
            "plan": _plan(plan_load(shape, profile, backends, **model.load_options)),
        })
    return entries


def assign(user, role, model):
    """Usar un modelo del catálogo para una tarea."""
    _check_visible(user, model)
    _require_ready(model)
    role = ModelRoleAssignment.Role(role).value
    kind = local_kind()
    provider = ProviderConfig.objects.filter(user=user, kind=kind, is_enabled=True).first()
    if provider is None:
        label = name = ProviderConfig.Kind(kind).label
        number = 2
        while ProviderConfig.objects.filter(user=user, name=name).exists():
            name, number = f"{label} {number}", number + 1
        provider = ProviderConfig.objects.create(user=user, kind=kind, name=name)
    return ModelRoleAssignment.objects.update_or_create(user=user, role=role, defaults={
        "provider": provider, "model": model.file_path, "input_price": None, "output_price": None})[0]


def unassign(user, role):
    """Volver al modelo predeterminado en una tarea."""
    ModelRoleAssignment.objects.filter(user=user, role=role).delete()


def assign_served(user, role, provider, model, *, input_price=None, output_price=None):
    """Usar para una tarea un modelo que ofrece un proveedor."""
    if provider.user_id != user.pk or provider.kind in ProviderConfig.IN_PROCESS:
        raise ModelManagerError("El proveedor no existe.")
    if not provider.is_enabled:
        raise ModelManagerError("El proveedor está desactivado.")
    model = model.strip()
    if not model or len(model) > 500 or not model.isprintable():
        raise ModelManagerError("Escribe el identificador del modelo.")
    if role == ModelRoleAssignment.Role.EMBEDDINGS and provider.kind == ProviderConfig.Kind.ANTHROPIC:
        raise ModelManagerError("Anthropic no ofrece modelos de embeddings.")
    return ModelRoleAssignment.objects.update_or_create(user=user, role=ModelRoleAssignment.Role(role).value, defaults={
        "provider": provider, "model": model, "input_price": input_price, "output_price": output_price})[0]


def measure(user, model, token=None):
    """Cargar el modelo, medir su velocidad y guardar el resultado en su ficha."""
    _check_visible(user, model)
    _require_ready(model)
    try:
        with gateway.engine.lease(local_kind(), model.file_path, token, model.load_options) as backend:
            result = {**benchmark.run(backend, token), "engine": local_kind()}
    except InferenceError as error:
        raise ModelManagerError(error.message) from None
    except benchmark.BenchmarkError as error:
        raise ModelManagerError(str(error)) from None
    model.last_benchmark = result
    model.save(update_fields=["last_benchmark"])
    return result


# ------------------------------------------------------------- Hugging Face

def _hub_ref(user):
    return f"huggingface-{user.pk}"


def set_hub_token(user, token):
    """Guardar en el llavero la clave de Hugging Face, o borrarla si está vacía."""
    try:
        if token.strip():
            vault.store(token, _hub_ref(user))
        else:
            vault.delete(_hub_ref(user))
    except (VaultError, ValueError) as error:
        raise ModelManagerError(str(error)) from None


def hub_key_hint(user):
    """Versión enmascarada de la clave guardada, o vacío."""
    token = _hub_token(user)
    return mask(token) if token else ""


def _hub_token(user):
    try:
        return vault.get(_hub_ref(user)) or ""
    except VaultError:
        return ""  # Los repositorios públicos no la necesitan.


def _ask_hub(operation, *arguments):
    try:
        return operation(*arguments)
    except HubError as error:
        raise (HubUnavailable if error.offline else ModelManagerError)(str(error)) from None


def search_hub(user, text, *, transport=None):
    return _ask_hub(HubClient(_hub_token(user), transport).search, text)


def hub_model(user, repository, *, transport=None):
    """Cuantizaciones de un repositorio y su compatibilidad, aproximada porque falta la cabecera."""
    model = _ask_hub(HubClient(_hub_token(user), transport).model, repository)
    profile, backends = hardware.profile(), _backends()
    plans = {
        variant.name: _plan(plan_load(
            ModelShape(variant.name, variant.size, context_length=model.context_length), profile, backends))
        for variant in model.variants}
    return model, plans


def _is_downloaded(path, file):
    """Si una descarga anterior ya verificó este archivo. Permite completar un modelo al que le faltan partes."""
    if not path.is_file() or path.stat().st_size != file.size:
        return False
    models = LocalModel.objects.filter(user=None, file_path__startswith=str(path.parent))
    return any(model.file_hashes.get(path.name) == file.sha256 for model in models)


def download(user, repository, variant_name, *, transport=None):
    """Iniciar la descarga de una cuantización, con todas sus partes."""
    token = _hub_token(user)
    model = _ask_hub(HubClient(token, transport).model, repository)
    variant = next((item for item in model.variants if item.name == variant_name), None)
    if variant is None:
        raise ModelManagerError("El repositorio no tiene esa versión del modelo.")
    if not variant.complete:
        raise ModelManagerError("Al modelo le faltan partes en el repositorio.")
    if model.repository.gated and not token:
        raise ModelManagerError(
            "El autor pide aceptar su licencia en Hugging Face y usar una clave. Añádela antes de descargar.")
    folder = settings.LOCAL_PATHS.models
    folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    files = [file for file in variant.files if not _is_downloaded(folder.resolve() / model.repository.id / file.path, file)]
    if not files:
        raise ModelManagerError("Ese modelo ya está descargado.")
    # Cada descarga comprueba su archivo; aquí se comprueba el modelo entero.
    if shutil.disk_usage(folder).free < sum(file.size for file in files) + DISK_MARGIN:
        raise ModelManagerError("No hay espacio suficiente en el disco para ese modelo.")
    tasks = []
    try:
        for file in files:
            tasks.append(downloads.create(
                user, url=file.url, file_name=f"{model.repository.id}/{file.path}", sha256=file.sha256,
                total_bytes=file.size, credential_ref=_hub_ref(user) if token else ""))
    except DownloadError as error:
        for task in tasks:
            try:
                downloads.cancel(task)
            except DownloadError:
                pass  # Ya había terminado: queda en el catálogo como modelo incompleto.
        raise ModelManagerError(str(error)) from None
    AuditEvent.objects.create(
        user=user, action="system", description=f"Descarga de modelo: {model.repository.id}, {variant.name}"[:500])
    return tasks


# -------------------------------------------------------------- Proveedores

def served_providers(user):
    """Proveedores configurados por la persona, sin los motores que carga el propio KronCode."""
    return ProviderConfig.objects.filter(user=user).exclude(kind__in=ProviderConfig.IN_PROCESS)


def is_local_provider(provider):
    """Si responde en este equipo. Ante la duda, se trata como remoto."""
    try:
        return gateway.build_client(provider, "").is_local
    except InferenceError:
        return False


def _discard_key(ref):
    try:
        vault.delete(ref)
    except VaultError:
        pass  # Sin referencia en la base, KronCode ya no puede usarla.


def save_provider(provider, key=""):
    """Guardar un proveedor. Una clave nueva sustituye a la anterior en el llavero."""
    key, old_ref = key.strip(), provider.keyring_ref
    if key:
        try:
            # Con otra referencia, un fallo al guardar conserva la clave anterior.
            provider.keyring_ref = vault.store(key)
        except (VaultError, ValueError) as error:
            raise ModelManagerError(str(error)) from None
        provider.key_hint = mask(key)
    try:
        with transaction.atomic():
            provider.save()
            AuditEvent.objects.create(
                user=provider.user, action="system",
                description=f"Proveedor guardado: {provider.name} ({provider.get_kind_display()})"
                            f"{', con clave nueva' if key else ''}")
    except DatabaseError:
        if key:
            _discard_key(provider.keyring_ref)
        raise
    if key:
        _discard_key(old_ref)
    return provider


def forget_provider_key(provider):
    """Borrar la clave del llavero."""
    try:
        vault.delete(provider.keyring_ref)
    except VaultError as error:
        raise ModelManagerError(str(error)) from None
    provider.keyring_ref = provider.key_hint = ""
    provider.save(update_fields=["keyring_ref", "key_hint"])
    AuditEvent.objects.create(user=provider.user, action="system", description=f"Clave borrada: {provider.name}")


def remove_provider(provider):
    """Quitar un proveedor y su clave. Las tareas que lo usaban vuelven al modelo predeterminado."""
    if provider.keyring_ref:
        forget_provider_key(provider)
    user, name = provider.user, provider.name
    provider.delete()
    AuditEvent.objects.create(user=user, action="system", description=f"Proveedor quitado: {name}")


def check_provider(provider):
    """Comprobar la conexión y la clave de un proveedor, sin enviarle contenido."""
    started = time.monotonic()

    def result(ok, message, models=()):
        """`ok` es None si no se pudo comprobar."""
        return {"ok": ok, "message": message, "models": list(models),
                "elapsed_ms": round((time.monotonic() - started) * 1000)}

    if provider.kind in ProviderConfig.IN_PROCESS:
        ready = HAS_LLAMA_CPP if provider.kind == ProviderConfig.Kind.LLAMACPP else find_llama_server() is not None
        return result(ready, "Motor disponible." if ready else "El motor no está instalado en este equipo.")
    if provider.kind == ProviderConfig.Kind.AZURE:
        return result(None, "Azure no permite comprobar la clave sin enviar una petición con costo.")
    try:
        client = gateway.build_client(provider, "")
        if provider.kind == ProviderConfig.Kind.OPENROUTER:
            # Su lista de modelos es pública: no demuestra que la clave sirva.
            headers, secrets = client._auth()
            request_json("GET", client.base_url + "/key", headers=headers, secrets=secrets, timeout=10,
                         transport=client.transport)
        models = client.list_models(timeout=10)
    except InferenceError as error:
        return result(False, error.message)
    return result(True, "Conexión correcta.", models)
