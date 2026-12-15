import os
import sys
from dataclasses import dataclass
from pathlib import Path

from platformdirs import PlatformDirs


@dataclass(frozen=True)
class LocalPaths:
    data: Path
    logs: Path

    @property
    def database(self) -> Path:
        return self.data / "kroncode.sqlite3"

    @property
    def models(self) -> Path:
        return self.data / "models"

    @property
    def static(self) -> Path:
        return self.data / "static"

    def prepare(self) -> None:
        for directory in (self.data, self.logs, self.models, self.static):
            directory.mkdir(mode=0o700, parents=True, exist_ok=True)


_SOURCE_ROOT = Path(__file__).resolve().parents[2]


def is_frozen() -> bool:
    """Indicar si el proceso corre dentro del bundle `PyInstaller --onedir`."""
    return bool(getattr(sys, "frozen", False)) and hasattr(sys, "_MEIPASS")


def bundle_root() -> Path:
    """Raíz de solo lectura con plantillas y estáticos: el bundle o el repositorio."""
    if is_frozen():
        return Path(sys._MEIPASS).resolve()
    return _SOURCE_ROOT


def bundled_static_root() -> Path:
    """Estáticos recopilados durante la compilación del bundle."""
    return bundle_root() / "staticfiles"


def local_paths() -> LocalPaths:
    override = os.environ.get("KRONCODE_DATA_DIR")
    if override:
        data = Path(override).expanduser().resolve()
        return LocalPaths(data=data, logs=data / "logs")
    directories = PlatformDirs(appname="KronCode", appauthor="Blandskron")
    return LocalPaths(data=directories.user_data_path, logs=directories.user_log_path)


def local_config_path() -> Path:
    override = os.environ.get("KRONCODE_DATA_DIR")
    if override:
        return Path(override).expanduser().resolve() / "config"
    return PlatformDirs(appname="KronCode", appauthor="Blandskron").user_config_path


def local_cache_path() -> Path:
    override = os.environ.get("KRONCODE_DATA_DIR")
    if override:
        cache = Path(override).expanduser().resolve() / "cache"
    else:
        cache = PlatformDirs(appname="KronCode", appauthor="Blandskron").user_cache_path
    cache.mkdir(mode=0o700, parents=True, exist_ok=True)
    return cache


def publish_new_file(temporary: Path, target: Path) -> bool:
    """Make a complete file visible only if the destination does not exist."""
    try:
        if os.name == "nt":
            temporary.rename(target)
        else:
            target.hardlink_to(temporary)
    except FileExistsError:
        return False
    return True


def model_path(paths: LocalPaths, base_dir: Path) -> Path:
    configured = os.environ.get("LLM_MODEL_PATH")
    if configured:
        return Path(configured).expanduser()
    preferred = paths.models / "model.gguf"
    legacy = base_dir / "models" / "model.gguf"
    if not os.environ.get("KRONCODE_DATA_DIR") and not preferred.exists() and legacy.is_file():
        return legacy
    return preferred
