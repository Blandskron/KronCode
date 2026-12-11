from django.conf import settings
from django.core.management.base import BaseCommand, CommandError

from apps.core.asset_catalog import CATALOG_PATH, render_catalog, write_catalog


class Command(BaseCommand):
    help = "Genera el catálogo de activos del repositorio o comprueba que esté sincronizado."

    def add_arguments(self, parser):
        parser.add_argument("--check", action="store_true", help="Comprueba el catálogo sin reescribirlo.")

    def handle(self, *args, **options):
        root = settings.BASE_DIR
        path = root / CATALOG_PATH
        try:
            content = render_catalog(root)
            if options["check"]:
                if not path.is_file() or path.read_bytes() != content:
                    raise CommandError(
                        f"{CATALOG_PATH} falta o está desactualizado. Ejecuta python manage.py generate_asset_catalog."
                    )
            else:
                write_catalog(path, content)
        except (OSError, ValueError, KeyError, SyntaxError) as exc:
            raise CommandError(f"No se pudo preparar el catálogo: {exc}") from exc
        self.stdout.write(f"{CATALOG_PATH} {'sincronizado' if options['check'] else 'generado'}.")
