import os
import sqlite3
from contextlib import closing
from pathlib import Path
from tempfile import NamedTemporaryFile

from django.db.backends.signals import connection_created
from django.dispatch import receiver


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


def copy_legacy_database(source: Path, target: Path) -> bool:
    """Publish a complete SQLite backup without replacing an existing destination."""
    if target.exists() or not source.is_file():
        return False
    with NamedTemporaryFile(dir=target.parent, suffix=".sqlite3", delete=False) as temporary:
        backup = Path(temporary.name)
    try:
        with closing(sqlite3.connect(source.resolve().as_uri() + "?mode=ro", uri=True)) as original:
            with closing(sqlite3.connect(backup)) as destination:
                original.backup(destination)
        try:
            if os.name == "nt":
                # Windows rename refuses an existing destination.
                backup.rename(target)
            else:
                target.hardlink_to(backup)
        except FileExistsError:
            return False
        return True
    finally:
        backup.unlink(missing_ok=True)
