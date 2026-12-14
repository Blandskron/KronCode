"""Búsqueda global rápida, reemplazo multi-archivo atómico y parser de diagnósticos del IDE.

Respeta `.gitignore` jerárquico (`pathspec`), filtros `glob` y `CanonicalPathGuard`.
Excluye siempre `.git` y archivos sensibles (credenciales y llaves) tanto de la búsqueda
como del reemplazo masivo. Usa `ripgrep` (`rg --json`, `shell=False`, `--no-follow`)
cuando está disponible para consultas compatibles, o un motor Python multihilo con
límite de tiempo frente a expresiones regulares patológicas.
"""

from __future__ import annotations

from collections import deque
from concurrent.futures import ThreadPoolExecutor, TimeoutError as FuturesTimeoutError
import json
import os
from pathlib import Path
import re
import stat
import subprocess
from tempfile import NamedTemporaryFile
from threading import Event
import time
from typing import TYPE_CHECKING

import pathspec

from apps.core.process_env import clean_subprocess_env

from . import files
from .services import WRITE_LOCK, CanonicalPathGuard, FileSystemException, WorkspaceService

if TYPE_CHECKING:
    from .models import Workspace

MAX_MATCHES = 200
MAX_REPLACE_FILES = 200
MAX_SAMPLES_PER_FILE = 5
SEARCH_TIMEOUT_SECONDS = 5.0
_SNIPPET_LIMIT = 240
_DOLLAR_GROUP_RE = re.compile(r"\$(\$|\d{1,2})")
_ANSI_RE = re.compile(r"\x1b(?:\[[0-9;?]*[A-Za-z]|\][^\x07\x1b]*(?:\x07|\x1b\\))")

# Patrones estrictos para recolectar problemas reales de tests, tracebacks y linters.
_TRACEBACK_FILE_RE = re.compile(r'^\s*File "([^"]+)", line (\d+)(?:, in .+)?$')
_PYTHON_EXC_RE = re.compile(
    r"^\s*(?:E\s+)?([A-Za-z_]\w*(?:Error|Exception|Warning|Failure))(?:\s*:\s*(.*))?$"
)
_CARET_COL_RE = re.compile(r"^(\s*)\^+\s*$")
_LINTER_COLON_RE = re.compile(
    r"^\s*((?:[A-Za-z]:)?[^\s:()]+?\.[A-Za-z0-9_+-]+):(\d+)(?::(\d+))?:\s*"
    r"(?:(error|warning|info|note|fatal)\b(?:\s*\[?[A-Za-z0-9_.-]+\]?)?\s*:?\s*|"
    r"([A-Z]{1,5}\d{2,5})\b\s*:?\s*)(.+)$",
    re.IGNORECASE,
)
_TSC_PAREN_RE = re.compile(
    r"^\s*((?:[A-Za-z]:)?[^\s()]+?\.[A-Za-z0-9_+-]+)\((\d+),(\d+)\):\s*"
    r"(error|warning|info)\s+([A-Z]{1,5}\d{2,5})?\s*:?\s*(.+)$",
    re.IGNORECASE,
)
_PYTEST_SUMMARY_RE = re.compile(
    r"^\s*((?:[A-Za-z]:)?[^\s:]+?\.py):(\d+):\s*"
    r"([A-Za-z_]\w*(?:Error|Exception|Warning|Failure))(?:\s*:\s*(.*))?$"
)


def _rg_executable() -> str | None:
    """Localiza `rg` en el PATH saneado, excluyendo el directorio actual y wrappers batch."""
    search_path = clean_subprocess_env().get("PATH", "")
    binary = "rg.exe" if os.name == "nt" else "rg"
    for directory in filter(None, search_path.split(os.pathsep)):
        candidate = Path(directory) / binary
        try:
            if candidate.is_file() and os.access(candidate, os.X_OK):
                return str(candidate.resolve())
        except OSError:
            continue
    return None


def _compile_glob_filter(glob_expr: str):
    """Compila patrones separados por coma (`*.py, !tests/**`) con semántica GitWildMatch."""
    tokens = [part.strip() for part in (glob_expr or "").split(",") if part.strip()]
    if not tokens:
        return None, None
    includes: list[str] = []
    excludes: list[str] = []
    for token in tokens:
        if token.startswith("!"):
            pattern = token[1:].strip()
            if pattern:
                excludes.append(pattern)
        else:
            includes.append(token)
    try:
        inc_spec = pathspec.GitIgnoreSpec.from_lines(includes) if includes else None
        exc_spec = pathspec.GitIgnoreSpec.from_lines(excludes) if excludes else None
    except ValueError as exc:
        raise files.FileOperationError("invalid_glob", "El filtro de archivos no es válido.", 422) from exc
    return inc_spec, exc_spec


