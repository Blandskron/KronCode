import os

import uvicorn
from django.conf import settings
from django.core.management.base import BaseCommand

from apps.runtime.local_worker import register_worker
from apps.runtime.sandbox import warm_up
from apps.runtime.supervisor import ProcessSupervisor


class Command(BaseCommand):
    help = "Inicia el servidor web local y supervisa su worker de inferencia."

    def add_arguments(self, parser):
        parser.add_argument("--port", type=int, default=int(os.environ.get("UVICORN_PORT", "8000")))

    def handle(self, *args, **options):
        with ProcessSupervisor() as supervisor:
            register_worker(supervisor, settings.LOCAL_PATHS, settings.BASE_DIR)
            from config.asgi import build_application

            warm_up()
            uvicorn.run(
                build_application(supervisor=supervisor), host="127.0.0.1", port=options["port"],
                ws="wsproto", proxy_headers=False,
            )
