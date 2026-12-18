"""Registro y reexportaciones compatibles del catálogo de herramientas."""
import subprocess  # Compatibilidad con instrumentación de los subprocesos.

from .catalog.common import ToolArgs
from .catalog.code_intel import (
    GlobArgs, SourceArgs, SymbolArgs, get_diagnostics, get_file_outline, glob_files, search_symbols,
)
from .catalog.execution import (
    CheckArgs, InstallArgs, install_dependencies, run_linter_or_build,
    GitCommitArgs, GitRestoreArgs, RunCommandArgs, RunTestsArgs,
    _git_executable, git_commit, git_restore, git_status, run_command, run_tests,
)
from .catalog.filesystem import (
    ApplyPatchArgs, CreateFileArgs, FileChangeArgs, apply_patch, create_file, delete_file,
    GrepSearchArgs, ListDirArgs, ReadFileArgs, ReplaceContentArgs, grep_search, list_dir,
    preview_replacement, read_file, replace_file_content,
)
from .catalog.planning import PlanArgs, write_plan
from .permissions import RiskLevel
from .registry import registry


registry.register("write_plan", write_plan, PlanArgs, "Guarda el objetivo y los pasos de la sesión.", risk_level=RiskLevel.R1)
registry.register("list_dir", list_dir, ListDirArgs, "Lista un directorio del workspace.", risk_level=RiskLevel.R0)
registry.register("read_file", read_file, ReadFileArgs, "Lee un archivo del workspace.", risk_level=RiskLevel.R0)
registry.register("grep_search", grep_search, GrepSearchArgs, "Busca texto en el workspace.", risk_level=RiskLevel.R0)
registry.register(
    "replace_file_content", replace_file_content, ReplaceContentArgs,
    "Propone reemplazar una coincidencia exacta en un archivo.", risk_level=RiskLevel.R2, mutating=True, file_change=True,
)
registry.register(
    "run_command", run_command, RunCommandArgs,
    "Consulta la versión de un ejecutable autorizado con argumentos explícitos.", risk_level=RiskLevel.R4,
)
registry.register(
    "run_tests", run_tests, RunTestsArgs, "Ejecuta las pruebas del workspace.", risk_level=RiskLevel.R3, mutating=True,
)
registry.register(
    "git_status", git_status, ToolArgs, "Consulta los cambios del repositorio.", risk_level=RiskLevel.R4,
)
registry.register(
    "git_commit", git_commit, GitCommitArgs, "Crea un commit para un archivo.", risk_level=RiskLevel.R4, mutating=True,
)
registry.register(
    "git_restore", git_restore, GitRestoreArgs, "Restaura un archivo del repositorio.", risk_level=RiskLevel.R4, mutating=True,
)
registry.register("glob_files", glob_files, GlobArgs, "Busca rutas con patrones como **/*.py.", risk_level=RiskLevel.R0)
registry.register("search_symbols", search_symbols, SymbolArgs, "Busca símbolos del índice AST.", risk_level=RiskLevel.R0)
registry.register("get_file_outline", get_file_outline, SourceArgs, "Lista símbolos y líneas del archivo.", risk_level=RiskLevel.R0)
registry.register("get_diagnostics", get_diagnostics, SourceArgs, "Comprueba sintaxis Python o JSON.", risk_level=RiskLevel.R0)
registry.register(
    "create_file", create_file, CreateFileArgs, "Crea un archivo de texto sin sobrescribir.",
    risk_level=RiskLevel.R2, mutating=True, file_change=True,
)
registry.register(
    "apply_patch", apply_patch, ApplyPatchArgs, "Sustituye bloques de líneas completos del archivo original.",
    risk_level=RiskLevel.R2, mutating=True, file_change=True,
)
registry.register(
    "delete_file", delete_file, FileChangeArgs, "Elimina un único archivo de texto.",
    risk_level=RiskLevel.R4, mutating=True, file_change=True,
)
registry.register(
    "install_dependencies", install_dependencies, InstallArgs, "Instala wheels locales en el entorno del proyecto.",
    risk_level=RiskLevel.R4, mutating=True,
)
registry.register(
    "run_linter_or_build", run_linter_or_build, CheckArgs, "Ejecuta Ruff o py_compile en el entorno del proyecto.",
    risk_level=RiskLevel.R3, mutating=True,
)
