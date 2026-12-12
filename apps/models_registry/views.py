"""Pantallas del gestor de modelos. Cada acción es un formulario que funciona sin JavaScript."""

from pathlib import Path
from urllib.parse import urlencode

from django.conf import settings
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.http import JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils.dateparse import parse_datetime
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_GET, require_http_methods, require_POST

from apps.core.hardware import hardware
from apps.inference import gateway
from apps.runtime.downloader import DownloadError, downloads
from apps.runtime.models import DownloadTask

from . import manager
from .forms import HubKeyForm, LinkForm, LoadOptionsForm, ProviderForm, RoleForm
from .manager import HubUnavailable, ModelManagerError
from .models import LocalModel, ModelRoleAssignment, ProviderConfig


ROLE_LABELS = dict(ModelRoleAssignment.Role.choices)
ROLE_HELP = {
    "chat": "Responde en tus conversaciones.",
    "agent": "Planifica y propone cambios en tus workspaces.",
    "fast": "Reservado para resúmenes y ediciones cortas. Ninguna función lo usa todavía.",
    "embeddings": "Reservado para la búsqueda semántica. Ninguna función lo usa todavía.",
}
RATINGS = {
    "optimal": ("success", "Cabe en la gráfica"),
    "hybrid": ("info", "Gráfica y procesador"),
    "cpu": ("info", "Sólo procesador"),
    "risk": ("warning", "Memoria justa"),
}
BLOCKED = ("danger", "Supera la memoria libre")


def _with_rating(plan):
    tone, label = BLOCKED if plan["blocked"] else RATINGS[plan["rating"]]
    return {**plan, "tone": tone, "label": label}


def _present(entry):
    """Ficha del catálogo con los textos que muestra la pantalla."""
    ready = entry["status"] == LocalModel.Status.OK and entry["is_available"]
    return {
        **entry, "plan": _with_rating(entry["plan"]), "is_ready": ready,
        "status_label": LocalModel.Status(entry["status"]).label if entry["is_available"] else "Archivo no encontrado",
        "role_labels": [ROLE_LABELS[role] for role in entry["roles"]],
        "measured_at": parse_datetime((entry["benchmark"] or {}).get("measured_at", "")),
    }


def _memory(profile):
    """Memoria del equipo y de cada gráfica que informa de la suya."""
    rows = [{"key": "ram", "label": "Memoria", "free": profile.ram_available, "total": profile.ram_total}]
    rows += [{"key": f"gpu-{index}", "label": gpu.name, "shared": gpu.shared_memory, "free": gpu.memory_free,
              "total": gpu.memory_total} for index, gpu in enumerate(profile.gpus) if gpu.memory_total]
    for row in rows:
        row["percent"] = 0 if row["free"] is None else round(100 * (row["total"] - row["free"]) / row["total"])
    return rows


def _loaded_name(models):
    """Modelo en memoria. El motor es común: no se nombra el que enlazó otra cuenta."""
    path = gateway.engine.loaded_path
    if not path:
        return ""
    if name := next((model["name"] for model in models if model["is_loaded"]), ""):
        return name
    return Path(path).stem if path == settings.LLM_MODEL_PATH else "De otra cuenta"


def _engine():
    """Motor local de esta instalación y si está listo."""
    kind = manager.local_kind()
    return {"engine": manager.check_provider(ProviderConfig(kind=kind)), "engine_name": ProviderConfig.Kind(kind).label}


def _pending_downloads(user):
    items = []
    for item in downloads.snapshot(user):
        if item["status"] not in DownloadTask.FINISHED:
            items.append({**item, "can_pause": item["status"] in DownloadTask.ACTIVE,
                          "can_resume": item["status"] in (DownloadTask.Status.PAUSED, DownloadTask.Status.FAILED)})
    return items


def _attempt(request, operation, success=""):
    """Ejecutar una operación y avisar del resultado. Devuelve si terminó bien."""
    try:
        result = operation()
    except (ModelManagerError, DownloadError) as error:
        messages.error(request, str(error))
        return False
    if isinstance(result, str) and result:
        messages.warning(request, result)
    if success:
        messages.success(request, success)
    return True


def _model(request, pk):
    return get_object_or_404(manager.visible_models(request.user), pk=pk)


# ------------------------------------------------------------- Mis modelos

