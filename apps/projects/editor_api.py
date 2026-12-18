"""API JSON de archivos del IDE, bajo `/api/projects/<id>/fs/`. Las reglas están en `files.py`."""

import json
from functools import wraps
from typing import Literal

from django.http import JsonResponse
from django.views.decorators.cache import never_cache
from pydantic import BaseModel, ConfigDict, Field, StrictBool, StrictStr, ValidationError

from apps.audit.models import AuditEvent
from apps.inference.exceptions import ContextOverflowError

from . import files, search_service
from .context_engine import assemble_context, suggest_mentions
from .context_engine.inputs import ContextInput
from .models import Workspace
from .services import FileSystemException

# JSON duplica cada salto de línea y cada comilla.
_MAX_BODY = 2 * files.MAX_TEXT_BYTES + 64 * 1024


class _Body(BaseModel):
    model_config = ConfigDict(extra="forbid")

    path: StrictStr = Field(min_length=1, max_length=4096)
    # La persona ya vio el aviso de que el archivo puede contener credenciales.
    acknowledge: StrictBool = False


class _Save(_Body):
    content: StrictStr
    etag: StrictStr
    encoding: Literal["utf-8"] | None = None


class _Create(_Body):
    kind: Literal["file", "folder"]


class _Rename(_Body):
    new_path: StrictStr = Field(min_length=1, max_length=4096)
    etag: StrictStr | None = None


class _Delete(_Body):
    recursive: StrictBool = False
    etag: StrictStr | None = None


class _ReplaceTarget(BaseModel):
    model_config = ConfigDict(extra="forbid")

    path: StrictStr = Field(min_length=1, max_length=4096)
    etag: StrictStr = Field(min_length=1, max_length=128)


class _Replace(BaseModel):
    model_config = ConfigDict(extra="forbid")

    query: StrictStr = Field(min_length=1, max_length=1024)
    replacement: StrictStr = Field(default="", max_length=4096)
    regex: StrictBool = False
    case_sensitive: StrictBool = False
    glob: StrictStr = Field(default="", max_length=1024)
    dry_run: StrictBool = True
    detail_path: StrictStr | None = Field(default=None, max_length=4096)
    targets: list[_ReplaceTarget] = Field(default_factory=list, max_length=search_service.MAX_REPLACE_FILES)


def _error(code, message, status, **details):
    return JsonResponse({"code": code, "error": message, **details}, status=status)


def _parse(request, schema):
    if request.content_type != "application/json":
        raise files.FileOperationError("invalid", "Se espera JSON.", 415)
    # `request.body` aplica el límite general de Django, menor que un archivo del editor.
    raw = request.read(_MAX_BODY + 1)
    if len(raw) > _MAX_BODY:
        raise files.FileOperationError("too_large", "El texto supera el límite del editor.", 413, limit=files.MAX_TEXT_BYTES)
    try:
        return schema.model_validate(json.loads(raw))
    except (ValueError, RecursionError, ValidationError):
        raise files.FileOperationError("invalid", "La petición no es válida.", 400) from None


def _endpoint(**schemas):
    """Vista de una operación: sesión, dueño, método, cuerpo y errores en JSON."""
    def decorate(view):
        @never_cache
        @wraps(view)
        def wrapper(request, pk):
            if not request.user.is_authenticated:
                return _error("login", "Se requiere iniciar sesión.", 401)
            if request.method not in schemas:
                response = _error("method", "Método no permitido.", 405)
                response.headers["Allow"] = ", ".join(schemas)
                return response
            workspace = Workspace.objects.filter(pk=pk, user=request.user).first()
            if workspace is None:
                return _error("not_found", "El workspace no existe.", 404)
            schema = schemas[request.method]
            try:
                return JsonResponse(view(request, workspace, _parse(request, schema) if schema else None))
            except ContextOverflowError as error:
                return _error(error.code, str(error), 400)
            except files.FileOperationError as error:
                return _error(error.code, str(error), error.status, **error.details)
            except FileSystemException as error:
                return _error("forbidden", str(error), 403)
            except FileNotFoundError:
                return _error("not_found", "El archivo o la carpeta ya no existe.", 404)
            except PermissionError:
                return _error("denied", "El sistema denegó el acceso. Puede que otro programa esté usando el archivo.", 403)
            except OSError:
                return _error("failed", "El sistema no pudo completar la operación.", 422)
        return wrapper
    return decorate


