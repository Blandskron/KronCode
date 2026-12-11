import os
import sqlite3

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError

from apps.core.db import copy_legacy_database


class Command(BaseCommand):
    help = "Prepara los directorios locales y adopta la base anterior si el destino está libre."

    def add_arguments(self, parser):
        parser.add_argument(
            "--import-legacy",
            action="store_true",
            help="Copia db.sqlite3 del proyecto también cuando se configuró KRONCODE_DATA_DIR.",
        )

    def handle(self, *args, **options):
        paths = settings.LOCAL_PATHS
        try:
            paths.prepare()
            if options["import_legacy"] or not os.environ.get("KRONCODE_DATA_DIR"):
                if copy_legacy_database(settings.BASE_DIR / "db.sqlite3", paths.database):
                    self.stdout.write("Base de datos anterior copiada al directorio de usuario.")
        except (OSError, sqlite3.Error) as exc:
            raise CommandError(f"No se pudieron preparar los datos locales: {exc}") from exc