def _matches_glob(posix_path: str, inc_spec, exc_spec) -> bool:
    if inc_spec is not None and not inc_spec.match_file(posix_path):
        return False
    if exc_spec is not None and exc_spec.match_file(posix_path):
        return False
    return True


def collect_searchable_files(
    workspace: "Workspace", *, glob: str = "", limit: int = files.MAX_PATHS,
) -> tuple[list[tuple[str, Path]], bool]:
    """Enumera archivos buscables respetando `.gitignore`, `CanonicalPathGuard` y privacidad."""
    root = CanonicalPathGuard.workspace_root(workspace)
    inc_spec, exc_spec = _compile_glob_filter(glob)
    found: list[tuple[str, Path]] = []
    pending = deque([(Path(), [])])
    truncated = False

    while pending and not truncated:
        folder, rules = pending.popleft()
        spec = files._ignore_rules(root / folder)
        if spec:
            rules = [*rules, (folder, spec)]
        try:
            with os.scandir(root / folder) as scan:
                entries = sorted(scan, key=lambda entry: entry.name.casefold())
        except OSError:
            continue
        for entry in entries:
            relative = folder / entry.name
            try:
                if entry.is_junction() or (entry.is_dir(follow_symlinks=False) and not entry.is_symlink()):
                    if (
                        entry.is_junction()
                        or entry.name in WorkspaceService._IGNORED_DIRS
                        or files._is_git(Path(entry.name))
                        or files._ignored(rules, relative, True)
                    ):
                        continue
                    CanonicalPathGuard._resolve_within(root, relative, allow_secrets=False)
                    pending.append((relative, rules))
                    continue
                if CanonicalPathGuard.is_sensitive_path(relative):
                    continue
                if entry.is_symlink():
                    target = CanonicalPathGuard._resolve_within(root, relative, allow_secrets=False)
                    inside = target.relative_to(root)
                    if not target.is_file() or files._is_git(inside) or CanonicalPathGuard.is_sensitive_path(inside):
                        continue
                elif entry.is_file(follow_symlinks=False):
                    target = CanonicalPathGuard._resolve_within(root, relative, allow_secrets=False)
                else:
                    continue
            except (OSError, FileSystemException):
                continue

            if files._ignored(rules, relative, False):
                continue
            posix_path = relative.as_posix()
            if not _matches_glob(posix_path, inc_spec, exc_spec):
                continue
            if len(found) == limit:
                truncated = True
                break
            found.append((posix_path, target))

    found.sort(key=lambda pair: pair[0].casefold())
    return found, truncated


def _compile_query(query: str, *, regex: bool, case_sensitive: bool) -> re.Pattern[str]:
    if not query:
        raise files.FileOperationError("invalid", "Escribe el texto que quieres buscar.", 400)
    flags = 0 if case_sensitive else re.IGNORECASE
    if not regex:
        return re.compile(re.escape(query), flags)
    try:
        return re.compile(query, flags)
    except re.error as exc:
        raise files.FileOperationError(
            "invalid_regex", f"La expresión regular no es válida: {exc.msg}.", 422,
        ) from None


def _normalize_replacement(replacement: str, *, regex: bool) -> str:
    """Convierte `$1`..`$99` y `$$` al formato de `re.sub` cuando `regex=True`."""
    if not regex:
        return replacement

    def _convert(match: re.Match[str]) -> str:
        token = match.group(1)
        return "$" if token == "$" else rf"\g<{int(token)}>"

    return _DOLLAR_GROUP_RE.sub(_convert, replacement)


def _snippet(line: str, match_start: int) -> str:
    stripped = line.strip()
    if len(stripped) <= _SNIPPET_LIMIT:
        return stripped
    leading = len(line) - len(line.lstrip())
    focus = max(0, match_start - leading - 40)
    window = stripped[focus:focus + _SNIPPET_LIMIT]
    return ("…" if focus > 0 else "") + window + ("…" if focus + _SNIPPET_LIMIT < len(stripped) else "")


