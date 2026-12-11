import base64
import hashlib
import json
import os
import re
import secrets
import subprocess
import sys
import tomllib
from dataclasses import dataclass
from pathlib import Path
from tempfile import NamedTemporaryFile

from django.core.exceptions import ImproperlyConfigured

from apps.core.secrets import is_configured_key, local_secret_key, read_local_key


SERVICE = "KronCode"
STATE_FILE = "desktop.toml"
_KEY_STORAGE = {"keyring", "file", "configured"}
_VERSION = re.compile(r"[0-9][A-Za-z0-9.-]{0,63}")
_PRIVATE_ACL = """
$ErrorActionPreference = 'Stop'
$path = $env:KRONCODE_PRIVATE_ACL_TARGET
$attributes = [IO.File]::GetAttributes($path)
if ($attributes -band [IO.FileAttributes]::ReparsePoint) { exit 1 }
$sid = [Security.Principal.WindowsIdentity]::GetCurrent().User
$acl = New-Object Security.AccessControl.FileSecurity
$acl.SetAccessRuleProtection($true, $false)
$rule = [Security.AccessControl.FileSystemAccessRule]::new($sid, 'FullControl', 'Allow')
$acl.AddAccessRule($rule)
[IO.File]::SetAccessControl($path, $acl)
$actual = [IO.File]::GetAccessControl($path)
$rules = @($actual.GetAccessRules($true, $true, [Security.Principal.SecurityIdentifier]))
if (!$actual.AreAccessRulesProtected -or $rules.Count -ne 1) { exit 1 }
if ($rules[0].IdentityReference.Value -ne $sid.Value -or
    $rules[0].AccessControlType -ne 'Allow' -or
    $rules[0].FileSystemRights -ne 'FullControl') { exit 1 }
"""


MIN_WINDOW = (1024, 640)
_MAX_WINDOW = 16384
_MAX_OFFSET = 65536


