"""Escáner multicapa de workspaces y filtro inmutable `PrivacyGuard` (`KC-06-T01`).

Capas de protección antes de admitir un archivo al `Context Engine`:
1. Seguridad canónica (`CanonicalPathGuard`): sin junctions, sin symlinks a carpetas y
   sin escape fuera del workspace; exclusión de `.git` y carpetas de artefactos.
2. `PrivacyGuard` por ruta/nombre (inmutable: prevalece incluso sobre `!negaciones`
   en `.gitignore` o `.kronignore`).
3. Reglas jerárquicas `.gitignore` + `.kronignore` evaluadas con `pathspec.GitIgnoreSpec`
   desde el subdirectorio más profundo hacia la raíz.
4. Filtro de binarios, límite de tamaño (`MAX_INDEX_FILE_BYTES`) y `PrivacyGuard` por
   contenido (patrones de credenciales conocidas y secretos asignados de alta entropía).
"""

from __future__ import annotations

from collections import Counter, deque
from dataclasses import dataclass, field
import fnmatch
import math
import os
from pathlib import Path
import re
from typing import TYPE_CHECKING

import pathspec

from apps.projects import files
from apps.projects.services import CanonicalPathGuard, FileSystemException

if TYPE_CHECKING:
    from apps.projects.models import Workspace

MAX_INDEX_FILE_BYTES = 2 * 1024 * 1024  # 2 MB por defecto según `context_engine.md`
MAX_SCAN_FILES = 20_000
_MAX_IGNORE_FILE_BYTES = 256 * 1024
_ENTROPY_THRESHOLD = 3.6
_MIN_SECRET_LENGTH = 20

# Carpetas de dependencias, cachés y compilaciones excluidas de la indexación automática.
ALWAYS_EXCLUDED_DIRS = frozenset({
    ".git",
    "__pycache__",
    "node_modules",
    "venv",
    ".venv",
    "env",
    ".tox",
    ".nox",
    ".mypy_cache",
    ".pytest_cache",
    ".ruff_cache",
    ".next",
    ".nuxt",
    ".svelte-kit",
    ".turbo",
    ".parcel-cache",
    ".gradle",
    ".idea",
})

_PUBLIC_DOTENV_NAMES = frozenset({
    ".env.example",
    ".env.sample",
    ".env.template",
    ".env.dist",
    ".env.defaults",
})

_SENSITIVE_DIRS = frozenset({".ssh", ".gnupg", ".aws", ".kube"})

_PRIVATE_KEY_EXTENSIONS = (
    ".pem", ".key", ".pfx", ".p12", ".jks", ".keystore", ".kdbx", ".ovpn", ".der", ".p8",
)
_PRIVATE_KEY_PREFIXES = ("id_rsa", "id_dsa", "id_ecdsa", "id_ed25519")

_SQLITE_EXTENSIONS = (
    ".sqlite", ".sqlite3", ".sqlite3-wal", ".sqlite3-shm", ".sqlite3-journal",
    ".db", ".db-wal", ".db-shm", ".db-journal", ".mdb",
)

_CREDENTIAL_EXACT_NAMES = frozenset({
    ".npmrc",
    ".pypirc",
    ".netrc",
    "_netrc",
    ".pgpass",
    ".my.cnf",
    ".htpasswd",
    "kubeconfig",
    "credentials",
    "credentials.json",
    "vault.json",
    "secrets.json",
    "secrets.yaml",
    "secrets.yml",
    "secrets.toml",
    "secrets.ini",
    "secrets.xml",
    "secrets.env",
})

_CREDENTIAL_GLOBS = (
    "client_secret*.json",
    "service-account*.json",
    "service_account*.json",
    "*firebase-adminsdk*.json",
)