def _read_decoded_text(path: Path) -> str | None:
    try:
        stat_result = path.stat()
        if stat_result.st_size > files.MAX_TEXT_BYTES:
            return None
        raw = path.read_bytes()
    except OSError:
        return None
    if len(raw) > files.MAX_TEXT_BYTES:
        return None
    try:
        text, _, _, _ = files._decode(raw)
        return text
    except files.FileOperationError:
        return None


def _scan_single_file(
    posix_path: str,
    path: Path,
    pattern: re.Pattern[str],
    cancel: Event,
    deadline: float,
) -> tuple[str, list[dict], int, bool]:
    """Busca coincidencias línea por línea en un archivo. Devuelve `(path, matches, count, inspected)`."""
    if cancel.is_set() or time.monotonic() > deadline:
        return posix_path, [], 0, False
    text = _read_decoded_text(path)
    if text is None:
        return posix_path, [], 0, False
    matches: list[dict] = []
    count = 0
    for line_number, raw_line in enumerate(text.splitlines(), 1):
        if cancel.is_set() or (line_number % 64 == 0 and time.monotonic() > deadline):
            raise TimeoutError
        for hit in pattern.finditer(raw_line):
            count += 1
            matches.append({
                "file": posix_path,
                "line_number": line_number,
                "column": hit.start() + 1,
                "match_length": hit.end() - hit.start(),
                "content": _snippet(raw_line, hit.start()),
            })
            # Un patrón que coincide con cadena vacía al inicio/final de línea se registra una vez por línea.
            if hit.start() == hit.end():
                break
    return posix_path, matches, count, True


def _search_python(
    candidates: list[tuple[str, Path]],
    pattern: re.Pattern[str],
    *,
    limit: int,
    paths_truncated: bool,
    timeout: float,
) -> dict:
    if not candidates:
        return {
            "matches": [], "total": 0, "file_count": 0, "scanned_files": 0,
            "truncated": paths_truncated, "limit": limit, "engine": "python",
        }

    deadline = time.monotonic() + timeout
    cancel = Event()
    workers = min(8, (os.cpu_count() or 2) + 2, len(candidates))
    executor = ThreadPoolExecutor(max_workers=workers, thread_name_prefix="kroncode-search")
    try:
        futures = [
            executor.submit(_scan_single_file, posix_path, path, pattern, cancel, deadline)
            for posix_path, path in candidates
        ]
        matches: list[dict] = []
        total = 0
        file_count = 0
        scanned_files = 0
        for future in futures:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                cancel.set()
                raise files.FileOperationError(
                    "timeout",
                    "La búsqueda tardó demasiado. Simplifica la expresión regular o acota los archivos.",
                    408,
                )
            try:
                _, file_matches, count, inspected = future.result(timeout=remaining)
            except (FuturesTimeoutError, TimeoutError):
                cancel.set()
                raise files.FileOperationError(
                    "timeout",
                    "La búsqueda tardó demasiado. Simplifica la expresión regular o acota los archivos.",
                    408,
                ) from None
            if inspected:
                scanned_files += 1
            if count:
                file_count += 1
                total += count
                if len(matches) < limit:
                    needed = limit - len(matches)
                    matches.extend(file_matches[:needed])
    finally:
        cancel.set()
        executor.shutdown(wait=False, cancel_futures=True)

    return {
        "matches": matches,
        "total": total,
        "file_count": file_count,
        "scanned_files": scanned_files,
        "truncated": paths_truncated or total > limit,
        "limit": limit,
        "engine": "python",
    }


def _has_non_utf8_candidates(candidates: list[tuple[str, Path]]) -> bool:
    """Detecta rápido si algún archivo candidato lleva BOM UTF-16/32 o bytes no UTF-8 iniciales."""
    for _, path in candidates:
        try:
            with path.open("rb") as handle:
                head = handle.read(512)
        except OSError:
            continue
        if any(head.startswith(mark) and codec != "utf-8" for mark, codec, _ in files._MARKS):
            return True
        if b"\x00" not in head:
            try:
                head.decode("utf-8")
            except UnicodeDecodeError:
                # Puede ser un corte a mitad de carácter multibyte al final de los 512 bytes o CP1252.
                try:
                    head[:-4].decode("utf-8")
                except UnicodeDecodeError:
                    return True
    return False