def _render_list(request, link_form=None):
    if not LocalModel.objects.filter(user=None).exists():
        # La primera visita encuentra los modelos que ya estaban en la carpeta.
        _attempt(request, lambda: manager.scan() and None)
    models = [_present(entry) for entry in manager.catalog(request.user)]
    profile = hardware.profile()
    return render(request, "models_registry/list.html", {
        "models": models, "hardware": profile, "memory": _memory(profile),
        "downloads": _pending_downloads(request.user), "loaded_name": _loaded_name(models),
        "loaded_is_listed": any(model["is_loaded"] for model in models),
        "link_form": link_form or LinkForm(), **_engine(),
    })


@login_required
@never_cache
@require_GET
def model_list(request):
    return _render_list(request)


@login_required
@require_POST
def scan(request):
    def run():
        errors = manager.scan()
        if errors:
            return "No se pudieron leer: " + ", ".join(error["file"] for error in errors[:5]) + "."

    _attempt(request, run, "Lista actualizada.")
    return redirect("model_list")


@login_required
@require_POST
def link(request):
    form = LinkForm(request.POST)
    if form.is_valid():
        try:
            models, errors = manager.link(request.user, form.cleaned_data["path"])
        except ModelManagerError as error:
            form.add_error("path", str(error))
        else:
            if models:
                messages.success(request, "Modelos enlazados: " + str(len(models)) + ".")
            if errors:
                messages.warning(
                    request, "No se pudieron leer: " + ", ".join(error["file"] for error in errors[:5]) + ".")
            return redirect("model_list")
    return _render_list(request, form)


@login_required
@never_cache
@require_http_methods(["GET", "POST"])
def detail(request, pk):
    model = _model(request, pk)
    form = LoadOptionsForm(request.POST if request.method == "POST" else None, initial=model.load_options)
    if form.is_bound and form.is_valid():
        if _attempt(request, lambda: manager.set_load_options(request.user, model, **form.cleaned_data),
                    "Ajustes guardados. Se aplican en la próxima carga."):
            return redirect("model_detail", pk)
    (entry,) = manager.catalog(request.user, pk)
    return render(request, "models_registry/detail.html", {
        "model": _present(entry), "form": form, "total_layers": model.shape.get("layers"), **_engine()})


@login_required
@require_POST
def load(request, pk):
    model = _model(request, pk)
    _attempt(request, lambda: manager.load(request.user, model), f"«{model.name}» está en memoria.")
    return redirect("model_list")


@login_required
@require_POST
def release(request):
    _attempt(request, manager.release, "Memoria liberada.")
    return redirect("model_list")


@login_required
@require_POST
def measure(request, pk):
    model = _model(request, pk)
    _attempt(request, lambda: manager.measure(request.user, model), "Medición terminada.")
    return redirect("model_detail", pk)


@login_required
@require_POST
def remove(request, pk):
    model = _model(request, pk)
    delete_files = request.POST.get("delete_files") == "true"
    if _attempt(request, lambda: manager.remove(
            request.user, model, delete_files=delete_files, confirmation=request.POST.get("confirmation", "").strip()),
            f"Se borraron los archivos de «{model.name}»." if delete_files else f"«{model.name}» ya no está en la lista."):
        return redirect("model_list")
    return redirect("model_detail", pk)


# ---------------------------------------------------------------- Explorar

def _explore_url(query="", repository=""):
    values = {name: value for name, value in (("q", query), ("repo", repository)) if value}
    return reverse("model_explore") + (f"?{urlencode(values)}" if values else "")


@login_required
@never_cache
@require_GET
def explore(request):
    """Sin búsqueda no se conecta a Hugging Face."""
    query, repository = request.GET.get("q", "").strip()[:200], request.GET.get("repo", "").strip()[:200]
    context = {"query": query, "repository": repository, "downloads": _pending_downloads(request.user),
               "back": _explore_url(query), "link_form": LinkForm()}
    try:
        if repository:
            found, plans = manager.hub_model(request.user, repository)
            context["found"] = found
            context["variants"] = [(variant, _with_rating(plans[variant.name])) for variant in found.variants]
            context["needs_key"] = found.repository.gated and not manager.hub_key_hint(request.user)
        elif query:
            context["results"] = manager.search_hub(request.user, query)
    except HubUnavailable as error:
        context["offline"] = str(error)
    except ModelManagerError as error:
        context["error"] = str(error)
    return render(request, "models_registry/explore.html", context)


@login_required
@require_POST
def download(request):
    repository, variant = request.POST.get("repo", ""), request.POST.get("variant", "")
    if _attempt(request, lambda: manager.download(request.user, repository, variant) and None,
                "Descarga iniciada. Puedes seguir usando KronCode."):
        return redirect("model_explore")
    return redirect(_explore_url(repository=repository))


