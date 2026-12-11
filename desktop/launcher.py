import argparse
import logging
import os
import sqlite3
import sys
from contextlib import contextmanager
from dataclasses import replace
from logging.handlers import RotatingFileHandler
from pathlib import Path

import django
from django.conf import settings
from django.core.exceptions import ImproperlyConfigured
from django.core.management import call_command
from dotenv import load_dotenv

from apps.core.db import copy_legacy_database, verify_sqlite_backup
from apps.core.paths import bundle_root, is_frozen, local_config_path, local_paths
from desktop import APP_VERSION
from desktop.config import DesktopState, resolve_secret
from desktop.lock import InstanceActive, instance_lock


_ROOT = bundle_root()
_IDLE_LOG = logging.Logger("kroncode.desktop.idle")
_IDLE_LOG.addHandler(logging.NullHandler())
_active_log = _IDLE_LOG


class BootstrapError(RuntimeError):
    """Fallo de arranque con un mensaje que puede mostrarse sin exponer secretos."""


def _require_plain_path(path):
    if path.is_symlink() or path.is_junction():
        raise BootstrapError("El directorio de configuración, la base y los logs deben usar rutas locales directas.")


@contextmanager
def _launcher_log(directory):
    _require_plain_path(directory)
    path = directory / "launcher.log"
    for log in (path, *(path.with_suffix(f".log.{number}") for number in range(1, 4))):
        _require_plain_path(log)
        if log.exists() and not log.is_file():
            raise BootstrapError("Los logs del launcher deben ser archivos regulares.")
    handler = RotatingFileHandler(path, maxBytes=1024 * 1024, backupCount=3, encoding="utf-8")
    handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(message)s"))
    logger = logging.Logger("kroncode.desktop", level=logging.INFO)
    logger.addHandler(handler)
    global _active_log
    _active_log = logger
    try:
        yield logger
    finally:
        _active_log = _IDLE_LOG
        handler.close()


def launcher_log():
    """Devolver el log del arranque activo; fuera de él los mensajes se descartan."""
    return _active_log


def _configure_django(key, database):
    previous = os.environ.get("DJANGO_SECRET_KEY")
    os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")
    os.environ["DJANGO_SECRET_KEY"] = key
    try:
        django.setup()
        if settings.SECRET_KEY != key or Path(settings.DATABASES["default"]["NAME"]).resolve() != database.resolve():
            raise BootstrapError("Django ya usa otra configuración para esta instalación.")
    except Exception:
        raise BootstrapError("No se pudo inicializar Django con la configuración de escritorio.") from None
    finally:
        if previous is None:
            os.environ.pop("DJANGO_SECRET_KEY", None)
        else:
            os.environ["DJANGO_SECRET_KEY"] = previous


def _backup_before_migration(database, state, version, logger):
    if database.exists() and state.version != version:
        source_version = state.version or "pre-desktop"
        backup = database.with_suffix(f".sqlite3.bak-{source_version}")
        try:
            if not copy_legacy_database(database, backup, verify=True):
                verify_sqlite_backup(backup)
        except (OSError, sqlite3.Error):
            raise BootstrapError("No se pudo verificar el respaldo de SQLite. La migración se canceló.") from None
        logger.info("Respaldo de SQLite verificado.")


@contextmanager
def bootstrap(version=APP_VERSION):
    """Preparar la instalación y conservar el bloqueo mientras el caller la utilice."""
    if not is_frozen():
        load_dotenv(_ROOT / ".env")
    paths = local_paths()
    config_dir = local_config_path()
    for path in (config_dir, paths.database, paths.logs):
        _require_plain_path(path)
    config_dir.mkdir(mode=0o700, parents=True, exist_ok=True)
    with instance_lock(config_dir / "launcher.lock"):
        paths.prepare()
        with _launcher_log(paths.logs) as logger:
            try:
                logger.info("Iniciando la preparación de KronCode Desktop.")
                state = DesktopState.load(config_dir)
                key, storage = resolve_secret(config_dir, state.key_storage, os.getenv("DJANGO_SECRET_KEY"))
                if state.key_storage != storage:
                    replace(state, key_storage=storage).save(config_dir)
                if not os.environ.get("KRONCODE_DATA_DIR") and not is_frozen():
                    legacy_database = _ROOT / "db.sqlite3"
                    _require_plain_path(legacy_database)
                    copy_legacy_database(legacy_database, paths.database, verify=True)
                _backup_before_migration(paths.database, state, version, logger)
                _configure_django(key, paths.database)
                try:
                    call_command("migrate", interactive=False, verbosity=0)
                except Exception:
                    raise BootstrapError("La migración de SQLite falló. Revisa o recupera el respaldo antes de continuar.") from None
                updated = replace(state, version=version, key_storage=storage)
                if updated != state:
                    updated.save(config_dir)
                logger.info("Preparación de KronCode Desktop completada.")
            except ImproperlyConfigured as error:
                logger.error("Falló la configuración de escritorio.")
                raise BootstrapError(str(error)) from None
            except Exception:
                logger.error("Falló la preparación de escritorio.")
                raise
            try:
                yield paths
            finally:
                logger.info("KronCode Desktop liberó la instalación.")


def main(argv=None):
    parser = argparse.ArgumentParser(description="Prepara KronCode Desktop o inicia su servidor local de desarrollo.")
    parser.add_argument("--serve", action="store_true", help="Inicia Uvicorn con login por contraseña.")
    parser.add_argument("--desktop-user", help="Cuenta local existente para --serve.")
    options = parser.parse_args(argv)
    if options.desktop_user and not options.serve:
        parser.error("--desktop-user requiere --serve.")
    try:
        if options.serve:
            from apps.accounts.desktop_auth import DesktopProfileError
            from desktop.server import desktop_server

            try:
                with desktop_server(options.desktop_user, require_password=True) as (server, session):
                    print(server.origin + session.bootstrap_path(), flush=True)
                    server.wait_for_exit()
            except DesktopProfileError as error:
                raise BootstrapError(str(error)) from None
        else:
            with bootstrap():
                print("Preparación de KronCode Desktop completada.")
    except KeyboardInterrupt:
        return 0
    except InstanceActive as error:
        print(error, file=sys.stderr)
        return 2
    except BootstrapError as error:
        print(error, file=sys.stderr)
        return 1
    except Exception:
        print("No se pudo preparar KronCode Desktop. Revisa los permisos y el estado de la instalación.", file=sys.stderr)
        return 1
    return 0