def _search_ripgrep(
    root: Path,
    rg_bin: str,
    candidates: list[tuple[str, Path]],
    query: str,
    *,
    regex: bool,
    case_sensitive: bool,
    limit: int,
    paths_truncated: bool,
    timeout: float,
) -> dict | None:
    """Ejecuta `rg --json` con `shell=False` y `--no-follow`. Devuelve `None` si conviene usar Python."""
    if not candidates:
        return {
            "matches": [], "total": 0, "file_count": 0, "scanned_files": 0,
            "truncated": paths_truncated, "limit": limit, "engine": "ripgrep",
        }
    if _has_non_utf8_candidates(candidates):
        return None

    allowed = {posix_path for posix_path, _ in candidates}
    argv = [
        rg_bin,
        "--json",
        "--no-follow",
        "--no-config",
        "--hidden",
        "--max-filesize",
        str(files.MAX_TEXT_BYTES),
        "--color",
        "never",
        "--case-sensitive" if case_sensitive else "--ignore-case",
        *([] if regex else ["--fixed-strings"]),
        "-g", "!.git",
        "-g", "!__pycache__",
        "-g", "!venv",
        "-g", "!node_modules",
        "--",
        query,
        ".",
    ]
    deadline = time.monotonic() + timeout
    try:
        proc = subprocess.Popen(
            argv,
            cwd=root,
            env=clean_subprocess_env(),
            shell=False,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            encoding="utf-8",
            errors="replace",
        )
    except OSError:
        return None

    by_file: dict[str, list[dict]] = {}
    counts_by_file: dict[str, int] = {}
    try:
        assert proc.stdout is not None
        for raw_line in proc.stdout:
            if time.monotonic() > deadline:
                proc.kill()
                raise files.FileOperationError(
                    "timeout",
                    "La búsqueda tardó demasiado. Simplifica la expresión regular o acota los archivos.",
                    408,
                )
            if not raw_line.strip():
                continue
            try:
                event = json.loads(raw_line)
            except ValueError:
                continue
            if event.get("type") != "match":
                continue
            data = event.get("data") or {}
            path_text = (data.get("path") or {}).get("text")
            if not path_text:
                continue
            rel = Path(path_text).as_posix()
            if rel.startswith("./"):
                rel = rel[2:]
            if rel not in allowed:
                continue
            line_text = ((data.get("lines") or {}).get("text") or "").rstrip("\r\n")
            line_number = int(data.get("line_number") or 1)
            submatches = data.get("submatches") or [{}]
            file_rows = by_file.setdefault(rel, [])
            for sub in submatches:
                byte_start = int(sub.get("start") or 0)
                byte_end = int(sub.get("end") or byte_start)
                raw_bytes = line_text.encode("utf-8", errors="replace")
                char_start = len(raw_bytes[:byte_start].decode("utf-8", errors="replace"))
                char_end = len(raw_bytes[:byte_end].decode("utf-8", errors="replace"))
                counts_by_file[rel] = counts_by_file.get(rel, 0) + 1
                file_rows.append({
                    "file": rel,
                    "line_number": line_number,
                    "column": char_start + 1,
                    "match_length": max(0, char_end - char_start),
                    "content": _snippet(line_text, char_start),
                })
        remaining = max(0.05, deadline - time.monotonic())
        proc.wait(timeout=remaining)
    except subprocess.TimeoutExpired:
        proc.kill()
        proc.wait()
        raise files.FileOperationError(
            "timeout",
            "La búsqueda tardó demasiado. Simplifica la expresión regular o acota los archivos.",
            408,
        ) from None
    finally:
        if proc.poll() is None:
            proc.kill()
            proc.wait()
        if proc.stdout:
            proc.stdout.close()
        if proc.stderr:
            proc.stderr.close()

    # Código 0 = hubo coincidencias, 1 = sin coincidencias, 2 = sintaxis/error (fallback a Python).
    if proc.returncode not in (0, 1):
        return None

    ordered_matches: list[dict] = []
    total = 0
    for posix_path, _ in candidates:
        if posix_path not in counts_by_file:
            continue
        total += counts_by_file[posix_path]
        if len(ordered_matches) < limit:
            ordered_matches.extend(by_file[posix_path][:limit - len(ordered_matches)])

    scanned_files = sum(
        1 for _, target in candidates if _is_readable_within_limit(target)
    )
    return {
        "matches": ordered_matches,
        "total": total,
        "file_count": len(counts_by_file),
        "scanned_files": scanned_files,
        "truncated": paths_truncated or total > limit,
        "limit": limit,
        "engine": "ripgrep",
    }