@dataclass(frozen=True)
class WindowGeometry:
    """Tamaño y posición normales de la ventana, con el estado maximizado aparte."""

    width: int = 1280
    height: int = 800
    x: int | None = None
    y: int | None = None
    maximized: bool = False

    @classmethod
    def parse(cls, content):
        if not isinstance(content, dict) or not set(content) <= {"width", "height", "x", "y", "maximized"}:
            raise ImproperlyConfigured("La geometría registrada de la ventana no es válida.")
        width, height = content.get("width"), content.get("height")
        x, y = content.get("x"), content.get("y")
        maximized = content.get("maximized", False)
        sizes = (width, height)
        if any(type(value) is not int or not MIN_WINDOW[0] // 2 <= value <= _MAX_WINDOW for value in sizes):
            raise ImproperlyConfigured("El tamaño registrado de la ventana no es válido.")
        if (x is None) != (y is None) or any(
            value is not None and (type(value) is not int or abs(value) > _MAX_OFFSET) for value in (x, y)
        ):
            raise ImproperlyConfigured("La posición registrada de la ventana no es válida.")
        if type(maximized) is not bool:
            raise ImproperlyConfigured("El estado registrado de la ventana no es válido.")
        return cls(width, height, x, y, maximized)

    def toml(self):
        lines = ["[window]", f"width = {self.width}", f"height = {self.height}"]
        if self.x is not None:
            lines += [f"x = {self.x}", f"y = {self.y}"]
        lines.append(f"maximized = {json.dumps(self.maximized)}")
        return "\n".join(lines) + "\n"


@dataclass(frozen=True)
class DesktopState:
    version: str | None = None
    key_storage: str | None = None
    profile_id: int | None = None
    require_password: bool = False
    window: WindowGeometry | None = None

    @classmethod
    def load(cls, config_dir):
        path = config_dir / STATE_FILE
        if path.is_symlink() or path.is_junction():
            raise ImproperlyConfigured("La configuración de escritorio debe ser un archivo regular.")
        try:
            with path.open("rb") as file:
                content = tomllib.load(file)
        except FileNotFoundError:
            return cls()
        except (tomllib.TOMLDecodeError, UnicodeError):
            raise ImproperlyConfigured("El estado de escritorio no es válido.") from None
        version = content.get("app_version")
        storage = content.get("key_storage")
        profile_id = content.get("profile_id")
        require_password = content.get("require_password", False)
        if version is not None and (not isinstance(version, str) or not _VERSION.fullmatch(version)):
            raise ImproperlyConfigured("La versión registrada de escritorio no es válida.")
        if not isinstance(storage, str) or storage not in _KEY_STORAGE:
            raise ImproperlyConfigured("El almacenamiento registrado para la clave de Django no es válido.")
        if profile_id is not None and (type(profile_id) is not int or profile_id < 1):
            raise ImproperlyConfigured("El identificador del perfil Desktop no es válido.")
        if type(require_password) is not bool:
            raise ImproperlyConfigured("La configuración de bloqueo Desktop no es válida.")
        window = content.get("window")
        if window is not None:
            window = WindowGeometry.parse(window)
        return cls(version, storage, profile_id, require_password, window)

    def save(self, config_dir):
        file = NamedTemporaryFile(dir=config_dir, prefix=".desktop-", mode="w", encoding="utf-8", delete=False)
        temporary = Path(file.name)
        try:
            with file:
                if self.version is not None:
                    file.write(f"app_version = {json.dumps(self.version)}\n")
                file.write(f"key_storage = {json.dumps(self.key_storage)}\n")
                if self.profile_id is not None:
                    file.write(f"profile_id = {self.profile_id}\n")
                    file.write(f"require_password = {json.dumps(self.require_password)}\n")
                if self.window is not None:
                    file.write(self.window.toml())
                file.flush()
                os.fsync(file.fileno())
            temporary.replace(config_dir / STATE_FILE)
        finally:
            temporary.unlink(missing_ok=True)


def _protect_windows_file(path):
    system_root = os.environ.get("SystemRoot", "C:\\Windows")
    powershell = Path(system_root) / "System32/WindowsPowerShell/v1.0/powershell.exe"
    encoded = base64.b64encode(_PRIVATE_ACL.encode("utf-16-le")).decode("ascii")
    env = {"SystemRoot": system_root, "KRONCODE_PRIVATE_ACL_TARGET": str(path)}
    try:
        subprocess.run(
            [str(powershell), "-NoProfile", "-NonInteractive", "-EncodedCommand", encoded],
            env=env,
            stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            creationflags=subprocess.CREATE_NO_WINDOW, check=True, timeout=15, shell=False,
        )
    except (OSError, subprocess.SubprocessError):
        raise ImproperlyConfigured("No se pudo restringir el archivo de clave a la cuenta de Windows.") from None


def _native_keyring():
    # Seleccionar explícitamente un backend del sistema, sin cargar backends de texto plano.
    if sys.platform == "win32":
        from keyring.backends.Windows import WinVaultKeyring

        return WinVaultKeyring()
    if sys.platform == "darwin":
        from keyring.backends.macOS import Keyring

        return Keyring()
    from keyring.backends.SecretService import Keyring

    return Keyring()


def _account(config_dir):
    identity = os.path.normcase(str(config_dir.resolve()))
    return "django_secret_key:" + hashlib.sha256(os.fsencode(identity)).hexdigest()


def _local_key(config_dir):
    path = config_dir / "django-secret-key"
    if path.exists() or path.is_symlink():
        return read_local_key(path, protect=_protect_windows_file if os.name == "nt" else None)
    return None


def _stored_key(config_dir):
    try:
        backend = _native_keyring()
        key = backend.get_password(SERVICE, _account(config_dir))
    except Exception:
        # Los backends nativos pueden fallar al cargar o al contactar su servicio.
        # Su texto de error no se comunica ni se registra.
        return None, None
    if key is not None and not is_configured_key(key):
        raise ImproperlyConfigured("El llavero contiene una clave de Django no válida.")
    return backend, key


def resolve_secret(config_dir, registered_storage, configured):
    if is_configured_key(configured):
        return configured, "configured"
    if registered_storage == "configured":
        raise ImproperlyConfigured("La instalación requiere su valor configurado de DJANGO_SECRET_KEY.")

    backend, stored = _stored_key(config_dir)
    if stored is not None and registered_storage == "keyring":
        return stored, "keyring"
    local = _local_key(config_dir)
    if stored is not None:
        if local is not None and local != stored:
            raise ImproperlyConfigured("El llavero y el archivo local contienen claves diferentes.")
        return stored, "keyring"
    if local is None and registered_storage is not None:
        raise ImproperlyConfigured("La clave registrada no está disponible. Recupera el llavero o el respaldo privado.")

    key = local or secrets.token_urlsafe(64)
    if backend is not None:
        try:
            account = _account(config_dir)
            backend.set_password(SERVICE, account, key)
            saved = backend.get_password(SERVICE, account)
        except Exception:
            pass
        else:
            if saved == key:
                return key, "keyring"
            if saved is not None:
                raise ImproperlyConfigured("No se pudo confirmar la clave guardada en el llavero.")
    if local is not None:
        return local, "file"
    protect = _protect_windows_file if os.name == "nt" else None
    return local_secret_key(config_dir, initial_key=key, protect=protect), "file"


def read_registered_secret(config_dir):
    state = DesktopState.load(config_dir)
    if state.key_storage == "configured":
        raise ImproperlyConfigured("La instalación requiere su valor configurado de DJANGO_SECRET_KEY.")
    if state.key_storage == "keyring":
        _, key = _stored_key(config_dir)
        if key is not None:
            return key
    if state.key_storage in {"file", "keyring"}:
        local = _local_key(config_dir)
        if local is not None:
            return local
    raise ImproperlyConfigured("La clave registrada no está disponible. Recupera el llavero o el respaldo privado.")
