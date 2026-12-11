import os
import secrets
from pathlib import Path
from tempfile import NamedTemporaryFile

from django.core.exceptions import ImproperlyConfigured

from .paths import publish_new_file


def is_configured_key(value: str | None) -> bool:
    candidate = (value or "").strip()
    return (
        bool(candidate)
        and candidate != "cambia-esta-clave-en-produccion-por-una-larga-y-segura"
        and not candidate.startswith("django-insecure-fallback-")
    )


def read_local_key(path: Path, protect=None) -> str:
    if path.is_symlink() or not path.is_file():
        raise ImproperlyConfigured("La clave de Django debe estar en un archivo privado regular.")
    if os.name != "nt" and path.stat().st_mode & 0o077:
        raise ImproperlyConfigured("El archivo de la clave de Django debe usar permisos 0600.")
    if protect is not None:
        protect(path)
    key = path.read_text(encoding="utf-8").strip()
    if not is_configured_key(key):
        raise ImproperlyConfigured("El archivo local de la clave de Django contiene un valor inválido.")
    return key


def local_secret_key(config_dir: Path, *, initial_key=None, protect=None) -> str:
    if initial_key is not None and not is_configured_key(initial_key):
        raise ImproperlyConfigured("La clave inicial de Django no es válida.")
    path = config_dir / "django-secret-key"
    try:
        config_dir.mkdir(mode=0o700, parents=True, exist_ok=True)
        if not path.exists() and not path.is_symlink():
            temporary_path = None
            try:
                with NamedTemporaryFile(
                    mode="w", encoding="utf-8", dir=config_dir, prefix=".secret-", delete=False,
                ) as temporary:
                    temporary_path = Path(temporary.name)
                    if protect is not None:
                        protect(temporary_path)
                    temporary.write((initial_key or secrets.token_urlsafe(48)) + "\n")
                    temporary.flush()
                    os.fsync(temporary.fileno())
                publish_new_file(temporary_path, path)
            finally:
                if temporary_path is not None:
                    temporary_path.unlink(missing_ok=True)
        return read_local_key(path, protect=protect)
    except (OSError, UnicodeError) as exc:
        raise ImproperlyConfigured("No se pudo preparar la clave local de Django.") from exc


def django_secret_key(config_dir: Path, configured: str | None) -> str:
    if configured is not None and is_configured_key(configured):
        return configured
    state = config_dir / "desktop.toml"
    if state.exists() or state.is_symlink():
        from desktop.config import read_registered_secret

        return read_registered_secret(config_dir)
    return local_secret_key(config_dir)