@login_required
@require_POST
def download_action(request, task_id, action):
    task = get_object_or_404(DownloadTask, pk=task_id, user=request.user)
    _attempt(request, lambda: getattr(downloads, action)(task))
    return redirect("model_explore")


# ------------------------------------------------------------------ Tareas

@login_required
@never_cache
@require_http_methods(["GET", "POST"])
def roles(request):
    models = [model for model in manager.visible_models(request.user).filter(status=LocalModel.Status.OK)
              if Path(model.file_path).is_file()]
    providers = [(item, manager.is_local_provider(item))
                 for item in manager.served_providers(request.user).filter(is_enabled=True)]
    assigned = {item.role: item for item in
                ModelRoleAssignment.objects.filter(user=request.user).select_related("provider")}
    changed = request.POST.get("role") if request.method == "POST" else None
    tasks = []
    for role, label in ModelRoleAssignment.Role.choices:
        form = RoleForm(role, models, providers, assigned.get(role), request.POST if role == changed else None)
        if form.is_bound and form.is_valid():
            if _attempt(request, lambda: form.apply(request.user), f"Modelo de «{label}» guardado."):
                return redirect("model_roles")
        tasks.append({"role": role, "label": label, "help": ROLE_HELP[role], "form": form})
    return render(request, "models_registry/roles.html", {
        "tasks": tasks, "default_model": Path(settings.LLM_MODEL_PATH).stem, "has_providers": bool(providers)})


# ------------------------------------------------------------- Proveedores

def _provider(request, pk):
    return get_object_or_404(manager.served_providers(request.user), pk=pk)


def _render_providers(request, hub_form=None):
    providers = [{"item": item, "is_local": manager.is_local_provider(item)}
                 for item in manager.served_providers(request.user)]
    return render(request, "models_registry/providers.html", {
        "providers": providers, "hub_hint": manager.hub_key_hint(request.user), "hub_form": hub_form or HubKeyForm()})


@login_required
@never_cache
@require_GET
def provider_list(request):
    return _render_providers(request)


@login_required
@require_POST
def hub_key(request):
    if request.POST.get("action") == "forget":
        _attempt(request, lambda: manager.set_hub_token(request.user, ""), "Clave de Hugging Face borrada.")
        return redirect("model_providers")
    form = HubKeyForm(request.POST)
    if form.is_valid():
        try:
            manager.set_hub_token(request.user, form.cleaned_data["token"])
        except ModelManagerError as error:
            form.add_error("token", str(error))
        else:
            messages.success(request, "Clave de Hugging Face guardada en el llavero.")
            return redirect("model_providers")
    return _render_providers(request, form)


@login_required
@never_cache
@require_http_methods(["GET", "POST"])
def provider_edit(request, pk=None):
    provider = _provider(request, pk) if pk else ProviderConfig(user=request.user)
    # El formulario modifica la instancia aunque no sea válido.
    saved = {"name": provider.name, "key_hint": provider.key_hint}
    form = ProviderForm(request.POST if request.method == "POST" else None, instance=provider)
    if form.is_bound and form.is_valid():
        try:
            manager.save_provider(form.save(commit=False), form.cleaned_data["api_key"])
        except ModelManagerError as error:
            form.add_error("api_key", str(error))
        else:
            messages.success(request, f"«{provider.name}» guardado.")
            return redirect("model_providers")
    return render(request, "models_registry/provider_form.html", {
        "form": form, "provider": provider, "saved": saved,
        "roles": [ROLE_LABELS[role] for role in provider.roles.values_list("role", flat=True)] if pk else []})


@login_required
@require_POST
def provider_check(request, pk):
    """Comprobar la conexión. Responde JSON a la página y con un aviso si no hay JavaScript."""
    provider = _provider(request, pk)
    result = manager.check_provider(provider)
    if request.accepts("text/html"):
        level = {True: messages.success, False: messages.error, None: messages.warning}[result["ok"]]
        level(request, f"{provider.name}: {result['message']}")
        return redirect("model_providers")
    return JsonResponse(result)


@login_required
@require_POST
def provider_forget_key(request, pk):
    provider = _provider(request, pk)
    _attempt(request, lambda: manager.forget_provider_key(provider), "Clave borrada del llavero.")
    return redirect("model_provider", pk)


@login_required
@require_POST
def provider_remove(request, pk):
    provider = _provider(request, pk)
    _attempt(request, lambda: manager.remove_provider(provider), f"«{provider.name}» ya no está configurado.")
    return redirect("model_providers")
