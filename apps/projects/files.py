"""Archivos de un workspace para el editor: leer, guardar, crear, renombrar y eliminar.

Son acciones de una persona. A diferencia de las herramientas del agente, admiten archivos con
credenciales, como `.env`, si quien llama confirma que lo sabe. Nada alcanza `.git`.
"""

import os
import shutil
from collections import deque
from hashlib import sha256
from pathlib import Path

import pathspec

from .services import WRITE_LOCK, CanonicalPathGuard, FileSystemException, WorkspaceService, replace_file

MAX_TEXT_BYTES = 5 * 1024 * 1024
MAX_PATHS = 20_000
_MAX_IGNORE_BYTES = 256 * 1024
_SAMPLE_BYTES = 8192
_MAX_COUNT = 1000
# (marca inicial, códec, nombre). La de UTF-32 LE empieza como la de UTF-16 LE: va antes.
_MARKS = [
    (b"\xff\xfe\x00\x00", "utf-32-le", "utf-32-le"), (b"\x00\x00\xfe\xff", "utf-32-be", "utf-32-be"),
    (b"\xef\xbb\xbf", "utf-8", "utf-8-bom"), (b"\xff\xfe", "utf-16-le", "utf-16-le"), (b"\xfe\xff", "utf-16-be", "utf-16-be"),
]


class FileOperationError(FileSystemException):
    """Error que la interfaz distingue por `code`; `details` añade datos para decidir."""

    def __init__(self, code, message, status, **details):
        super().__init__(message)
        self.code = code
        self.status = status
        self.details = details


def _missing():
    return FileOperationError("not_found", "El archivo o la carpeta ya no existe.", 404)


def _exists(path):
    return FileOperationError("exists", f"Ya existe «{path.name}» en esa carpeta.", 409)


def _etag(data):
    return sha256(data).hexdigest()


def _is_git(path):
    return any(part.rstrip(" .").casefold() == ".git" for part in path.parts)


def _resolve(workspace, relative, acknowledge):
    """Ruta real dentro del workspace y si contiene credenciales."""
    path = CanonicalPathGuard.resolve_in_workspace(workspace, relative, allow_secrets=True)
    asked = Path(relative)
    inside = path.relative_to(CanonicalPathGuard.workspace_root(workspace))
    if _is_git(asked) or _is_git(inside):
        raise FileOperationError("forbidden", "La carpeta .git no se puede abrir ni modificar desde el editor.", 403)
    sensitive = any(map(CanonicalPathGuard.is_secret_path, (asked, inside)))
    if sensitive and not acknowledge:
        raise FileOperationError(
            "sensitive", "Este archivo puede contener credenciales. Está excluido del contexto de la IA.", 403,
        )
    return path, sensitive


def _entry(workspace, relative, acknowledge):
    """Ubicación del propio elemento, sin seguirlo si es un enlace, para crearlo, moverlo o borrarlo."""
    asked = Path(relative)
    if not asked.parts:
        raise FileOperationError("forbidden", "La carpeta del workspace no se puede cambiar desde aquí.", 403)
    _, sensitive = _resolve(workspace, relative, acknowledge)
    parent, _ = _resolve(workspace, str(asked.parent), acknowledge)
    entry = parent / asked.name
    if entry.is_symlink() or entry.is_junction():
        raise FileOperationError("link", "Los enlaces no se pueden renombrar ni eliminar desde el editor.", 403)
    return entry, sensitive


def _new_entry(workspace, relative, acknowledge):
    name = Path(relative).name
    # Windows quita los espacios y puntos finales: se crearía un nombre distinto del pedido.
    if name != name.rstrip(" .") or any(ord(char) < 32 for char in name):
        raise FileOperationError("invalid_name", "El nombre no puede terminar en espacio o punto.", 422)
    entry, sensitive = _entry(workspace, relative, acknowledge)
    if not entry.parent.is_dir():
        raise FileOperationError("not_found", "La carpeta de destino no existe.", 404)
    return entry, sensitive


def _binary(size):
    return FileOperationError("binary", "Es un archivo binario y no se puede editar como texto.", 415, size=size)


def _decode(data):
    """Texto, códec, marca inicial y nombre de la codificación."""
    for mark, codec, name in _MARKS:
        if data.startswith(mark):
            break
    else:
        mark, codec, name = b"", "utf-8", "utf-8"
        if b"\x00" in data[:_SAMPLE_BYTES]:
            raise _binary(len(data))
    try:
        return data[len(mark):].decode(codec), codec, mark, name
    except UnicodeDecodeError:
        if mark or b"\x00" in data:
            raise _binary(len(data)) from None
    try:
        # Frecuente en archivos antiguos de Windows. Cada byte vuelve a ser el mismo al guardar.
        return data.decode("cp1252"), "cp1252", b"", "windows-1252"
    except UnicodeDecodeError:
        raise _binary(len(data)) from None


