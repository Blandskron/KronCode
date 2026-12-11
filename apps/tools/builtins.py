import difflib
import hashlib
import os
from pathlib import Path
import re
import stat
import subprocess
import sys
from tempfile import NamedTemporaryFile

from pydantic import BaseModel, ConfigDict, Field

from apps.projects.services import CanonicalPathGuard, FileSystemException, WorkspaceService
from .registry import registry


class ToolArgs(BaseModel):
    model_config = ConfigDict(extra="forbid")


class ListDirArgs(ToolArgs):
    subpath: str = Field(default="", description="Ruta relativa a listar")


def list_dir(args, workspace):
    tree = WorkspaceService.get_tree(workspace, args["subpath"])
    rows = ["Archivos:"]
    for item in tree:
        prefix = "[DIR]" if item["is_dir"] else "[FILE]"
        rows.append(f"{prefix} {item['rel_path']}")
    return "\n".join(rows)


class ReadFileArgs(ToolArgs):
    filepath: str = Field(description="Ruta relativa del archivo a leer")
    max_lines: int = Field(default=200, ge=1, le=2000)


def read_file(args, workspace):
    path = CanonicalPathGuard.resolve_in_workspace(workspace, args["filepath"])
    if not path.is_file():
        raise FileSystemException("La ruta debe apuntar a un archivo.")
    with path.open(encoding="utf-8") as source:
        lines = []
        for index, line in enumerate(source):
            if index == args["max_lines"]:
                lines.append("\n... (truncado)")
                break
            lines.append(line)
    return "".join(lines)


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


def _replacement(args, workspace):
    path = CanonicalPathGuard.resolve_in_workspace(workspace, args["filepath"])
    if not path.is_file():
        raise FileSystemException("La ruta debe apuntar a un archivo.")
    original = path.read_bytes()
    text = original.decode("utf-8")
    target = args["target_content"]
    replacement = args["replacement_content"]
    if "\r\n" in text and "\r" not in target + replacement:
        target = target.replace("\n", "\r\n")
        replacement = replacement.replace("\n", "\r\n")
    position = text.find(target)
    if position < 0 or text.find(target, position + 1) >= 0:
        raise FileSystemException("El bloque de destino debe aparecer exactamente una vez.")
    return path, original, text.replace(target, replacement, 1)


def _replacement_digest(path, content):
    digest = hashlib.sha256(os.fsencode(path) + b"\x00")
    digest.update(content)
    return digest.hexdigest()


def preview_replacement(args, workspace):
    path, original, replacement = _replacement(args, workspace)
    diff = difflib.unified_diff(
        original.decode("utf-8").splitlines(keepends=True),
        replacement.splitlines(keepends=True),
        fromfile=f"a/{args['filepath']}",
        tofile=f"b/{args['filepath']}",
    )
    return "".join(diff), _replacement_digest(path, original)


def replace_file_content(args, workspace, *, expected_digest):
    path, original, replacement = _replacement(args, workspace)
    if not expected_digest or _replacement_digest(path, original) != expected_digest:
        raise FileSystemException("El archivo cambió o falta una vista previa vigente.")
    mode = stat.S_IMODE(path.stat().st_mode)
    temporary_path = None
    try:
        with NamedTemporaryFile(dir=path.parent, delete=False) as temporary:
            temporary_path = Path(temporary.name)
            temporary.write(replacement.encode("utf-8"))
        temporary_path.chmod(mode)
        current_path = CanonicalPathGuard.resolve_in_workspace(workspace, args["filepath"])
        if current_path.parts != path.parts or current_path.read_bytes() != original:
            raise FileSystemException("El archivo cambió durante la edición.")
        os.replace(temporary_path, path)
    finally:
        if temporary_path is not None:
            temporary_path.unlink(missing_ok=True)
    return "Éxito: Archivo guardado correctamente."


def clean_subprocess_env():
    allowed = ("PATH", "SYSTEMROOT", "WINDIR", "TEMP", "TMP", "TMPDIR", "LANG", "LC_ALL")
    env = {name: os.environ[name] for name in allowed if name in os.environ}
    path_entries = [entry for entry in env.get("PATH", "").split(os.pathsep) if Path(entry).is_absolute()]
    env["PATH"] = os.pathsep.join(path_entries)
    return env


def _run(argv, root, timeout):
    return subprocess.run(
        argv, cwd=root, env=clean_subprocess_env(), shell=False,
        capture_output=True, text=True, errors="replace", timeout=timeout,
    )


def _command_output(result):
    sections = [f"Exit code: {result.returncode}"]
    if result.stdout:
        sections.append(f"STDOUT:\n{result.stdout.rstrip()}")
    if result.stderr:
        sections.append(f"STDERR:\n{result.stderr.rstrip()}")
    return "\n".join(sections)


def _git_executable():
    search_path = clean_subprocess_env()["PATH"]
    # Search explicitly to exclude the working directory and Windows batch wrappers.
    for directory in filter(None, search_path.split(os.pathsep)):
        candidate = Path(directory) / ("git.exe" if os.name == "nt" else "git")
        if candidate.is_file() and os.access(candidate, os.X_OK):
            return str(candidate.resolve())
    raise FileSystemException("Git no está disponible en PATH.")


