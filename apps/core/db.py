import sqlite3
from contextlib import closing
from pathlib import Path
from tempfile import NamedTemporaryFile

from django.db.backends.signals import connection_created
from django.dispatch import receiver

from .paths import publish_new_file


def persistent_journal_mode() -> str:
    version = sqlite3.sqlite_version_info
    # SQLite fixed WAL reset corruption in 3.51.3 and backported the fix.
    if version >= (3, 51, 3) or (3, 44, 6) <= version < (3, 45) or (3, 50, 7) <= version < (3, 51):
        return "wal"
    return "delete"


@receiver(connection_created, dispatch_uid="core.configure_sqlite")
def configure_sqlite(sender, connection, **kwargs):
    if connection.vendor != "sqlite":
        return
    with connection.cursor() as cursor:
        cursor.execute("PRAGMA busy_timeout=5000")
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.execute("PRAGMA journal_mode")
        current = cursor.fetchone()[0]
        journal = "memory" if current == "memory" else persistent_journal_mode()
        if current != journal:
            cursor.execute(f"PRAGMA journal_mode={journal}")
            if cursor.fetchone()[0] != journal:
                raise sqlite3.OperationalError(f"No se pudo configurar el journal SQLite en modo {journal}.")
        synchronous = "FULL" if journal == "delete" else "NORMAL"
        cursor.execute(f"PRAGMA synchronous={synchronous}")


def verify_sqlite_backup(path: Path) -> None:
    if path.is_symlink() or not path.is_file():
        raise sqlite3.DatabaseError("El respaldo SQLite no es un archivo regular.")
    with closing(sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True)) as connection:
        if connection.execute("PRAGMA quick_check").fetchall() != [("ok",)]:
            raise sqlite3.DatabaseError("La comprobación de integridad del respaldo SQLite falló.")


def copy_legacy_database(source: Path, target: Path, *, verify: bool = False) -> bool:
    """Publish a complete SQLite backup without replacing an existing destination."""
    if target.exists() or not source.is_file():
        return False
    with NamedTemporaryFile(dir=target.parent, suffix=".sqlite3", delete=False) as temporary:
        backup = Path(temporary.name)
    try:
        with closing(sqlite3.connect(source.resolve().as_uri() + "?mode=ro", uri=True)) as original:
            with closing(sqlite3.connect(backup)) as destination:
                original.backup(destination)
        if verify:
            verify_sqlite_backup(backup)
        return publish_new_file(backup, target)
    finally:
        backup.unlink(missing_ok=True)