def _is_readable_within_limit(path: Path) -> bool:
    try:
        size = path.stat().st_size
    except OSError:
        return False
    return size <= files.MAX_TEXT_BYTES


def search(
    workspace: "Workspace",
    query: str,
    *,
    regex: bool = False,
    case_sensitive: bool = False,
    glob: str = "",
    limit: int = MAX_MATCHES,
    timeout: float = SEARCH_TIMEOUT_SECONDS,
    prefer_ripgrep: bool = True,
) -> dict:
    """Busca texto o regex en todo el workspace respetando `.gitignore` y exclusiones de seguridad."""
    pattern = _compile_query(query, regex=regex, case_sensitive=case_sensitive)
    root = CanonicalPathGuard.workspace_root(workspace)
    candidates, paths_truncated = collect_searchable_files(workspace, glob=glob)

    if prefer_ripgrep:
        rg_bin = _rg_executable()
        if rg_bin:
            rg_result = _search_ripgrep(
                root,
                rg_bin,
                candidates,
                query,
                regex=regex,
                case_sensitive=case_sensitive,
                limit=limit,
                paths_truncated=paths_truncated,
                timeout=timeout,
            )
            if rg_result is not None:
                return {"query": query, **rg_result}

    py_result = _search_python(
        candidates,
        pattern,
        limit=limit,
        paths_truncated=paths_truncated,
        timeout=timeout,
    )
    return {"query": query, **py_result}


def _compute_file_replacement(
    path: Path,
    pattern: re.Pattern[str],
    replacement: str,
    *,
    regex: bool,
    deadline: float,
) -> dict | None:
    """Calcula el texto reemplazado para un archivo, conservando codificación y finales de línea."""
    if time.monotonic() > deadline:
        raise files.FileOperationError(
            "timeout",
            "La previsualización tardó demasiado. Simplifica la expresión regular o acota los archivos.",
            408,
        )
    raw = files._read_bytes(path)
    text, codec, mark, encoding = files._decode(raw)
    ending = files._line_ending(text)
    normalized = text.replace("\r\n", "\n")

    normalized_rep = _normalize_replacement(replacement, regex=regex)

    def _sub_literal(_match: re.Match[str]) -> str:
        return replacement

    try:
        if regex:
            replaced_norm, count = pattern.subn(normalized_rep, normalized)
        else:
            replaced_norm, count = pattern.subn(_sub_literal, normalized)
    except re.error as exc:
        raise files.FileOperationError(
            "invalid_replacement", f"El texto de reemplazo no es válido: {exc.msg}.", 422,
        ) from None

    if count == 0 or replaced_norm == normalized:
        return None

    samples: list[dict] = []
    old_lines = normalized.split("\n")
    for idx, old_line in enumerate(old_lines, 1):
        if len(samples) >= MAX_SAMPLES_PER_FILE:
            break
        if not pattern.search(old_line):
            continue
        new_line = (
            pattern.sub(normalized_rep, old_line)
            if regex
            else pattern.sub(_sub_literal, old_line)
        )
        if new_line != old_line:
            samples.append({
                "line_number": idx,
                "before": old_line.strip()[:_SNIPPET_LIMIT],
                "after": new_line.strip()[:_SNIPPET_LIMIT],
            })

    if ending == "crlf":
        final_text = replaced_norm.replace("\n", "\r\n")
    else:
        final_text = replaced_norm

    return {
        "raw": raw,
        "etag": files._etag(raw),
        "codec": codec,
        "mark": mark,
        "encoding": encoding,
        "original": text,
        "modified": final_text,
        "replacements": count,
        "samples": samples,
    }