def _line_ending(text):
    crlf = text.count("\r\n")
    lf = text.count("\n") - crlf
    if crlf and lf:
        return "mixed"
    return "crlf" if crlf else "lf" if lf else ""


def _read_bytes(path):
    if path.is_dir():
        raise FileOperationError("is_folder", "La ruta es una carpeta.", 422)
    if not path.exists():
        raise _missing()
    if not path.is_file():
        raise FileOperationError("forbidden", "Sólo se pueden abrir archivos normales.", 403)
    with path.open("rb") as source:
        data = source.read(MAX_TEXT_BYTES + 1)
    if len(data) > MAX_TEXT_BYTES:
        size = path.stat().st_size
        if b"\x00" in data[:_SAMPLE_BYTES] and not any(data.startswith(mark) for mark, *_ in _MARKS):
            raise _binary(size)
        raise FileOperationError(
            "too_large", f"El archivo supera el límite de {MAX_TEXT_BYTES // 1024**2} MB del editor.", 413,
            size=size, limit=MAX_TEXT_BYTES,
        )
    return data


def _check_etag(path, etag):
    if etag and _etag(_read_bytes(path)) != etag:
        raise FileOperationError("conflict", "El archivo cambió en el disco desde que lo abriste.", 409)


def list_folder(workspace, relative=""):
    path, _ = _resolve(workspace, relative, acknowledge=True)
    if not path.is_dir():
        raise _missing()
    return WorkspaceService.get_tree(workspace, relative, include_secrets=True)


def _ignore_rules(folder):
    """Reglas del `.gitignore` de una carpeta, o None. Un archivo enorme o ilegible no cuenta."""
    path = folder / ".gitignore"
    try:
        if path.is_symlink() or not path.is_file() or path.stat().st_size > _MAX_IGNORE_BYTES:
            return None
        spec = pathspec.GitIgnoreSpec.from_lines(path.read_text(encoding="utf-8", errors="replace").splitlines())
    except (OSError, ValueError):
        return None
    return spec if spec.patterns else None


def _ignored(rules, relative, is_dir):
    """Como Git: decide el `.gitignore` más profundo que tenga una regla para la ruta."""
    for base, spec in reversed(rules):
        decision = spec.check_file(relative.relative_to(base).as_posix() + ("/" if is_dir else "")).include
        if decision is not None:
            return decision
    return False


def list_paths(workspace, *, limit=MAX_PATHS):
    """Archivos del workspace para abrirlos por nombre, sin lo que ignora `.gitignore`.

    No sigue enlaces a carpetas; un enlace a un archivo sólo aparece si apunta dentro del workspace.
    Recorre por niveles: si hay más de `limit`, quedan fuera los más profundos.
    """
    root = CanonicalPathGuard.workspace_root(workspace)
    found, sensitive = [], []
    pending = deque([(Path(), [])])
    truncated = False
    while pending and not truncated:
        folder, rules = pending.popleft()
        spec = _ignore_rules(root / folder)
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
                        entry.is_junction() or entry.name in WorkspaceService._IGNORED_DIRS
                        or _is_git(Path(entry.name)) or _ignored(rules, relative, True)
                    ):
                        continue
                    CanonicalPathGuard._resolve_within(root, relative, allow_secrets=True)
                    pending.append((relative, rules))
                    continue
                if entry.is_symlink():
                    target = CanonicalPathGuard._resolve_within(root, relative, allow_secrets=True)
                    if not target.is_file() or _is_git(target.relative_to(root)):
                        continue
                    secret = CanonicalPathGuard.is_secret_path(target.relative_to(root))
                elif entry.is_file(follow_symlinks=False):
                    secret = False
                else:
                    continue
            except (OSError, FileSystemException):
                continue
            if _ignored(rules, relative, False):
                continue
            if len(found) == limit:
                truncated = True
                break
            path = relative.as_posix()
            found.append(path)
            if secret or CanonicalPathGuard.is_secret_path(relative):
                sensitive.append(path)
    found.sort(key=str.casefold)
    return {"paths": found, "sensitive": sensitive, "truncated": truncated, "limit": limit}


def read(workspace, relative, *, acknowledge=False):
    path, sensitive = _resolve(workspace, relative, acknowledge)
    data = _read_bytes(path)
    text, _, _, encoding = _decode(data)
    return {
        "path": Path(relative).as_posix(), "content": text, "etag": _etag(data), "size": len(data),
        "encoding": encoding, "line_ending": _line_ending(text), "sensitive": sensitive,
        "read_only": not os.access(path, os.W_OK),
    }


