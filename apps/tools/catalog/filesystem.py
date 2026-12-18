import difflib
import hashlib
import os
from tempfile import NamedTemporaryFile

from pydantic import Field, model_validator

from apps.projects import files
from apps.projects.services import CanonicalPathGuard, FileSystemException, WorkspaceService, WRITE_LOCK, replace_file
from .common import ToolArgs


class ListDirArgs(ToolArgs):
    subpath: str = Field(default="", description="Ruta relativa a listar")


def list_dir(args, workspace):
    tree = WorkspaceService.get_tree(workspace, args["subpath"])
    rows = ["Archivos:"]
    for item in tree:
        prefix = "[DIR]" if item["is_dir"] else "[FILE]"
        rows.append(f"{prefix} {item['rel_path']}")
    return "\n".join(rows)


class GrepSearchArgs(ToolArgs):
    query: str = Field(min_length=1, description="Texto a buscar")


def grep_search(args, workspace):
    results = WorkspaceService.search_text(workspace, args["query"])
    if not results:
        return "No se encontraron coincidencias."
    return "\n".join(f"{row['file']}:{row['line_number']} -> {row['content']}" for row in results)


class ReplaceContentArgs(ToolArgs):
    filepath: str = Field(description="Ruta relativa del archivo a modificar")
    target_content: str = Field(min_length=1, description="Bloque único de código a reemplazar")
    replacement_content: str = Field(description="Nuevo bloque de código")


class ReadFileArgs(ToolArgs):
    filepath: str
    start_line: int = Field(default=1, ge=1)
    end_line: int | None = Field(default=None, ge=1)
    max_lines: int = Field(default=200, ge=1, le=2000)

    @model_validator(mode="after")
    def ordered(self):
        if self.end_line is not None and self.end_line < self.start_line:
            raise ValueError("Rango de líneas invertido.")
        return self


def read_file(args, workspace):
    text = files.read(workspace, args["filepath"])["content"]
    lines = text.splitlines(keepends=True)
    start = args["start_line"] - 1
    end = min(args["end_line"] or len(lines), len(lines))
    stop = min(end, start + args["max_lines"])
    return "".join(lines[start:stop]) + ("\n... (truncado)" if stop < end else "")


class FileChangeArgs(ToolArgs):
    filepath: str = Field(min_length=1, max_length=512)
    dry_run: bool = False


class CreateFileArgs(FileChangeArgs):
    content: str = Field(max_length=files.MAX_TEXT_BYTES)


class PatchBlock(ToolArgs):
    start_line: int = Field(ge=1, description="Línea inicial en el original, margen de cinco líneas.")
    old: str = Field(min_length=1, max_length=32000)
    new: str = Field(max_length=32000)


class ApplyPatchArgs(FileChangeArgs):
    hunks: list[PatchBlock] = Field(min_length=1, max_length=32)


def _indent_match(actual, expected, replacement):
    # Sólo se permite un desplazamiento uniforme de la sangría del bloque.
    if actual == expected:
        return replacement
    sample = next((i for i, line in enumerate(expected) if line.strip()), None)
    if sample is None:
        return None
    def prefix(line):
        return line[:len(line) - len(line.lstrip(" \t"))]

    before, after = prefix(expected[sample]), prefix(actual[sample])
    if before == after or abs(len(before) - len(after)) > 8:
        return None
    def shift(lines):
        if any(line.strip() and not line.startswith(before) for line in lines):
            return None
        return [after + line[len(before):] if line.strip() else line for line in lines]

    if shift(expected) == actual:
        return shift(replacement)
    return None


def _patch(text, hunks):
    lines = text.splitlines(keepends=True)
    values = [line.rstrip("\r\n") for line in lines]
    changes = []
    for hunk in hunks:
        center = hunk["start_line"] - 1
        old = hunk["old"].splitlines()
        new = hunk["new"].splitlines()
        matches = []
        for i in range(max(0, center - 5), min(len(lines) - len(old) + 1, center + 6)):
            replacement = _indent_match(values[i:i + len(old)], old, new)
            if replacement is not None:
                matches.append((i, i + len(old), replacement))
        if len(matches) != 1:
            nearby = "\n".join(f"{k + 1}: {values[k][:160]}" for k in range(
                max(0, center - 5), min(len(lines), center + 6)))
            raise FileSystemException(f"Se encontraron {len(matches)} coincidencias. Revisa el bloque.\n{nearby}")
        changes.append(matches[0])
    boundary = len(lines)
    for start, end, replacement in sorted(changes, reverse=True):
        if end > boundary:
            raise FileSystemException("Los bloques se solapan. Revisa los rangos.")
        ending = lines[end - 1][len(values[end - 1]):]
        separator = ending or ("\r\n" if "\r\n" in text else "\n")
        lines[start:end] = [separator.join(replacement) + ending] if replacement else []
        boundary = start
    return "".join(lines)