def _resolve_replaceable_file(workspace: "Workspace", relative: str) -> tuple[str, Path]:
    """Valida que un archivo pueda participar en un reemplazo masivo (nunca `.git` ni credenciales)."""
    asked = Path(relative)
    if files._is_git(asked) or CanonicalPathGuard.is_sensitive_path(asked):
        raise files.FileOperationError(
            "forbidden", "Los archivos protegidos o con posibles credenciales están excluidos del reemplazo.", 403,
        )
    try:
        target = CanonicalPathGuard.resolve_in_workspace(workspace, relative, allow_secrets=False)
    except FileSystemException as exc:
        raise files.FileOperationError("forbidden", str(exc), 403) from exc
    root = CanonicalPathGuard.workspace_root(workspace)
    inside = target.relative_to(root)
    if files._is_git(inside) or CanonicalPathGuard.is_sensitive_path(inside):
        raise files.FileOperationError(
            "forbidden", "Los archivos protegidos o con posibles credenciales están excluidos del reemplazo.", 403,
        )
    if not target.exists():
        raise files.FileOperationError("not_found", f"«{asked.as_posix()}» ya no existe.", 404, path=asked.as_posix())
    if not target.is_file():
        raise files.FileOperationError("forbidden", f"«{asked.as_posix()}» no es un archivo editable.", 403)
    return asked.as_posix(), target


def preview_replace(
    workspace: "Workspace",
    query: str,
    replacement: str,
    *,
    regex: bool = False,
    case_sensitive: bool = False,
    glob: str = "",
    detail_path: str | None = None,
    limit: int = MAX_REPLACE_FILES,
    timeout: float = SEARCH_TIMEOUT_SECONDS,
) -> dict:
    """Calcula la vista previa del reemplazo sin modificar ningún archivo en disco."""
    pattern = _compile_query(query, regex=regex, case_sensitive=case_sensitive)
    deadline = time.monotonic() + timeout

    if detail_path:
        posix_path, target = _resolve_replaceable_file(workspace, detail_path)
        computed = _compute_file_replacement(
            target, pattern, replacement, regex=regex, deadline=deadline,
        )
        if computed is None:
            raw = files._read_bytes(target)
            text, _, _, _ = files._decode(raw)
            return {
                "detail": {
                    "path": posix_path,
                    "etag": files._etag(raw),
                    "original": text,
                    "modified": text,
                    "replacements": 0,
                },
            }
        return {
            "detail": {
                "path": posix_path,
                "etag": computed["etag"],
                "original": computed["original"],
                "modified": computed["modified"],
                "replacements": computed["replacements"],
            },
        }

    candidates, paths_truncated = collect_searchable_files(workspace, glob=glob)
    affected: list[dict] = []
    total_replacements = 0
    file_count = 0
    scanned_files = 0
    truncated = paths_truncated

    for posix_path, target in candidates:
        try:
            computed = _compute_file_replacement(
                target, pattern, replacement, regex=regex, deadline=deadline,
            )
        except files.FileOperationError as error:
            if error.code in {"binary", "too_large", "not_found", "is_folder", "forbidden"}:
                continue
            raise
        scanned_files += 1
        if computed is None:
            continue
        file_count += 1
        total_replacements += computed["replacements"]
        if len(affected) < limit:
            affected.append({
                "path": posix_path,
                "etag": computed["etag"],
                "replacements": computed["replacements"],
                "read_only": not os.access(target, os.W_OK),
                "samples": computed["samples"],
            })
        else:
            truncated = True

    return {
        "files": affected,
        "file_count": file_count,
        "total_replacements": total_replacements,
        "scanned_files": scanned_files,
        "truncated": truncated,
        "limit": limit,
    }