_CONTENT_SECRET_RULES: tuple[tuple[str, str, re.Pattern[str]], ...] = (
    (
        "secret_pattern:private_key_block",
        "Contiene un bloque PEM de clave privada.",
        re.compile(r"-----BEGIN (?:[A-Z0-9]+ )*PRIVATE KEY-----"),
    ),
    (
        "secret_pattern:aws_access_key",
        "Contiene un identificador de clave de acceso AWS.",
        re.compile(r"\b(?:AKIA|ASIA)[0-9A-Z]{16}\b"),
    ),
    (
        "secret_pattern:api_key_sk",
        "Contiene una clave de API con prefijo sk-.",
        re.compile(r"\bsk-(?:proj-|ant-|live-|test-)?[0-9A-Za-z_-]{20,}\b"),
    ),
    (
        "secret_pattern:github_token",
        "Contiene un token personal de GitHub.",
        re.compile(r"\b(?:gh[pousr]_[0-9A-Za-z]{36,}|github_pat_[0-9A-Za-z_]{22,})\b"),
    ),
    (
        "secret_pattern:google_api_key",
        "Contiene una clave de API de Google.",
        re.compile(r"\bAIza[0-9A-Za-z_-]{35}\b"),
    ),
    (
        "secret_pattern:huggingface_token",
        "Contiene un token de Hugging Face.",
        re.compile(r"\bhf_[0-9A-Za-z]{24,}\b"),
    ),
    (
        "secret_pattern:slack_token",
        "Contiene un token de Slack.",
        re.compile(r"\bxox[baprs]-[0-9A-Za-z-]{20,}\b"),
    ),
    (
        "secret_pattern:gitlab_token",
        "Contiene un token personal de GitLab.",
        re.compile(r"\bglpat-[0-9A-Za-z_-]{20,}\b"),
    ),
    (
        "secret_pattern:stripe_live_key",
        "Contiene una clave activa de Stripe.",
        re.compile(r"\b(?:rk|pk)_live_[0-9A-Za-z]{20,}\b"),
    ),
)

_CREDENTIAL_URL_RE = re.compile(
    r"\b[a-z][a-z0-9+.-]*://([^/\s:@<>\"']{1,64}):([^/\s@<>\"']{6,128})@[A-Za-z0-9.-]+",
    re.IGNORECASE,
)

_HIGH_ENTROPY_QUOTED_RE = re.compile(
    r"""(?<![A-Za-z0-9_])["']?(?:[A-Za-z0-9_]*_)?"""
    r"""(?:api_?key|secret|secret_?key|private_?key|access_?token|auth_?token|refresh_?token|"""
    r"""client_?secret|signing_?key|encryption_?key|db_?password|database_?password|passwd|password)"""
    r"""(?:_[A-Za-z0-9_]+)?["']?\s*[:=]\s*["']([^"'\r\n]{20,256})["']""",
    re.IGNORECASE,
)

_HIGH_ENTROPY_ENV_RE = re.compile(
    r"""^\s*(?:export\s+)?[A-Z0-9_]*"""
    r"""(?:API_?KEY|SECRET|TOKEN|PASSWORD|PASSWD|PRIVATE_?KEY)[A-Z0-9_]*"""
    r"""\s*=\s*([^\s#'"\r\n]{20,256})\s*$""",
    re.MULTILINE,
)

_PLACEHOLDER_MARKERS = (
    "example", "changeme", "change_me", "placeholder", "your_", "your-", "dummy",
    "sample", "redact", "test_key", "test_secret", "fake_", "mock_", "xxxx", "000000",
    "12345678", "<", ">", "${", "{{", "os.environ", "getenv(", "process.env",
)

# Mapa determinista de lenguajes por nombre exacto y por extensión.
_EXACT_LANGUAGE_NAMES: dict[str, str] = {
    "dockerfile": "Dockerfile",
    "containerfile": "Dockerfile",
    "makefile": "Makefile",
    "gnumakefile": "Makefile",
    "cmakelists.txt": "CMake",
    "justfile": "Just",
}

