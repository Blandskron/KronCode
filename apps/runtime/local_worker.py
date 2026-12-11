"""Entrada del worker local y registro de su proceso en el supervisor."""

import os
import secrets
import signal
import sys


def register_worker(supervisor, paths, root):
    return supervisor.start(
        "inference-worker", [sys.executable, "-u", "-X", "utf8", "-m", "apps.runtime.local_worker"],
        cwd=root, log_path=paths.logs / "worker.log", restart_limit=2,
        environment={"KRONCODE_DATA_DIR": str(paths.data)},
    )


def _interrupt_worker(_signum, _frame):
    raise KeyboardInterrupt()


def main():
    import django
    from django.core.management import call_command

    # El worker solo usa el ORM. Su configuración de Django no necesita la clave de firma del servidor.
    os.environ["DJANGO_SETTINGS_MODULE"] = "config.settings"
    os.environ["DJANGO_SECRET_KEY"] = secrets.token_urlsafe(48)
    try:
        django.setup()
    finally:
        os.environ.pop("DJANGO_SECRET_KEY", None)
    if os.name == "posix":
        signal.signal(signal.SIGTERM, _interrupt_worker)
    call_command("run_ai_worker")


if __name__ == "__main__":
    main()