def _propose(name, args, workspace):
    relative = args["filepath"]
    if name == "create_file":
        path, _ = files._new_entry(workspace, relative, False)
        if path.exists():
            raise FileSystemException("El archivo ya existe. Elige otra ruta.")
        original, text, codec, mark = None, "", "utf-8", b""
        result = args["content"]
    else:
        path, _ = files._entry(workspace, relative, False)
        original = files._read_bytes(path)
        text, codec, mark, _ = files._decode(original)
        if name == "delete_file":
            result = None
        elif name == "apply_patch":
            result = _patch(text, args["hunks"])
        elif name == "replace_file_content":
            old, new = args["target_content"], args["replacement_content"]
            if "\r\n" in text and "\r" not in old + new:
                old, new = old.replace("\n", "\r\n"), new.replace("\n", "\r\n")
            offset = text.find(old)
            if offset < 0 or text.find(old, offset + 1) >= 0:
                raise FileSystemException("El bloque de destino debe aparecer exactamente una vez.")
            result = text.replace(old, new, 1)
        else:
            raise FileSystemException("Operación de archivo desconocida.")
    if "\0" in text or (result is not None and "\0" in result):
        raise FileSystemException("Sólo se admiten archivos de texto.")
    data = None if result is None else mark + result.encode(codec)
    if data == original or (data is not None and len(data) > files.MAX_TEXT_BYTES):
        raise FileSystemException("El cambio está vacío o supera el límite del editor.")
    digest = hashlib.sha256(name.encode() + b"\0" + os.fsencode(path))
    for content in (original, data):
        digest.update(hashlib.sha256(content or b"").digest())
    return path, original, data, text, result, digest.hexdigest()


def preview_change(name, args, workspace):
    _, original, _, before, after, digest = _propose(name, args, workspace)
    rel = args["filepath"]
    left = "/dev/null" if original is None else f"a/{rel}"
    right = "/dev/null" if after is None else f"b/{rel}"
    parts = difflib.unified_diff(before.splitlines(True), (after or "").splitlines(True), left, right)
    diff = "".join(line if line.endswith("\n") else line + "\n\\ No newline at end of file\n" for line in parts)
    return diff or f"--- {left}\n+++ {right}\n", digest


def proposal_texts(name, args, workspace):
    """Texto actual y texto propuesto completos, para revisarlos en el Diff Editor. No escribe."""
    _, original, _, before, after, digest = _propose(name, args, workspace)
    return {"original": before, "modified": after or "", "created": original is None, "deleted": after is None}, digest


def preview_replacement(args, workspace):
    return preview_change("replace_file_content", args, workspace)


def _create(workspace, relative, path, data):
    # rename en Windows y link en POSIX fallan si otro proceso ya publicó el destino.
    temporary = None
    try:
        with NamedTemporaryFile(dir=path.parent, prefix=".kroncode-", delete=False) as tmp:
            temporary = path.parent / os.path.basename(tmp.name)
            tmp.write(data)
            tmp.flush()
            os.fsync(tmp.fileno())
        with WRITE_LOCK:
            if files._new_entry(workspace, relative, False)[0] != path:
                raise FileSystemException("La ruta cambió. Revisa el destino.")
            if os.name == "nt":
                os.rename(temporary, path)
                temporary = None
            else:
                os.link(temporary, path)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)


def _apply(name, args, workspace, expected_digest, checkpoint=None):
    path, original, data, _, _, digest = _propose(name, args, workspace)
    if not expected_digest or digest != expected_digest:
        raise FileSystemException("El archivo o la propuesta cambió. Solicita otra vista previa.")
    rel = args["filepath"]
    # El checkpoint se registra antes de escribir y se descarta si la escritura no ocurre.
    discard = checkpoint(rel, path, original, data) if checkpoint else None
    try:
        if original is None:
            _create(workspace, rel, path, data)
        elif data is None:
            with WRITE_LOCK:
                current, _ = files._entry(workspace, rel, False)
                if current != path or files._read_bytes(current) != original:
                    raise FileSystemException("El archivo cambió antes de eliminarlo.")
                current.unlink()
        elif not replace_file(workspace, rel, path, original, data):
            raise FileSystemException("El archivo cambió durante la edición.")
    except BaseException:
        if discard:
            discard()
        raise
    return "Cambio aplicado."


def create_file(args, workspace, *, expected_digest, checkpoint=None):
    return _apply("create_file", args, workspace, expected_digest, checkpoint)


def apply_patch(args, workspace, *, expected_digest, checkpoint=None):
    return _apply("apply_patch", args, workspace, expected_digest, checkpoint)


def delete_file(args, workspace, *, expected_digest, checkpoint=None):
    return _apply("delete_file", args, workspace, expected_digest, checkpoint)


def replace_file_content(args, workspace, *, expected_digest, checkpoint=None):
    return _apply("replace_file_content", args, workspace, expected_digest, checkpoint)
