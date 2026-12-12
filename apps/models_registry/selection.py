"""Elegir el modelo del chat entre los que ya están disponibles."""

from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from django.conf import settings

from apps.inference.exceptions import InferenceError
from apps.inference.gateway import InferenceGateway, build_client

from . import manager
from .models import LocalModel, ModelRoleAssignment, ProviderConfig


DEFAULT = "default"
CATALOG = "catalog"
LOCAL_SERVERS = (ProviderConfig.Kind.OLLAMA, ProviderConfig.Kind.LMSTUDIO)


def current_model(user):
    """Modelo que responderá en el chat, sin contactar con ningún servidor."""
    try:
        route = InferenceGateway(user).route("chat")
    except InferenceError as error:
        return {"model": "Modelo no disponible", "provider": "", "is_local": True, "error": error.message}
    return {"model": route.model_name, "provider": route.label, "is_local": route.is_local, "error": ""}


def _entry(provider, model, client):
    source = str(provider.pk) if provider.pk else provider.kind
    return {"source": source, "model": model, "label": model, "provider": provider.name, "is_local": client.is_local}


def _served_models(provider):
    """Modelos de un servidor de este equipo. Un servidor apagado no es un error."""
    try:
        client = build_client(provider, "")
        if not client.is_local:
            return []
        return [_entry(provider, model, build_client(provider, model)) for model in client.list_models(timeout=1)]
    except InferenceError:
        return []


def available_models(user):
    """El modelo local, los del catálogo, los de Ollama y LM Studio y los remotos que ya se usan en alguna tarea.

    No consulta proveedores remotos.
    """
    entries = [{
        "source": DEFAULT, "model": "", "label": Path(settings.LLM_MODEL_PATH).stem, "provider": "Local", "is_local": True,
    }]
    catalog = manager.visible_models(user).filter(status=LocalModel.Status.OK)
    listed = {settings.LLM_MODEL_PATH}
    for model in catalog:
        if model.file_path not in listed and Path(model.file_path).is_file():
            listed.add(model.file_path)
            entries.append({"source": CATALOG, "model": str(model.pk), "label": Path(model.file_path).stem,
                            "provider": "Local", "is_local": True})
    servers = list(ProviderConfig.objects.filter(user=user, kind__in=LOCAL_SERVERS, is_enabled=True))
    configured = set(ProviderConfig.objects.filter(
        user=user, kind__in=LOCAL_SERVERS, base_url="").values_list("kind", flat=True))
    servers += [
        ProviderConfig(user=user, kind=kind, name=kind.label) for kind in LOCAL_SERVERS if kind not in configured
    ]
    if servers:
        with ThreadPoolExecutor(max_workers=min(8, len(servers))) as pool:
            for found in pool.map(_served_models, servers):
                entries += found
    for role in ModelRoleAssignment.objects.filter(user=user, provider__is_enabled=True).select_related("provider"):
        if role.role == ModelRoleAssignment.Role.EMBEDDINGS:
            continue
        if role.provider.kind in ProviderConfig.IN_PROCESS:
            if role.model in listed:
                continue
            entry = {"source": str(role.provider_id), "model": role.model, "label": Path(role.model).stem,
                     "provider": role.provider.name, "is_local": True}
        else:
            try:
                entry = _entry(role.provider, role.model, build_client(role.provider, role.model))
            except InferenceError:
                continue
        if entry not in entries:
            entries.append(entry)
    return entries


def _is_id(value):
    return value.isascii() and value.isdecimal() and len(value) <= 18


def _provider(user, source):
    if _is_id(source):
        return ProviderConfig.objects.filter(user=user, pk=int(source), is_enabled=True).first()
    if source not in LOCAL_SERVERS:
        return None
    existing = ProviderConfig.objects.filter(user=user, kind=source, base_url="").first()
    if existing:
        return existing if existing.is_enabled else None
    label = name = ProviderConfig.Kind(source).label
    number = 2
    while ProviderConfig.objects.filter(user=user, name=name).exists():
        name, number = f"{label} {number}", number + 1
    return ProviderConfig.objects.create(user=user, kind=source, name=name)


def select_model(user, source, model):
    """Asignar el modelo del chat. Lanza ValueError si la elección no es válida."""
    if not isinstance(source, str) or not isinstance(model, str):
        raise ValueError("Elección no válida.")
    if source == DEFAULT:
        ModelRoleAssignment.objects.filter(user=user, role="chat").delete()
        return
    model = model.strip()
    if not model or len(model) > 500 or not model.isprintable():
        raise ValueError("El nombre del modelo no es válido.")
    if source == CATALOG:
        local = manager.visible_models(user).filter(pk=int(model)).first() if _is_id(model) else None
        if local is None:
            raise ValueError("Ese modelo no está en el catálogo.")
        try:
            manager.assign(user, "chat", local)
        except manager.ModelManagerError as error:
            raise ValueError(str(error)) from None
        return
    provider = _provider(user, source)
    if provider is None:
        raise ValueError("Ese proveedor no está disponible.")
    # Los precios son de un modelo concreto: se heredan sólo si otra tarea ya los definió para él.
    known = ModelRoleAssignment.objects.filter(user=user, provider=provider, model=model).first()
    ModelRoleAssignment.objects.update_or_create(user=user, role="chat", defaults={
        "provider": provider, "model": model,
        "input_price": known.input_price if known else None, "output_price": known.output_price if known else None,
    })