_EXTENSION_LANGUAGES: dict[str, str] = {
    ".py": "Python",
    ".pyi": "Python",
    ".pyw": "Python",
    ".js": "JavaScript",
    ".mjs": "JavaScript",
    ".cjs": "JavaScript",
    ".jsx": "JavaScript",
    ".ts": "TypeScript",
    ".tsx": "TypeScript",
    ".mts": "TypeScript",
    ".cts": "TypeScript",
    ".html": "HTML",
    ".htm": "HTML",
    ".jinja": "HTML",
    ".jinja2": "HTML",
    ".css": "CSS",
    ".scss": "SCSS",
    ".sass": "SCSS",
    ".less": "CSS",
    ".rs": "Rust",
    ".go": "Go",
    ".java": "Java",
    ".kt": "Kotlin",
    ".kts": "Kotlin",
    ".c": "C",
    ".h": "C",
    ".cpp": "C++",
    ".cc": "C++",
    ".cxx": "C++",
    ".hpp": "C++",
    ".hh": "C++",
    ".cs": "C#",
    ".php": "PHP",
    ".rb": "Ruby",
    ".swift": "Swift",
    ".scala": "Scala",
    ".lua": "Lua",
    ".r": "R",
    ".dart": "Dart",
    ".ex": "Elixir",
    ".exs": "Elixir",
    ".sh": "Shell",
    ".bash": "Shell",
    ".zsh": "Shell",
    ".ps1": "PowerShell",
    ".psm1": "PowerShell",
    ".bat": "Batch",
    ".cmd": "Batch",
    ".sql": "SQL",
    ".graphql": "GraphQL",
    ".gql": "GraphQL",
    ".proto": "Protocol Buffers",
    ".json": "JSON",
    ".jsonc": "JSON",
    ".yaml": "YAML",
    ".yml": "YAML",
    ".toml": "TOML",
    ".ini": "INI",
    ".cfg": "INI",
    ".xml": "XML",
    ".svg": "SVG",
    ".md": "Markdown",
    ".mdx": "Markdown",
    ".rst": "reStructuredText",
    ".vue": "Vue",
    ".svelte": "Svelte",
    ".astro": "Astro",
}


def detect_language(relative_path: str | Path) -> str | None:
    """Identifica el lenguaje principal de un archivo por su nombre o extensión."""
    path = Path(relative_path)
    lowered_name = path.name.casefold()
    if lowered_name in _EXACT_LANGUAGE_NAMES:
        return _EXACT_LANGUAGE_NAMES[lowered_name]
    if lowered_name.startswith("dockerfile."):
        return "Dockerfile"
    return _EXTENSION_LANGUAGES.get(path.suffix.casefold())


def shannon_entropy(value: str) -> float:
    """Calcula la entropía de Shannon en bits por carácter."""
    if not value:
        return 0.0
    length = len(value)
    counts = Counter(value)
    return -sum((count / length) * math.log2(count / length) for count in counts.values())


def _looks_like_high_entropy_secret(candidate: str) -> bool:
    value = candidate.strip()
    if len(value) < _MIN_SECRET_LENGTH or any(ch.isspace() for ch in value):
        return False
    lowered = value.casefold()
    if lowered.startswith(("http://", "https://", "ws://", "wss://", "file://", "/", "./", "../")):
        return False
    if any(marker in lowered for marker in _PLACEHOLDER_MARKERS):
        return False
    has_lower = any("a" <= ch <= "z" for ch in value)
    has_upper = any("A" <= ch <= "Z" for ch in value)
    has_digit = any(ch.isdigit() for ch in value)
    has_symbol = any(not ch.isalnum() for ch in value)
    # Exigir mezcla real de tipos de caracteres evita bloquear frases o identificadores largos.
    if sum((has_lower, has_upper, has_digit, has_symbol)) < 2 or not (has_upper or has_digit):
        return False
    return shannon_entropy(value) >= _ENTROPY_THRESHOLD


@dataclass(frozen=True, slots=True)
class PrivacyDecision:
    blocked: bool
    rule_id: str | None = None
    reason: str | None = None


