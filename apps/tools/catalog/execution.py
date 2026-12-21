import os
from pathlib import Path
import re
import subprocess
import sys
from typing import Literal

from pydantic import Field

from apps.core.process_env import clean_subprocess_env
from apps.runtime.sandbox import run_tool as run_supervised
from apps.projects.services import CanonicalPathGuard, FileSystemException
from .common import ToolArgs


def _run(argv, root, timeout):
    # Árbol de procesos supervisado: un timeout o una cancelación terminan también a los nietos.
    # En una sesión Autonomous se ejecuta además con el aislamiento verificado del equipo.
    return run_supervised(argv, cwd=root, env=clean_subprocess_env(), shell=False, timeout=timeout)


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


def _git(workspace, *args, timeout=10):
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
    return _run(argv, root, timeout=timeout)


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


class InstallArgs(ToolArgs):
    wheels: list[str] = Field(min_length=1, max_length=10, description="Archivos .whl locales del workspace.")
    timeout: int = Field(default=120, ge=1, le=600)


class CheckArgs(ToolArgs):
    task: Literal["lint", "build"]
    filepath: str
    timeout: int = Field(default=60, ge=1, le=600)


def _project_python(workspace):
    root = CanonicalPathGuard.workspace_root(workspace)
    for folder in (".venv", "venv"):
        config = CanonicalPathGuard.resolve_in_workspace(workspace, f"{folder}/pyvenv.cfg")
        if not config.is_file():
            continue
        relative = Path(folder) / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
        interpreter = CanonicalPathGuard.resolve_in_workspace(workspace, str(relative))
        if interpreter == root / relative and interpreter.is_file():
            return str(interpreter)
    raise FileSystemException("Se requiere un entorno virtual local con un intérprete dentro del workspace.")


def install_dependencies(args, workspace):
    wheels = []
    for relative in args["wheels"]:
        wheel = CanonicalPathGuard.resolve_in_workspace(workspace, relative)
        if not wheel.is_file() or wheel.suffix.lower() != ".whl":
            raise FileSystemException("Indica paquetes .whl locales existentes.")
        wheels.append(str(wheel))
    argv = [_project_python(workspace), "-I", "-m", "pip", "--isolated", "--disable-pip-version-check",
            "--no-input", "--no-cache-dir", "install", "--no-index", "--no-deps", "--only-binary=:all:", *wheels]
    return _command_output(_run(argv, CanonicalPathGuard.workspace_root(workspace), args["timeout"]))


def run_linter_or_build(args, workspace):
    path = CanonicalPathGuard.resolve_in_workspace(workspace, args["filepath"])
    if not path.is_file() or path.suffix not in {".py", ".pyi"}:
        raise FileSystemException("Indica un archivo Python del proyecto.")
    command = ["ruff", "check", "--no-cache", "--no-fix", "--"] if args["task"] == "lint" else ["py_compile"]
    argv = [_project_python(workspace), "-I", "-m", *command, str(path)]
    return _command_output(_run(argv, CanonicalPathGuard.workspace_root(workspace), args["timeout"]))