def _audit(request, workspace, description):
    AuditEvent.objects.create(
        user=request.user, action="system", description=f"{description} (workspace {workspace.pk})",
    )


@_endpoint(GET=None)
def tree(request, workspace, body):
    path = request.GET.get("path", "")
    return {"path": path, "entries": files.list_folder(workspace, path)}


@_endpoint(GET=None)
def paths(request, workspace, body):
    return files.list_paths(workspace)


@_endpoint(GET=None, PUT=_Save)
def file(request, workspace, body):
    if body is None:
        result = files.read(
            workspace, request.GET.get("path", ""), acknowledge=request.GET.get("acknowledge") == "true",
        )
        if result["sensitive"]:
            _audit(request, workspace, f"Archivo con posibles credenciales abierto en el editor: {result['path']}")
        return result
    return files.save(
        workspace, body.path, body.content, body.etag, to_utf8=body.encoding == "utf-8", acknowledge=body.acknowledge,
    )


@_endpoint(POST=_Create)
def create(request, workspace, body):
    return files.create(workspace, body.path, folder=body.kind == "folder", acknowledge=body.acknowledge)


@_endpoint(POST=_Rename)
def rename(request, workspace, body):
    result = files.rename(workspace, body.path, body.new_path, etag=body.etag, acknowledge=body.acknowledge)
    _audit(request, workspace, f"Renombrado desde el editor: {body.path} a {result['path']}")
    return result


@_endpoint(POST=_Delete)
def delete(request, workspace, body):
    result = files.delete(
        workspace, body.path, recursive=body.recursive, etag=body.etag, acknowledge=body.acknowledge,
    )
    _audit(request, workspace, f"{'Carpeta eliminada' if result['is_dir'] else 'Archivo eliminado'} desde el editor: {result['path']}")
    return result


@_endpoint(GET=None)
def search(request, workspace, body):
    return search_service.search(
        workspace,
        request.GET.get("q", ""),
        regex=request.GET.get("regex") in {"true", "1"},
        case_sensitive=request.GET.get("case") in {"true", "1"},
        glob=request.GET.get("glob", ""),
    )


@_endpoint(POST=_Replace)
def replace(request, workspace, body):
    if body.dry_run:
        return search_service.preview_replace(
            workspace,
            body.query,
            body.replacement,
            regex=body.regex,
            case_sensitive=body.case_sensitive,
            glob=body.glob,
            detail_path=body.detail_path,
        )
    result = search_service.apply_replace(
        workspace,
        body.query,
        body.replacement,
        [{"path": target.path, "etag": target.etag} for target in body.targets],
        regex=body.regex,
        case_sensitive=body.case_sensitive,
    )
    if result["replaced_files"]:
        _audit(
            request,
            workspace,
            f"Reemplazo global desde el editor en {result['replaced_files']} archivos ({result['total_replacements']} cambios)",
        )
    return result


@_endpoint(GET=None)
def context_suggest(request, workspace, body):
    kind = (request.GET.get("kind") or "all").strip().lower()
    if kind not in {"all", "file", "folder", "symbol", "selection"}:
        kind = "all"
    try:
        limit = max(1, min(int(request.GET.get("limit", "20")), 50))
    except ValueError:
        limit = 20
    suggestions = suggest_mentions(
        workspace,
        request.GET.get("q", ""),
        kind=kind,
        active_file=(request.GET.get("active_file") or "").strip() or None,
        has_selection=request.GET.get("has_selection") in {"1", "true"},
        limit=limit,
    )
    return {"suggestions": [item.to_dict() for item in suggestions]}


@_endpoint(POST=ContextInput)
def context_preview(request, workspace, body):
    options = {}
    if body.role == "agent":
        from apps.agents.orchestrator import agent_context
        _, _, options = agent_context(body.query)
    options.setdefault("reserved_output_tokens", body.reserved_output_tokens)
    result = assemble_context(
        workspace,
        body.query,
        user=request.user,
        role=body.role,
        effective_n_ctx=body.effective_n_ctx,
        **options,
        **body.assembly_options(),
    )
    payload = result.to_inspector_dict()
    payload["role"] = body.role
    return payload