def apply_replace(
    workspace: "Workspace",
    query: str,
    replacement: str,
    targets: list[dict[str, str]],
    *,
    regex: bool = False,
    case_sensitive: bool = False,
    timeout: float = SEARCH_TIMEOUT_SECONDS,
) -> dict:
    """Aplica el reemplazo de forma atómica sobre los archivos y `etag` confirmados."""
    if not targets:
        raise files.FileOperationError("invalid", "No hay archivos seleccionados para reemplazar.", 400)
    pattern = _compile_query(query, regex=regex, case_sensitive=case_sensitive)
    deadline = time.monotonic() + timeout

    seen_paths: set[str] = set()
    prepared: list[dict] = []
    for item in targets:
        posix_path, target = _resolve_replaceable_file(workspace, item["path"])
        if posix_path in seen_paths:
            continue
        seen_paths.add(posix_path)
        if not os.access(target, os.W_OK):
            raise files.FileOperationError(
                "read_only", f"«{posix_path}» es de sólo lectura.", 403, path=posix_path,
            )
        computed = _compute_file_replacement(
            target, pattern, replacement, regex=regex, deadline=deadline,
        )
        raw_now = computed["raw"] if computed else files._read_bytes(target)
        etag_now = files._etag(raw_now)
        if etag_now != item["etag"]:
            raise files.FileOperationError(
                "conflict",
                f"«{posix_path}» cambió en el disco desde la vista previa. Vuelve a previsualizar el reemplazo.",
                409,
                path=posix_path,
            )
        if computed is None:
            continue
        codec = computed["codec"]
        encoding = computed["encoding"]
        try:
            new_bytes = computed["mark"] + computed["modified"].encode(codec)
        except UnicodeEncodeError as exc:
            raise files.FileOperationError(
                "encoding",
                f"«{posix_path}» usa {encoding} y no admite algunos caracteres del reemplazo.",
                422,
                path=posix_path,
                encoding=encoding,
            ) from exc
        if files._decode(new_bytes)[0] != computed["modified"]:
            raise files.FileOperationError(
                "encoding",
                f"«{posix_path}» no se puede guardar como {encoding} sin alterar el texto.",
                422,
                path=posix_path,
                encoding=encoding,
            )
        if len(new_bytes) > files.MAX_TEXT_BYTES:
            raise files.FileOperationError(
                "too_large",
                f"«{posix_path}» superaría el límite del editor tras el reemplazo.",
                413,
                path=posix_path,
                limit=files.MAX_TEXT_BYTES,
            )
        prepared.append({
            "rel": posix_path,
            "path": target,
            "original": raw_now,
            "data": new_bytes,
            "etag": files._etag(new_bytes),
            "mode": stat.S_IMODE(target.stat().st_mode),
            "replacements": computed["replacements"],
            "temp": None,
        })

    if not prepared:
        return {"replaced_files": 0, "total_replacements": 0, "files": []}

    applied: list[dict] = []
    try:
        for entry in prepared:
            with NamedTemporaryFile(dir=entry["path"].parent, prefix=".kroncode-", delete=False) as temp_file:
                temp_path = Path(temp_file.name)
                temp_file.write(entry["data"])
                temp_file.flush()
                os.fsync(temp_file.fileno())
            temp_path.chmod(entry["mode"])
            entry["temp"] = temp_path

        with WRITE_LOCK:
            for entry in prepared:
                current = CanonicalPathGuard.resolve_in_workspace(workspace, entry["rel"], allow_secrets=False)
                if (
                    current.parts != entry["path"].parts
                    or not current.is_file()
                    or current.read_bytes() != entry["original"]
                ):
                    raise files.FileOperationError(
                        "conflict",
                        f"«{entry['rel']}» cambió en el disco mientras se aplicaba el reemplazo.",
                        409,
                        path=entry["rel"],
                    )
            try:
                for entry in prepared:
                    os.replace(entry["temp"], entry["path"])
                    entry["temp"] = None
                    applied.append(entry)
            except OSError as exc:
                # Reversión de emergencia si el sistema falló a mitad del lote.
                for done in reversed(applied):
                    try:
                        with NamedTemporaryFile(dir=done["path"].parent, prefix=".kroncode-rb-", delete=False) as rb:
                            rb_path = Path(rb.name)
                            rb.write(done["original"])
                            rb.flush()
                            os.fsync(rb.fileno())
                        rb_path.chmod(done["mode"])
                        os.replace(rb_path, done["path"])
                    except OSError:
                        pass
                raise files.FileOperationError(
                    "failed", "El sistema no pudo completar el reemplazo en todos los archivos.", 422,
                ) from exc
    finally:
        for entry in prepared:
            if entry["temp"] is not None:
                entry["temp"].unlink(missing_ok=True)

    return {
        "replaced_files": len(applied),
        "total_replacements": sum(item["replacements"] for item in applied),
        "files": [
            {"path": item["rel"], "etag": item["etag"], "replacements": item["replacements"]}
            for item in applied
        ],
    }