_ALLOWED = PrivacyDecision(blocked=False)


class PrivacyGuard:
    """Filtro inmutable de privacidad: ningún `.gitignore` ni `.kronignore` puede anularlo."""

    @classmethod
    def check_path(cls, relative_path: str | Path) -> PrivacyDecision:
        path = Path(relative_path)
        parts = tuple(part.rstrip(" .").casefold() for part in path.parts if part not in {"", "."})
        if not parts:
            return _ALLOWED

        if ".git" in parts:
            return PrivacyDecision(True, "vcs_internal", "Metadatos o hooks internos de Git.")

        for directory in parts:
            if directory in _SENSITIVE_DIRS:
                return PrivacyDecision(
                    True, "sensitive_directory", f"Directorio de credenciales o llaves ({directory})."
                )

        name = parts[-1]
        if name == ".env" or (name.startswith(".env.") and name not in _PUBLIC_DOTENV_NAMES):
            return PrivacyDecision(True, "dotenv", "Archivo de variables de entorno con posibles secretos.")

        if name.endswith(_PRIVATE_KEY_EXTENSIONS) or name.startswith(_PRIVATE_KEY_PREFIXES):
            return PrivacyDecision(True, "private_key_file", "Archivo de llave privada o certificado.")

        if name.endswith(_SQLITE_EXTENSIONS):
            return PrivacyDecision(True, "local_database", "Base de datos local excluida del contexto de IA.")

        if name in _CREDENTIAL_EXACT_NAMES or any(fnmatch.fnmatch(name, pat) for pat in _CREDENTIAL_GLOBS):
            return PrivacyDecision(True, "credential_file", "Archivo de credenciales o secretos.")

        if CanonicalPathGuard.is_sensitive_path(path):
            return PrivacyDecision(True, "canonical_sensitive", "Ruta protegida por CanonicalPathGuard.")

        return _ALLOWED

    @classmethod
    def check_content(cls, text: str) -> PrivacyDecision:
        if not text:
            return _ALLOWED

        for rule_id, reason, pattern in _CONTENT_SECRET_RULES:
            if pattern.search(text):
                return PrivacyDecision(True, rule_id, reason)

        for url_match in _CREDENTIAL_URL_RE.finditer(text):
            user, pwd = url_match.group(1).casefold(), url_match.group(2).casefold()
            if (
                not any(marker in user or marker in pwd for marker in ("user", "pass", "example", "placeholder", "${", "{"))
                and shannon_entropy(url_match.group(2)) >= 3.0
            ):
                return PrivacyDecision(
                    True, "secret_pattern:credential_url", "Contiene una URL con credenciales embebidas."
                )

        for regex in (_HIGH_ENTROPY_QUOTED_RE, _HIGH_ENTROPY_ENV_RE):
            for match in regex.finditer(text):
                if _looks_like_high_entropy_secret(match.group(1)):
                    return PrivacyDecision(
                        True,
                        "high_entropy_secret",
                        "Contiene un valor secreto asignado de alta entropía.",
                    )

        return _ALLOWED


@dataclass(frozen=True, slots=True)
class ScannedFile:
    rel_path: str
    size_bytes: int
    mtime_ns: int
    language: str | None


@dataclass(frozen=True, slots=True)
class ExcludedFile:
    rel_path: str
    layer: str  # "privacy_guard" | "ignore_spec" | "binary_or_size"
    rule_id: str
    reason: str


@dataclass(slots=True)
class ScanStats:
    scanned_dirs: int = 0
    indexed_files: int = 0
    ignored_by_rules: int = 0
    blocked_by_privacy: int = 0
    skipped_binary_or_large: int = 0
    truncated: bool = False


@dataclass(slots=True)
class ScanResult:
    root_path: str
    files: list[ScannedFile] = field(default_factory=list)
    excluded_privacy: list[ExcludedFile] = field(default_factory=list)
    ignore_files: list[str] = field(default_factory=list)
    stats: ScanStats = field(default_factory=ScanStats)


