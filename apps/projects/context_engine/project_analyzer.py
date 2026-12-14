"""Analizador determinista de proyectos y contrato `WorkspaceProfile` (`KC-06-T01`).

Inspecciona los archivos admitidos por `WorkspaceScanner` (sin importar ni ejecutar jamás
código del repositorio) para identificar lenguajes, frameworks, gestores de paquetes,
runners de pruebas, linters/formatters, convenciones de estilo, puntos de entrada y
archivos de instrucciones agénticas (`AGENTS.md`, `SKILL.md`, `CLAUDE.md`, `GEMINI.md`).
"""

from __future__ import annotations

from collections import defaultdict
import configparser
from datetime import datetime, timezone
import json
from pathlib import Path
import re
import tomllib
from typing import TYPE_CHECKING, Literal

from pydantic import BaseModel, ConfigDict, Field

from apps.projects.services import CanonicalPathGuard, FileSystemException

from .scanner import MAX_INDEX_FILE_BYTES, MAX_SCAN_FILES, ScanResult, WorkspaceScanner

if TYPE_CHECKING:
    from apps.projects.models import Workspace

_MAX_MANIFEST_BYTES = 256 * 1024
_REQ_NAME_RE = re.compile(r"^\s*([A-Za-z0-9][A-Za-z0-9._-]*)")

# Lenguajes de programación/código para elegir `primary_language` antes que formatos de datos/documentos.
_CODE_LANGUAGES = frozenset({
    "Python", "TypeScript", "JavaScript", "Rust", "Go", "Java", "Kotlin", "C", "C++",
    "C#", "PHP", "Ruby", "Swift", "Scala", "Dart", "Elixir", "Lua", "R", "Vue", "Svelte",
    "Astro", "HTML", "CSS", "SCSS", "SQL", "Shell", "PowerShell",
})

_PYTHON_FRAMEWORKS: tuple[tuple[str, str], ...] = (
    ("django", "Django"),
    ("fastapi", "FastAPI"),
    ("flask", "Flask"),
    ("starlette", "Starlette"),
    ("tornado", "Tornado"),
    ("celery", "Celery"),
    ("sqlalchemy", "SQLAlchemy"),
    ("pydantic", "Pydantic"),
    ("pywebview", "pywebview"),
    ("streamlit", "Streamlit"),
    ("gradio", "Gradio"),
)

_JS_FRAMEWORKS: tuple[tuple[str, str], ...] = (
    ("next", "Next.js"),
    ("nuxt", "Nuxt"),
    ("react", "React"),
    ("vue", "Vue"),
    ("svelte", "Svelte"),
    ("@angular/core", "Angular"),
    ("astro", "Astro"),
    ("vite", "Vite"),
    ("express", "Express"),
    ("fastify", "Fastify"),
    ("@nestjs/core", "NestJS"),
    ("hono", "Hono"),
    ("tailwindcss", "Tailwind CSS"),
    ("electron", "Electron"),
    ("@tauri-apps/api", "Tauri"),
)

_RUST_FRAMEWORKS: tuple[tuple[str, str], ...] = (
    ("actix-web", "Actix"),
    ("axum", "Axum"),
    ("tokio", "Tokio"),
    ("rocket", "Rocket"),
    ("tauri", "Tauri"),
)

_GO_FRAMEWORKS: tuple[tuple[str, str], ...] = (
    ("github.com/gin-gonic/gin", "Gin"),
    ("github.com/gofiber/fiber", "Fiber"),
    ("github.com/labstack/echo", "Echo"),
    ("github.com/go-chi/chi", "Chi"),
)

_KNOWN_ENTRYPOINTS = (
    "manage.py",
    "kroncode_app.py",
    "config/asgi.py",
    "config/wsgi.py",
    "config/urls.py",
    "main.py",
    "app.py",
    "asgi.py",
    "wsgi.py",
    "src/main.py",
    "src/app.py",
    "src/main.ts",
    "src/main.tsx",
    "src/index.ts",
    "src/index.tsx",
    "src/main.js",
    "src/index.js",
    "src/main.rs",
    "src/lib.rs",
    "main.go",
    "artisan",
    "Dockerfile",
    "docker-compose.yml",
    "docker-compose.yaml",
    "compose.yml",
    "compose.yaml",
)

