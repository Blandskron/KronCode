import os
import stat
from pathlib import Path
from tempfile import NamedTemporaryFile
from threading import Lock
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from .models import Workspace


# El editor y el agente comparten proceso: nadie escribe entre la comprobación y el reemplazo de otro.
WRITE_LOCK = Lock()


class FileSystemException(Exception):
    pass


class CanonicalPathGuard:
    @staticmethod
    def is_secret_path(path: Path) -> bool:
        """Nombres habituales de archivos con credenciales."""
        return any(
            (part.startswith(".env") and part != ".env.example")
            or part.endswith((".pem", ".key"))
            or part.startswith("id_rsa")
            for part in (part.rstrip(" .").casefold() for part in path.parts)
        )

    @staticmethod
    def _is_git_hook(path: Path) -> bool:
        parts = tuple(part.rstrip(" .").casefold() for part in path.parts)
        return any(pair == (".git", "hooks") for pair in zip(parts, parts[1:]))

    @classmethod
    def is_sensitive_path(cls, path: Path) -> bool:
        return cls.is_secret_path(path) or cls._is_git_hook(path)

    @staticmethod
    def _resolve(path: Path, *, strict: bool = False) -> Path:
        try:
            return path.resolve(strict=strict)
        except (OSError, RuntimeError, ValueError) as exc:
            raise FileSystemException("No se pudo resolver la ruta.") from exc

    @classmethod
    def _check_protected(cls, path: Path, allow_secrets: bool = False) -> None:
        protected = [Path.home() / ".ssh"]
        if os.name == "nt":
            protected.append(Path(os.environ.get("SystemRoot", r"C:\Windows")))
        else:
            protected.append(Path("/etc"))
        if (
            path == Path(path.anchor)
            or any(path.is_relative_to(cls._resolve(folder)) for folder in protected)
            or cls._is_git_hook(path)
            or (cls.is_secret_path(path) and not allow_secrets)
        ):
            raise FileSystemException("Acceso denegado a una ruta protegida.")

    @classmethod
    def resolve_root(cls, root_path: str | Path, *, strict: bool = True) -> Path:
        candidate = Path(root_path).absolute()
        cls._check_protected(candidate)
        root = cls._resolve(candidate, strict=strict)
        cls._check_protected(root)
        if strict and not root.is_dir():
            raise FileSystemException("La raíz del workspace debe ser un directorio.")
        return root

    @classmethod
    def _resolve_within(cls, root: Path, relative: Path, allow_secrets: bool = False) -> Path:
        if (
            relative.anchor
            or ".." in relative.parts
            or any(not part.rstrip(" .") or ":" in part for part in relative.parts)
        ):
            raise FileSystemException("Se requiere una ruta relativa dentro del workspace.")
        candidate = root / relative
        cls._check_protected(candidate, allow_secrets)
        target = cls._resolve(candidate)
        if target.parts[:len(root.parts)] != root.parts:
            raise FileSystemException("La ruta resuelve fuera del workspace.")
        cls._check_protected(target, allow_secrets)
        return target

    @classmethod
    def resolve_in_directory(cls, directory: str | Path, relative_path: str) -> Path:
        """Ruta dentro de una carpeta propia de KronCode, que debe existir."""
        return cls._resolve_within(cls.resolve_root(directory), Path(relative_path))

    @classmethod
    def workspace_root(cls, workspace: "Workspace") -> Path:
        registered = Path(workspace.root_path).absolute()
        root = cls.resolve_root(registered)
        if root.parts != registered.parts:
            raise FileSystemException("La raíz cambió de destino. Vuelve a registrar el workspace.")
        return root

    @classmethod
    def resolve_in_workspace(
        cls, workspace: "Workspace", relative_path: str = "", *, allow_secrets: bool = False,
    ) -> Path:
        """Ruta real dentro del workspace. `allow_secrets` es sólo para acciones directas de una persona."""
        return cls._resolve_within(cls.workspace_root(workspace), Path(relative_path), allow_secrets)

    @classmethod
    def is_safe_path(cls, base_path: str, target_path: str) -> bool:
        try:
            base = Path(base_path).absolute()
            relative = Path(target_path).absolute().relative_to(base)
            cls._resolve_within(cls.resolve_root(base, strict=False), relative)
        except (FileSystemException, ValueError):
            return False
        return True