def _load_ignore_spec(folder: Path, filename: str) -> pathspec.GitIgnoreSpec | None:
    candidate = folder / filename
    try:
        if candidate.is_symlink() or not candidate.is_file() or candidate.stat().st_size > _MAX_IGNORE_FILE_BYTES:
            return None
        lines = candidate.read_text(encoding="utf-8", errors="replace").splitlines()
        spec = pathspec.GitIgnoreSpec.from_lines(lines)
    except (OSError, ValueError):
        return None
    return spec if spec.patterns else None


def _is_ignored_by_rules(
    rules: list[tuple[Path, str, pathspec.GitIgnoreSpec]],
    relative: Path,
    is_dir: bool,
) -> tuple[bool, str | None]:
    """Evalúa reglas de más profunda a raíz; en cada carpeta `.kronignore` prevalece sobre `.gitignore`."""
    suffix = "/" if is_dir else ""
    for base, source_name, spec in reversed(rules):
        rel_to_base = relative.relative_to(base).as_posix() + suffix
        decision = spec.check_file(rel_to_base).include
        if decision is not None:
            return decision, source_name
    return False, None


def _is_minified_or_sourcemap(relative: Path, text: str) -> bool:
    """Detecta source maps y bundles JS/CSS minificados (líneas gigantes sin formato humano)."""
    lowered = relative.name.casefold()
    if lowered.endswith((".min.js", ".min.mjs", ".min.cjs", ".min.css", ".js.map", ".css.map")):
        return True
    if relative.suffix.casefold() in {".js", ".mjs", ".cjs", ".css"} and len(text) > 4096:
        lines = text.splitlines()
        if not lines:
            return False
        if any(len(line) > 2000 for line in lines) or (len(text) / len(lines)) > 400:
            return True
    return False


