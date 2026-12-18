"""Consultas acotadas sobre el inventario del IDE y los símbolos del Context Engine."""

import ast
import json

import pathspec
from pydantic import Field

from apps.projects import context_engine, files
from apps.projects.services import FileSystemException
from ..permissions import PermissionEngine
from .common import ToolArgs


class GlobArgs(ToolArgs):
    pattern: str = Field(min_length=1, max_length=256)
    limit: int = Field(default=50, ge=1, le=200)


class SymbolArgs(ToolArgs):
    query: str = Field(min_length=1, max_length=200)
    limit: int = Field(default=30, ge=1, le=100)


class SourceArgs(ToolArgs):
    filepath: str = Field(min_length=1, max_length=512)


def glob_files(args, workspace):
    pattern = args["pattern"]
    if pattern.startswith(("!", "#", "/")) or ".." in pattern.split("/") or "\n" in pattern:
        raise FileSystemException("Usa un patrón relativo al proyecto.")
    spec = pathspec.GitIgnoreSpec.from_lines([pattern])
    inventory = files.list_paths(workspace)
    found = []
    for path in inventory["paths"]:
        if spec.match_file(path) and PermissionEngine.safe_paths(workspace, [path]):
            found.append(path)
            if len(found) == args["limit"]:
                break
    if inventory["truncated"]:
        found.append("Inventario parcial.")
    return "\n".join(found) or "Sin coincidencias."


def _symbols(workspace, rows):
    return "\n".join(
        f"{row.rel_path}:{row.start_line}-{row.end_line} {row.kind} {row.qualified_name}"
        for row in rows if PermissionEngine.safe_paths(workspace, [row.rel_path])
    ) or "Sin símbolos indexados."


def search_symbols(args, workspace):
    rows = context_engine.search_symbols(workspace, args["query"], limit=args["limit"])
    return _symbols(workspace, rows)


def get_file_outline(args, workspace):
    return _symbols(workspace, context_engine.get_file_outline(workspace, args["filepath"]))


def get_diagnostics(args, workspace):
    relative = args["filepath"]
    text = files.read(workspace, relative)["content"]
    if len(text) > 250000:
        raise FileSystemException("El archivo supera el límite del análisis sintáctico.")
    try:
        if relative.lower().endswith((".py", ".pyi")):
            ast.parse(text)
        elif relative.lower().endswith(".json"):
            json.loads(text)
        else:
            raise FileSystemException("Elige un archivo Python o JSON.")
    except (SyntaxError, json.JSONDecodeError) as error:
        column = error.offset if isinstance(error, SyntaxError) else error.colno
        return f"{relative}:{error.lineno}:{column} {error.msg}"
    except (ValueError, RecursionError):
        raise FileSystemException("El archivo no se pudo analizar.") from None
    return "Sin errores de sintaxis."