class RunCommandArgs(ToolArgs):
    executable: str = Field(description="Programa autorizado: python o git")
    args: list[str] = Field(description='Argumentos explícitos. Actualmente solo ["--version"].')
    timeout: int = Field(default=30, ge=1, le=60)


def run_command(args, workspace):
    if args["args"] != ["--version"] or args["executable"] not in {"python", "git"}:
        raise FileSystemException("Solo se permite consultar la versión de Python o Git.")
    executable = sys.executable if args["executable"] == "python" else _git_executable()
    root = CanonicalPathGuard.workspace_root(workspace)
    return _command_output(_run([executable, "--version"], root, args["timeout"]))


class RunTestsArgs(ToolArgs):
    test_path: str = Field(default="", description="Ruta relativa o etiqueta de prueba. Vacío ejecuta la suite.")
    timeout: int = Field(default=60, ge=1, le=600)


def run_tests(args, workspace):
    root = CanonicalPathGuard.workspace_root(workspace)
    manage = CanonicalPathGuard.resolve_in_workspace(workspace, "manage.py")
    label = args["test_path"]
    if label:
        if not re.fullmatch(r"[\w][\w./\\]*", label):
            raise FileSystemException("La etiqueta de prueba contiene caracteres u opciones inválidos.")
        candidate = CanonicalPathGuard.resolve_in_workspace(workspace, label)
        if manage.is_file() and re.fullmatch(r"\w+(?:\.\w+)*", label):
            CanonicalPathGuard.resolve_in_workspace(workspace, label.replace(".", "/"))
        elif not candidate.exists():
            raise FileSystemException("La ruta de prueba no existe.")
        else:
            label = str(candidate)
    argv = [sys.executable, str(manage), "test"] if manage.is_file() else [sys.executable, "-P", "-m", "pytest"]
    if label:
        argv.append(label)
    return _command_output(_run(argv, root, args["timeout"]))


def _git(workspace, *args):
    root = CanonicalPathGuard.workspace_root(workspace)
    # Restrict discovery to the registered repository, including Git worktrees.
    git_entry = CanonicalPathGuard.resolve_in_workspace(workspace, ".git")
    if git_entry != root / ".git" or not git_entry.exists():
        raise FileSystemException("El workspace debe ser la raíz del repositorio Git.")
    argv = [
        _git_executable(), f"--git-dir={git_entry}", f"--work-tree={root}",
        "-c", f"core.hooksPath={os.devnull}", "-c", "core.fsmonitor=false",
        "--literal-pathspecs", *args,
    ]
    return _run(argv, root, timeout=10)


def _git_file(workspace, value):
    root = CanonicalPathGuard.workspace_root(workspace)
    target = CanonicalPathGuard.resolve_in_workspace(workspace, value)
    relative = target.relative_to(root)
    if target.is_dir() or not relative.parts or relative.parts[0].casefold() == ".git":
        raise FileSystemException("Indica un archivo del repositorio.")
    if target != root / Path(value):
        raise FileSystemException("Indica la ruta canónica del archivo dentro del repositorio.")
    return relative.as_posix()


def git_status(args, workspace):
    result = _git(workspace, "status", "--short")
    if result.returncode:
        return _command_output(result)
    return result.stdout.strip() or "No hay cambios pendientes."


class GitCommitArgs(ToolArgs):
    files: str = Field(min_length=1, description="Ruta relativa de un archivo a confirmar")
    message: str = Field(min_length=1, description="Mensaje del commit")


def git_commit(args, workspace):
    target = _git_file(workspace, args["files"])
    result = _git(workspace, "add", "--", target)
    if result.returncode:
        return _command_output(result)
    result = _git(workspace, "commit", "--only", "-m", args["message"], "--", target)
    return _command_output(result) if result.returncode else f"Commit exitoso:\n{result.stdout.strip()}"


class GitRestoreArgs(ToolArgs):
    target: str = Field(min_length=1, description="Ruta relativa de un archivo a restaurar")


def git_restore(args, workspace):
    target = _git_file(workspace, args["target"])
    result = _git(workspace, "restore", "--", target)
    return _command_output(result) if result.returncode else "Archivo restaurado correctamente."


registry.register("list_dir", list_dir, ListDirArgs, "Lista un directorio del workspace.")
registry.register("read_file", read_file, ReadFileArgs, "Lee un archivo del workspace.")
registry.register("grep_search", grep_search, GrepSearchArgs, "Busca texto en el workspace.")
registry.register(
    "replace_file_content", replace_file_content, ReplaceContentArgs,
    "Propone reemplazar una coincidencia exacta en un archivo.", requires_approval=True, mutating=True,
)
registry.register(
    "run_command", run_command, RunCommandArgs,
    "Consulta la versión de un ejecutable autorizado con argumentos explícitos.", requires_approval=True,
)
registry.register(
    "run_tests", run_tests, RunTestsArgs, "Ejecuta las pruebas del workspace.", requires_approval=True, mutating=True,
)
registry.register(
    "git_status", git_status, ToolArgs, "Consulta los cambios del repositorio.", requires_approval=True,
)
registry.register(
    "git_commit", git_commit, GitCommitArgs, "Crea un commit para un archivo.", requires_approval=True, mutating=True,
)
registry.register(
    "git_restore", git_restore, GitRestoreArgs, "Restaura un archivo del repositorio.", requires_approval=True, mutating=True,
)