_INSTRUCTION_FILENAMES = frozenset({
    "agents.md",
    "claude.md",
    "gemini.md",
    "skill.md",
    ".cursorrules",
    ".windsurfrules",
    ".clinerules",
    "copilot-instructions.md",
})


class LanguageStat(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str
    files: int = Field(ge=1)
    bytes: int = Field(ge=0)
    percentage: float = Field(ge=0.0, le=100.0)


class CodeConventions(BaseModel):
    model_config = ConfigDict(extra="forbid")

    indent_style: Literal["space", "tab"] | None = None
    indent_size: int | None = Field(default=None, ge=1, le=16)
    line_length: int | None = Field(default=None, ge=40, le=500)


class PrivacyBlockedItem(BaseModel):
    model_config = ConfigDict(extra="forbid")

    path: str
    rule_id: str
    reason: str


class PrivacyReport(BaseModel):
    model_config = ConfigDict(extra="forbid")

    indexed_files: int = Field(ge=0)
    ignored_by_rules: int = Field(ge=0)
    blocked_by_privacy: int = Field(ge=0)
    skipped_binary_or_large: int = Field(ge=0)
    truncated: bool = False
    blocked_entries: list[PrivacyBlockedItem] = Field(default_factory=list)


class WorkspaceProfile(BaseModel):
    model_config = ConfigDict(extra="forbid")

    schema_version: int = 1
    analyzed_at: str
    primary_language: str | None = None
    languages: list[LanguageStat] = Field(default_factory=list)
    frameworks: list[str] = Field(default_factory=list)
    package_managers: list[str] = Field(default_factory=list)
    test_runners: list[str] = Field(default_factory=list)
    linters: list[str] = Field(default_factory=list)
    entrypoints: list[str] = Field(default_factory=list)
    instruction_files: list[str] = Field(default_factory=list)
    ignore_files: list[str] = Field(default_factory=list)
    conventions: CodeConventions = Field(default_factory=CodeConventions)
    privacy: PrivacyReport


def _normalize_py_pkg(raw: str) -> str:
    match = _REQ_NAME_RE.match(raw)
    if not match:
        return ""
    return re.sub(r"[-_.]+", "-", match.group(1)).casefold()


def _read_manifest_text(root: Path, rel_path: str) -> str | None:
    try:
        target = CanonicalPathGuard._resolve_within(root, Path(rel_path), allow_secrets=False)
        if not target.is_file() or target.stat().st_size > _MAX_MANIFEST_BYTES:
            return None
        return target.read_text(encoding="utf-8", errors="replace")
    except (FileSystemException, OSError):
        return None


def _extract_pyproject_deps(data: dict) -> set[str]:
    deps: set[str] = set()
    project = data.get("project")
    if isinstance(project, dict):
        for item in project.get("dependencies") or ():
            if isinstance(item, str) and _normalize_py_pkg(item):
                deps.add(_normalize_py_pkg(item))
        opt = project.get("optional-dependencies")
        if isinstance(opt, dict):
            for group_items in opt.values():
                if isinstance(group_items, list):
                    for item in group_items:
                        if isinstance(item, str) and _normalize_py_pkg(item):
                            deps.add(_normalize_py_pkg(item))

    dep_groups = data.get("dependency-groups")
    if isinstance(dep_groups, dict):
        for group_items in dep_groups.values():
            if isinstance(group_items, list):
                for item in group_items:
                    if isinstance(item, str) and _normalize_py_pkg(item):
                        deps.add(_normalize_py_pkg(item))

    poetry = (data.get("tool") or {}).get("poetry")
    if isinstance(poetry, dict):
        for section in (poetry.get("dependencies"), poetry.get("dev-dependencies")):
            if isinstance(section, dict):
                deps.update(_normalize_py_pkg(k) for k in section if k.casefold() != "python")
        groups = poetry.get("group")
        if isinstance(groups, dict):
            for grp in groups.values():
                if isinstance(grp, dict) and isinstance(grp.get("dependencies"), dict):
                    deps.update(_normalize_py_pkg(k) for k in grp["dependencies"])
    deps.discard("")
    return deps


def _parse_requirements_txt(content: str) -> set[str]:
    deps: set[str] = set()
    for raw_line in content.splitlines():
        line = raw_line.strip()
        if not line or line.startswith(("#", "-", "http://", "https://", "git+")):
            continue
        pkg = _normalize_py_pkg(line)
        if pkg:
            deps.add(pkg)
    return deps


def _parse_editorconfig(content: str) -> tuple[Literal["space", "tab"] | None, int | None, int | None]:
    parser = configparser.ConfigParser(interpolation=None)
    try:
        parser.read_string("[__root__]\n" + content)
    except configparser.Error:
        return None, None, None

    indent_style: Literal["space", "tab"] | None = None
    indent_size: int | None = None
    line_length: int | None = None
    for section in parser.sections():
        if section == "__root__":
            continue
        sec = parser[section]
        style = (sec.get("indent_style") or "").strip().casefold()
        if style in {"space", "tab"} and indent_style is None:
            indent_style = "space" if style == "space" else "tab"
        size_raw = (sec.get("indent_size") or "").strip()
        if size_raw.isdigit() and indent_size is None:
            val = int(size_raw)
            if 1 <= val <= 16:
                indent_size = val
        len_raw = (sec.get("max_line_length") or "").strip()
        if len_raw.isdigit() and line_length is None:
            val = int(len_raw)
            if 40 <= val <= 500:
                line_length = val
    return indent_style, indent_size, line_length


def _is_instruction_file(rel_path: str) -> bool:
    p = Path(rel_path)
    lowered_name = p.name.casefold()
    if lowered_name in _INSTRUCTION_FILENAMES:
        return True
    parts_lower = tuple(part.casefold() for part in p.parts)
    if len(parts_lower) >= 2 and parts_lower[0] == "skills" and lowered_name.endswith(".md") and lowered_name != "readme.md":
        return True
    return False


def build_profile_from_scan(root: Path, scan: ScanResult) -> WorkspaceProfile:
    """Construye `WorkspaceProfile` de forma puramente determinista a partir de `ScanResult`."""
    lang_files: dict[str, int] = defaultdict(int)
    lang_bytes: dict[str, int] = defaultdict(int)
    all_paths = [item.rel_path for item in scan.files]
    path_set_lower = {rel.casefold(): rel for rel in all_paths}

    for item in scan.files:
        if item.language and not any(
            seg in {"vendor", "third_party", "third-party"} for seg in Path(item.rel_path).parts[:-1]
        ):
            lang_files[item.language] += 1
            lang_bytes[item.language] += max(1, item.size_bytes)

    total_weight = sum(lang_bytes.values())
    language_stats: list[LanguageStat] = []
    for lang_name, count in sorted(
        lang_files.items(),
        key=lambda kv: (-lang_bytes[kv[0]], -kv[1], kv[0]),
    ):
        pct = round((lang_bytes[lang_name] / total_weight) * 100.0, 1) if total_weight else 0.0
        language_stats.append(
            LanguageStat(name=lang_name, files=count, bytes=lang_bytes[lang_name], percentage=pct)
        )

    code_candidates = [stat for stat in language_stats if stat.name in _CODE_LANGUAGES]
    primary_language = (
        code_candidates[0].name
        if code_candidates
        else (language_stats[0].name if language_stats else None)
    )

    frameworks: set[str] = set()
    package_managers: set[str] = set()
    test_runners: set[str] = set()
    linters: set[str] = set()
    entrypoints: list[str] = []
    instruction_files: list[str] = []

    indent_style: Literal["space", "tab"] | None = None
    indent_size: int | None = None
    line_length: int | None = None

    py_deps: set[str] = set()
    js_deps: set[str] = set()
    rust_deps: set[str] = set()
    go_text_chunks: list[str] = []

    has_py_tests = False
    has_go_tests = False
    has_playwright_script = False

    for known in _KNOWN_ENTRYPOINTS:
        actual = path_set_lower.get(known.casefold())
        if actual and actual not in entrypoints:
            entrypoints.append(actual)

    for rel in all_paths:
        p = Path(rel)
        name_lower = p.name.casefold()
        rel_lower = rel.casefold()

        if _is_instruction_file(rel):
            instruction_files.append(rel)

        # Puntos de entrada anidados y señales estructurales por nombre.
        if name_lower == "manage.py":
            frameworks.add("Django")
            test_runners.add("django-test")
            if rel not in entrypoints:
                entrypoints.append(rel)
        elif name_lower == "artisan":
            frameworks.add("Laravel")
            if rel not in entrypoints:
                entrypoints.append(rel)
        elif (name_lower.startswith("test_") or name_lower.endswith("_test.py") or name_lower == "tests.py") and name_lower.endswith(".py"):
            has_py_tests = True
        elif name_lower.endswith("_test.go"):
            has_go_tests = True
        elif rel_lower.startswith("tests/browser/") and name_lower.endswith((".mjs", ".js", ".ts")):
            content = _read_manifest_text(root, rel) or ""
            if "playwright" in content:
                has_playwright_script = True

        # Lockfiles y archivos de herramientas.
        if name_lower == "uv.lock":
            package_managers.add("uv")
        elif name_lower == "poetry.lock":
            package_managers.add("poetry")
        elif name_lower in {"pipfile", "pipfile.lock"}:
            package_managers.add("pipenv")
        elif name_lower == "pnpm-lock.yaml":
            package_managers.add("pnpm")
        elif name_lower == "yarn.lock":
            package_managers.add("yarn")
        elif name_lower in {"bun.lockb", "bun.lock"}:
            package_managers.add("bun")
        elif name_lower == "package-lock.json":
            package_managers.add("npm")
        elif name_lower in {"pytest.ini", "conftest.py"}:
            test_runners.add("pytest")
        elif name_lower.startswith("vitest.config."):
            test_runners.add("vitest")
        elif name_lower.startswith("jest.config."):
            test_runners.add("jest")
        elif name_lower.startswith("playwright.config."):
            test_runners.add("playwright")
        elif name_lower.startswith("cypress.config."):
            test_runners.add("cypress")
        elif name_lower in {"ruff.toml", ".ruff.toml"}:
            linters.add("ruff")
        elif name_lower == ".flake8":
            linters.add("flake8")
        elif name_lower in {"mypy.ini", ".mypy.ini"}:
            linters.add("mypy")
        elif name_lower == "pyrightconfig.json":
            linters.add("pyright")
        elif name_lower.startswith((".eslintrc", "eslint.config.")):
            linters.add("eslint")
        elif name_lower.startswith((".prettierrc", "prettier.config.")):
            linters.add("prettier")
        elif name_lower in {"biome.json", "biome.jsonc"}:
            linters.add("biome")
        elif name_lower in {"rustfmt.toml", ".rustfmt.toml"}:
            linters.add("rustfmt")
        elif name_lower in {"clippy.toml", ".clippy.toml"}:
            linters.add("clippy")
        elif name_lower in {".golangci.yml", ".golangci.yaml", ".golangci.toml"}:
            linters.add("golangci-lint")
        elif name_lower == "tsconfig.json":
            linters.add("tsc")
        elif name_lower.startswith("vite.config."):
            frameworks.add("Vite")
        elif name_lower.startswith("next.config."):
            frameworks.add("Next.js")
        elif name_lower.startswith("nuxt.config."):
            frameworks.add("Nuxt")
        elif name_lower.startswith("astro.config."):
            frameworks.add("Astro")
        elif name_lower.startswith("svelte.config."):
            frameworks.add("Svelte")
        elif name_lower == "angular.json":
            frameworks.add("Angular")
        elif name_lower == ".editorconfig":
            linters.add("editorconfig")
            ec_text = _read_manifest_text(root, rel)
            if ec_text:
                ec_style, ec_size, ec_len = _parse_editorconfig(ec_text)
                indent_style = indent_style or ec_style
                indent_size = indent_size or ec_size
                line_length = line_length or ec_len

        # Manifiestos estructurados.
        if name_lower == "pyproject.toml":
            package_managers.add("pip")
            text = _read_manifest_text(root, rel)
            if text:
                try:
                    toml_data = tomllib.loads(text)
                except tomllib.TOMLDecodeError:
                    toml_data = {}
                py_deps.update(_extract_pyproject_deps(toml_data))
                tools = toml_data.get("tool")
                if isinstance(tools, dict):
                    if "uv" in tools:
                        package_managers.add("uv")
                    if "poetry" in tools:
                        package_managers.add("poetry")
                    for tool_key, linter_name in (
                        ("ruff", "ruff"),
                        ("black", "black"),
                        ("mypy", "mypy"),
                        ("pyright", "pyright"),
                        ("isort", "isort"),
                        ("flake8", "flake8"),
                    ):
                        if tool_key in tools:
                            linters.add(linter_name)
                    if "pytest" in tools:
                        test_runners.add("pytest")
                    for cfg_name in ("ruff", "black"):
                        cfg = tools.get(cfg_name)
                        if isinstance(cfg, dict) and isinstance(cfg.get("line-length"), int) and line_length is None:
                            val = cfg["line-length"]
                            if 40 <= val <= 500:
                                line_length = val

        elif (name_lower == "requirements.txt" or (name_lower.startswith("requirements") and name_lower.endswith(".txt"))):
            package_managers.add("pip")
            text = _read_manifest_text(root, rel)
            if text:
                py_deps.update(_parse_requirements_txt(text))

        elif name_lower == "package.json":
            text = _read_manifest_text(root, rel)
            if text:
                try:
                    pkg_json = json.loads(text)
                except ValueError:
                    pkg_json = {}
                if isinstance(pkg_json, dict):
                    for sec_name in ("dependencies", "devDependencies", "peerDependencies"):
                        sec = pkg_json.get(sec_name)
                        if isinstance(sec, dict):
                            js_deps.update(k.casefold() for k in sec)
                    pm_field = str(pkg_json.get("packageManager") or "").casefold()
                    for pm in ("pnpm", "yarn", "bun", "npm"):
                        if pm_field.startswith(pm + "@"):
                            package_managers.add(pm)
                    if not any(pm in package_managers for pm in ("pnpm", "yarn", "bun")):
                        package_managers.add("npm")

        elif name_lower == "cargo.toml":
            package_managers.add("cargo")
            test_runners.add("cargo-test")
            text = _read_manifest_text(root, rel)
            if text:
                try:
                    cargo_data = tomllib.loads(text)
                except tomllib.TOMLDecodeError:
                    cargo_data = {}
                for sec_name in ("dependencies", "dev-dependencies"):
                    sec = cargo_data.get(sec_name)
                    if isinstance(sec, dict):
                        rust_deps.update(k.casefold() for k in sec)
                ws_deps = (cargo_data.get("workspace") or {}).get("dependencies")
                if isinstance(ws_deps, dict):
                    rust_deps.update(k.casefold() for k in ws_deps)

        elif name_lower == "go.mod":
            package_managers.add("go")
            text = _read_manifest_text(root, rel)
            if text:
                go_text_chunks.append(text)

        elif name_lower == "composer.json":
            package_managers.add("composer")
            text = _read_manifest_text(root, rel)
            if text:
                if "laravel/framework" in text.casefold():
                    frameworks.add("Laravel")
                if "symfony/" in text.casefold():
                    frameworks.add("Symfony")
                if "phpunit/phpunit" in text.casefold():
                    test_runners.add("phpunit")

        elif name_lower == "pom.xml":
            package_managers.add("maven")
            text = _read_manifest_text(root, rel)
            if text and "spring-boot" in text.casefold():
                frameworks.add("Spring Boot")

        elif name_lower in {"build.gradle", "build.gradle.kts"}:
            package_managers.add("gradle")
            text = _read_manifest_text(root, rel)
            if text and "org.springframework.boot" in text.casefold():
                frameworks.add("Spring Boot")

    # Mapeo de dependencias recolectadas a frameworks, runners y linters.
    for dep_key, fw_name in _PYTHON_FRAMEWORKS:
        if dep_key in py_deps:
            frameworks.add(fw_name)
    for runner_dep, runner_label in (("pytest", "pytest"), ("playwright", "playwright")):
        if runner_dep in py_deps:
            test_runners.add(runner_label)
    for lint_dep in ("ruff", "black", "flake8", "mypy", "pyright", "isort"):
        if lint_dep in py_deps:
            linters.add(lint_dep)
    if has_py_tests and "pytest" not in test_runners and "django-test" not in test_runners:
        test_runners.add("unittest")

    for dep_key, fw_name in _JS_FRAMEWORKS:
        if dep_key in js_deps:
            frameworks.add(fw_name)
    for js_runner, label in (
        ("vitest", "vitest"),
        ("jest", "jest"),
        ("@playwright/test", "playwright"),
        ("playwright", "playwright"),
        ("cypress", "cypress"),
    ):
        if js_runner in js_deps:
            test_runners.add(label)
    if has_playwright_script:
        test_runners.add("playwright")
    for js_linter, label in (
        ("eslint", "eslint"),
        ("prettier", "prettier"),
        ("@biomejs/biome", "biome"),
        ("stylelint", "stylelint"),
        ("typescript", "tsc"),
    ):
        if js_linter in js_deps:
            linters.add(label)

    for dep_key, fw_name in _RUST_FRAMEWORKS:
        if dep_key in rust_deps:
            frameworks.add(fw_name)

    if go_text_chunks:
        combined_go = "\n".join(go_text_chunks)
        for mod_key, fw_name in _GO_FRAMEWORKS:
            if mod_key in combined_go:
                frameworks.add(fw_name)
        if has_go_tests:
            test_runners.add("go-test")

    # Convenciones por defecto inferibles cuando no hay `.editorconfig`.
    if indent_style is None and primary_language == "Python":
        indent_style = "space"
        indent_size = indent_size or 4
    elif indent_style is None and primary_language == "Go":
        indent_style = "tab"

    blocked_entries = [
        PrivacyBlockedItem(path=item.rel_path, rule_id=item.rule_id, reason=item.reason)
        for item in scan.excluded_privacy[:200]
    ]

    return WorkspaceProfile(
        analyzed_at=datetime.now(timezone.utc).isoformat(),
        primary_language=primary_language,
        languages=language_stats,
        frameworks=sorted(frameworks, key=str.casefold),
        package_managers=sorted(package_managers, key=str.casefold),
        test_runners=sorted(test_runners, key=str.casefold),
        linters=sorted(linters, key=str.casefold),
        entrypoints=entrypoints,
        instruction_files=sorted(instruction_files, key=str.casefold),
        ignore_files=scan.ignore_files,
        conventions=CodeConventions(
            indent_style=indent_style,
            indent_size=indent_size,
            line_length=line_length,
        ),
        privacy=PrivacyReport(
            indexed_files=scan.stats.indexed_files,
            ignored_by_rules=scan.stats.ignored_by_rules,
            blocked_by_privacy=scan.stats.blocked_by_privacy,
            skipped_binary_or_large=scan.stats.skipped_binary_or_large,
            truncated=scan.stats.truncated,
            blocked_entries=blocked_entries,
        ),
    )


def analyze_workspace(
    workspace: "Workspace",
    *,
    persist: bool = True,
    max_file_bytes: int = MAX_INDEX_FILE_BYTES,
    max_files: int = MAX_SCAN_FILES,
) -> tuple[WorkspaceProfile, ScanResult]:
    """Escanea el workspace, construye su `WorkspaceProfile` y lo persiste opcionalmente en `Workspace.profile`."""
    root = CanonicalPathGuard.workspace_root(workspace)
    scanner = WorkspaceScanner(
        workspace,
        max_file_bytes=max_file_bytes,
        max_files=max_files,
        inspect_content_privacy=True,
    )
    scan_result = scanner.scan()
    profile = build_profile_from_scan(root, scan_result)

    if persist and getattr(workspace, "pk", None) is not None:
        from apps.projects.models import Workspace as WorkspaceModel

        payload = profile.model_dump()
        WorkspaceModel.objects.filter(pk=workspace.pk).update(profile=payload)
        workspace.profile = payload

    return profile, scan_result