class WorkspaceScanner:
    """Escáner determinista del workspace para perfilado e indexación incremental."""

    def __init__(
        self,
        workspace: "Workspace",
        *,
        max_file_bytes: int = MAX_INDEX_FILE_BYTES,
        max_files: int = MAX_SCAN_FILES,
        inspect_content_privacy: bool = True,
    ):
        self.workspace = workspace
        self.max_file_bytes = max_file_bytes
        self.max_files = max_files
        self.inspect_content_privacy = inspect_content_privacy

    def scan(self) -> ScanResult:
        root = CanonicalPathGuard.workspace_root(self.workspace)
        result = ScanResult(root_path=str(root))
        pending: deque[tuple[Path, list[tuple[Path, str, pathspec.GitIgnoreSpec]]]] = deque([(Path(), [])])

        while pending and not result.stats.truncated:
            folder, inherited_rules = pending.popleft()
            abs_folder = root / folder
            result.stats.scanned_dirs += 1

            local_rules = list(inherited_rules)
            # `.gitignore` primero y `.kronignore` después: al recorrer `reversed`, `.kronignore` manda en el nivel.
            for ignore_name in (".gitignore", ".kronignore"):
                spec = _load_ignore_spec(abs_folder, ignore_name)
                if spec is not None:
                    local_rules.append((folder, ignore_name, spec))
                    result.ignore_files.append((folder / ignore_name).as_posix())

            try:
                with os.scandir(abs_folder) as entries_iter:
                    entries = sorted(entries_iter, key=lambda item: item.name.casefold())
            except OSError:
                continue

            for entry in entries:
                relative = folder / entry.name
                posix_rel = relative.as_posix()
                lowered_name = entry.name.rstrip(" .").casefold()

                try:
                    is_junction = entry.is_junction()
                    is_symlink = entry.is_symlink()
                    is_dir = not is_junction and not is_symlink and entry.is_dir(follow_symlinks=False)
                except OSError:
                    continue

                if is_junction:
                    continue

                if is_dir:
                    if lowered_name in ALWAYS_EXCLUDED_DIRS:
                        continue
                    dir_privacy = PrivacyGuard.check_path(relative)
                    if dir_privacy.blocked:
                        result.stats.blocked_by_privacy += 1
                        result.excluded_privacy.append(
                            ExcludedFile(posix_rel + "/", "privacy_guard", dir_privacy.rule_id or "privacy", dir_privacy.reason or "")
                        )
                        continue
                    ignored, _ = _is_ignored_by_rules(local_rules, relative, True)
                    if ignored:
                        result.stats.ignored_by_rules += 1
                        continue
                    try:
                        CanonicalPathGuard._resolve_within(root, relative, allow_secrets=True)
                    except FileSystemException:
                        continue
                    pending.append((relative, local_rules))
                    continue

                # Capa 2: `PrivacyGuard` por ruta antes siquiera de consultar `.gitignore` (ni `!.env` lo desbloquea).
                path_privacy = PrivacyGuard.check_path(relative)
                if path_privacy.blocked:
                    result.stats.blocked_by_privacy += 1
                    result.excluded_privacy.append(
                        ExcludedFile(posix_rel, "privacy_guard", path_privacy.rule_id or "privacy", path_privacy.reason or "")
                    )
                    continue

                # Validación canónica de enlaces y destino real.
                try:
                    if is_symlink:
                        target = CanonicalPathGuard._resolve_within(root, relative, allow_secrets=True)
                        if not target.is_file():
                            continue
                        target_rel = target.relative_to(root)
                        target_privacy = PrivacyGuard.check_path(target_rel)
                        if target_privacy.blocked:
                            result.stats.blocked_by_privacy += 1
                            result.excluded_privacy.append(
                                ExcludedFile(
                                    posix_rel,
                                    "privacy_guard",
                                    target_privacy.rule_id or "privacy",
                                    target_privacy.reason or "",
                                )
                            )
                            continue
                    elif entry.is_file(follow_symlinks=False):
                        target = CanonicalPathGuard._resolve_within(root, relative, allow_secrets=True)
                    else:
                        continue
                except (OSError, FileSystemException):
                    continue

                # Capa 3: `.gitignore` / `.kronignore`.
                ignored, _ = _is_ignored_by_rules(local_rules, relative, False)
                if ignored:
                    result.stats.ignored_by_rules += 1
                    continue

                # Capa 4: tamaño, binario y `PrivacyGuard` de contenido.
                try:
                    st = target.stat()
                except OSError:
                    continue
                if st.st_size > self.max_file_bytes:
                    result.stats.skipped_binary_or_large += 1
                    continue

                try:
                    raw = target.read_bytes()
                except OSError:
                    continue
                if len(raw) > self.max_file_bytes:
                    result.stats.skipped_binary_or_large += 1
                    continue

                try:
                    decoded_text, _, _, _ = files._decode(raw)
                except files.FileOperationError:
                    result.stats.skipped_binary_or_large += 1
                    continue

                if _is_minified_or_sourcemap(relative, decoded_text):
                    result.stats.skipped_binary_or_large += 1
                    continue

                if self.inspect_content_privacy:
                    content_privacy = PrivacyGuard.check_content(decoded_text)
                    if content_privacy.blocked:
                        result.stats.blocked_by_privacy += 1
                        result.excluded_privacy.append(
                            ExcludedFile(
                                posix_rel,
                                "privacy_guard",
                                content_privacy.rule_id or "content_secret",
                                content_privacy.reason or "",
                            )
                        )
                        continue

                if len(result.files) >= self.max_files:
                    result.stats.truncated = True
                    break

                result.files.append(
                    ScannedFile(
                        rel_path=posix_rel,
                        size_bytes=len(raw),
                        mtime_ns=st.st_mtime_ns,
                        language=detect_language(relative),
                    )
                )

        result.files.sort(key=lambda item: item.rel_path.casefold())
        result.excluded_privacy.sort(key=lambda item: item.rel_path.casefold())
        result.ignore_files.sort(key=str.casefold)
        result.stats.indexed_files = len(result.files)
        return result