def save(workspace, relative, content, etag, *, to_utf8=False, acknowledge=False):
    """Guardar conservando la codificación y los finales de línea del archivo en disco."""
    path, sensitive = _resolve(workspace, relative, acknowledge)
    try:
        original = _read_bytes(path)
    except FileOperationError as error:
        if error.code == "not_found":
            raise FileOperationError("deleted", "El archivo se eliminó o se movió desde que lo abriste.", 409) from error
        raise
    if _etag(original) != etag:
        raise FileOperationError(
            "conflict", "El archivo cambió en el disco desde que lo abriste.", 409, etag=_etag(original),
        )
    if not os.access(path, os.W_OK):
        raise FileOperationError("read_only", "El archivo es de sólo lectura.", 403)

    text, codec, mark, encoding = _decode(original)
    if to_utf8 and codec != "utf-8":
        codec, mark, encoding = "utf-8", b"", "utf-8"
    ending = _line_ending(text)
    if ending in {"lf", "crlf"}:
        content = content.replace("\r\n", "\n")
        if ending == "crlf":
            content = content.replace("\n", "\r\n")
    try:
        data = mark + content.encode(codec)
    except UnicodeEncodeError as error:
        raise FileOperationError(
            "encoding", f"El texto tiene caracteres que no existen en {encoding}.", 422, encoding=encoding,
        ) from error
    # Lo guardado debe poder abrirse después, y leerse igual.
    if _decode(data)[0] != content:
        raise FileOperationError(
            "encoding", f"El texto no se puede guardar como {encoding} sin alterarlo.", 422, encoding=encoding,
        )
    if len(data) > MAX_TEXT_BYTES:
        raise FileOperationError("too_large", "El texto supera el límite del editor.", 413, size=len(data), limit=MAX_TEXT_BYTES)

    if data != original and not replace_file(workspace, relative, path, original, data, allow_secrets=True):
        raise FileOperationError("conflict", "El archivo cambió en el disco mientras se guardaba.", 409)
    return {
        "path": Path(relative).as_posix(), "etag": _etag(data), "size": len(data), "encoding": encoding,
        "line_ending": _line_ending(content), "sensitive": sensitive,
    }


def create(workspace, relative, *, folder=False, acknowledge=False):
    entry, _ = _new_entry(workspace, relative, acknowledge)
    try:
        if folder:
            entry.mkdir()
        else:
            entry.open("xb").close()
    except FileExistsError:
        raise _exists(entry) from None
    return {"path": Path(relative).as_posix(), "is_dir": folder, "etag": None if folder else _etag(b"")}


def rename(workspace, relative, new_relative, *, etag=None, acknowledge=False):
    source, _ = _entry(workspace, relative, acknowledge)
    target, sensitive = _new_entry(workspace, new_relative, acknowledge)
    if not source.exists():
        raise _missing()
    if target != source and target.is_relative_to(source):
        raise FileOperationError("invalid_name", "Una carpeta no se puede mover dentro de sí misma.", 422)
    with WRITE_LOCK:
        _check_etag(source, etag)
        # Cambiar sólo las mayúsculas da el mismo archivo en Windows y macOS.
        if os.path.lexists(target) and not target.samefile(source):
            raise _exists(target)
        source.rename(target)
    return {"path": Path(new_relative).as_posix(), "is_dir": target.is_dir(), "sensitive": sensitive}


def _inspect_folder(folder):
    """Cantidad de elementos, hasta un máximo. Rechaza la carpeta si contiene un repositorio."""
    count = 0
    for _, folders, files in os.walk(folder):
        if any(name.casefold() == ".git" for name in (*folders, *files)):
            raise FileOperationError("repository", "La carpeta contiene un repositorio Git. Elimínala desde tu sistema.", 403)
        count += len(folders) + len(files)
    return min(count, _MAX_COUNT)


def delete(workspace, relative, *, recursive=False, etag=None, acknowledge=False):
    """Eliminar de forma permanente. Una carpeta con contenido exige `recursive`."""
    entry, _ = _entry(workspace, relative, acknowledge)
    if not entry.exists():
        raise _missing()
    if not entry.is_dir():
        with WRITE_LOCK:
            _check_etag(entry, etag)
            entry.unlink()
        return {"path": Path(relative).as_posix(), "is_dir": False}
    count = _inspect_folder(entry)
    if count and not recursive:
        raise FileOperationError("not_empty", "La carpeta no está vacía.", 409, entries=count, more=count == _MAX_COUNT)
    if count:
        try:
            shutil.rmtree(entry)
        except OSError as error:
            raise FileOperationError(
                "partial", "No se pudo eliminar toda la carpeta. Puede que una parte ya se haya borrado.", 409,
            ) from error
    else:
        entry.rmdir()
    return {"path": Path(relative).as_posix(), "is_dir": True}