def _normalize_workspace_path(raw_path: str, root: Path) -> str | None:
    """Convierte una ruta absoluta o relativa de salida de consola en ruta POSIX dentro del workspace."""
    cleaned = raw_path.strip().strip("'\"").replace("\\", "/")
    root_posix = root.as_posix().rstrip("/")
    if os.name == "nt":
        if re.match(r"^[A-Za-z]:/", cleaned):
            if not cleaned.casefold().startswith(root_posix.casefold() + "/"):
                return None
            cleaned = cleaned[len(root_posix) + 1:]
    elif cleaned.startswith("/"):
        if not cleaned.startswith(root_posix + "/"):
            return None
        cleaned = cleaned[len(root_posix) + 1:]
    while cleaned.startswith("./"):
        cleaned = cleaned[2:]
    if not cleaned or any(part in {"", "..", ".git"} for part in cleaned.split("/")):
        return None
    try:
        target = CanonicalPathGuard._resolve_within(root, Path(cleaned), allow_secrets=False)
    except FileSystemException:
        return None
    return target.relative_to(root).as_posix() if target.is_file() else None


def parse_diagnostics(output: str, workspace: "Workspace", *, source: str = "terminal") -> list[dict]:
    """Extrae diagnósticos estructurados de salidas de `run_tests`, tracebacks Python y linters."""
    root = CanonicalPathGuard.workspace_root(workspace)
    clean_text = _ANSI_RE.sub("", output or "")
    lines = clean_text.splitlines()
    problems: list[dict] = []
    seen: set[tuple] = set()

    def _add(severity: str, rel_path: str, line_num: int, col_num: int, message: str, code: str = ""):
        key = (severity, rel_path, line_num, col_num, message)
        if key in seen:
            return
        seen.add(key)
        problems.append({
            "severity": severity,
            "path": rel_path,
            "line": max(1, line_num),
            "column": max(1, col_num),
            "code": code,
            "message": message.strip(),
            "source": source,
        })

    last_frame: tuple[str, int, int] | None = None
    index = 0
    while index < len(lines):
        line = lines[index]
        tb = _TRACEBACK_FILE_RE.match(line)
        if tb:
            rel = _normalize_workspace_path(tb.group(1), root)
            line_no = int(tb.group(2))
            col_no = 1
            if index + 2 < len(lines):
                caret = _CARET_COL_RE.match(lines[index + 2])
                if caret:
                    snippet_indent = len(lines[index + 1]) - len(lines[index + 1].lstrip())
                    col_no = max(1, len(caret.group(1)) - snippet_indent + 1)
            if rel:
                last_frame = (rel, line_no, col_no)
            index += 1
            continue

        if last_frame is not None:
            exc = _PYTHON_EXC_RE.match(line)
            if exc:
                exc_name = exc.group(1)
                detail = (exc.group(2) or "").strip()
                msg = f"{exc_name}: {detail}" if detail else exc_name
                sev = "warning" if exc_name.endswith("Warning") else "error"
                _add(sev, last_frame[0], last_frame[1], last_frame[2], msg, exc_name)
                last_frame = None
                index += 1
                continue
            if not line.strip():
                last_frame = None

        tsc = _TSC_PAREN_RE.match(line)
        if tsc:
            rel = _normalize_workspace_path(tsc.group(1), root)
            if rel:
                raw_sev = tsc.group(4).lower()
                sev = "warning" if raw_sev == "warning" else "info" if raw_sev == "info" else "error"
                _add(sev, rel, int(tsc.group(2)), int(tsc.group(3)), tsc.group(6), tsc.group(5) or "")
            index += 1
            continue

        pytest_hit = _PYTEST_SUMMARY_RE.match(line)
        if pytest_hit:
            rel = _normalize_workspace_path(pytest_hit.group(1), root)
            if rel:
                exc_name = pytest_hit.group(3)
                detail = (pytest_hit.group(4) or "").strip()
                msg = f"{exc_name}: {detail}" if detail else exc_name
                _add("error", rel, int(pytest_hit.group(2)), 1, msg, exc_name)
            index += 1
            continue

        linter = _LINTER_COLON_RE.match(line)
        if linter:
            rel = _normalize_workspace_path(linter.group(1), root)
            if rel:
                raw_sev = (linter.group(4) or "").lower()
                code = linter.group(5) or ""
                if raw_sev in {"warning"} or code.startswith("W"):
                    sev = "warning"
                elif raw_sev in {"info", "note"}:
                    sev = "info"
                else:
                    sev = "error"
                _add(
                    sev,
                    rel,
                    int(linter.group(2)),
                    int(linter.group(3) or 1),
                    linter.group(6),
                    code,
                )
        index += 1

    return problems