def replace_file(workspace, relative, path, original, data, *, allow_secrets=False) -> bool:
    """Sustituir un archivo de forma atómica. Devuelve False si ya no contiene `original`."""
    mode = stat.S_IMODE(path.stat().st_mode)
    temporary_path = None
    try:
        with NamedTemporaryFile(dir=path.parent, prefix=".kroncode-", delete=False) as temporary:
            temporary_path = Path(temporary.name)
            temporary.write(data)
            temporary.flush()
            os.fsync(temporary.fileno())
        temporary_path.chmod(mode)
        with WRITE_LOCK:
            current = CanonicalPathGuard.resolve_in_workspace(workspace, relative, allow_secrets=allow_secrets)
            if current.parts != path.parts or not current.is_file() or current.read_bytes() != original:
                return False
            os.replace(temporary_path, path)
        return True
    finally:
        if temporary_path is not None:
            temporary_path.unlink(missing_ok=True)


class WorkspaceService:
    is_safe_path = CanonicalPathGuard.is_safe_path
    _IGNORED_DIRS = {".git", "__pycache__", "venv", "node_modules"}

    @classmethod
    def get_tree(cls, workspace: "Workspace", subpath: str = "", *, include_secrets: bool = False):
        """Contenido de una carpeta. Los archivos con credenciales sólo aparecen, marcados, si se piden."""
        root = CanonicalPathGuard.workspace_root(workspace)
        relative = Path(subpath)
        target = CanonicalPathGuard._resolve_within(root, relative, include_secrets)
        items = []
        try:
            for entry in target.iterdir():
                if entry.name in cls._IGNORED_DIRS:
                    continue
                try:
                    entry_path = CanonicalPathGuard._resolve_within(root, relative / entry.name, include_secrets)
                except FileSystemException:
                    continue
                item = {
                    "name": entry.name,
                    "is_dir": entry_path.is_dir(),
                    "rel_path": (relative / entry.name).as_posix(),
                }
                if include_secrets:
                    item["sensitive"] = any(
                        map(CanonicalPathGuard.is_secret_path, (relative / entry.name, entry_path.relative_to(root)))
                    )
                items.append(item)
        except OSError as exc:
            raise FileSystemException("No se pudo leer el directorio.") from exc
        return sorted(items, key=lambda item: (not item["is_dir"], item["name"].lower()))

    @classmethod
    def search_text(cls, workspace: "Workspace", query: str):
        root = CanonicalPathGuard.workspace_root(workspace)
        needle = query.lower()
        results = []
        for directory, dirnames, filenames in os.walk(root):
            folder = Path(directory).relative_to(root)
            allowed = []
            for name in dirnames:
                if name in cls._IGNORED_DIRS:
                    continue
                relative = folder / name
                try:
                    target = CanonicalPathGuard._resolve_within(root, relative)
                except FileSystemException:
                    continue
                if target == root / relative:
                    allowed.append(name)
            dirnames[:] = allowed
            for name in filenames:
                relative = folder / name
                try:
                    target = CanonicalPathGuard._resolve_within(root, relative)
                    if not target.is_file():
                        continue
                    with target.open(encoding="utf-8") as source:
                        matches = []
                        for number, line in enumerate(source, 1):
                            if needle not in line.lower():
                                continue
                            matches.append({
                                "file": relative.as_posix(),
                                "line_number": number,
                                "content": line.strip()[:200],
                            })
                            if len(matches) == 5:
                                break
                    results.extend(matches)
                except (FileSystemException, OSError, UnicodeError):
                    continue
                if len(results) >= 50:
                    return results[:50]
        return results
