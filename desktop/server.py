import os
import socket
import time
from contextlib import contextmanager
from dataclasses import replace
from http.client import HTTPConnection, HTTPException
from threading import Thread

import uvicorn
from django.conf import settings
from django.core.asgi import get_asgi_application
from django.core.management import call_command

from apps.accounts.desktop_auth import DesktopSession, bind_desktop_session, select_desktop_profile
from apps.core.middleware import guard_local_asgi
from apps.core.paths import local_config_path
from apps.core.static_asgi import serve_local_static
from apps.runtime.supervisor import ProcessSupervisor
from apps.runtime.terminal import terminal_router
from desktop.config import DesktopState
from desktop.launcher import BootstrapError, bootstrap, launcher_log


LOOPBACK = "127.0.0.1"


class EmbeddedASGIServer:
    """Servidor Uvicorn sobre un socket que el launcher ya reservó."""

    def __init__(self, listener, application, *, supervisor=None):
        self._listener = listener
        self.port = listener.getsockname()[1]
        self.origin = f"http://{LOOPBACK}:{self.port}"
        self.supervisor = supervisor
        config = uvicorn.Config(
            application, host=LOOPBACK, port=self.port, loop="asyncio",
            ws="wsproto", lifespan="off", workers=1, proxy_headers=False, access_log=False,
            timeout_graceful_shutdown=3,
        )
        self._server = uvicorn.Server(config)
        self._thread = Thread(target=self._run, name="kroncode-desktop-asgi", daemon=True)

    def _run(self):
        self._server.run(sockets=[self._listener])

    def start(self):
        self._thread.start()

    def wait_until_ready(self, timeout=10):
        deadline = time.monotonic() + timeout
        while (remaining := deadline - time.monotonic()) > 0 and self._thread.is_alive():
            connection = HTTPConnection(LOOPBACK, self.port, timeout=min(remaining, 0.25))
            try:
                connection.request("GET", "/api/core/ping/")
                if connection.getresponse().status == 200:
                    return
            except (OSError, HTTPException):
                pass
            finally:
                connection.close()
            time.sleep(min(0.05, max(0, deadline - time.monotonic())))
        raise BootstrapError("El servidor Desktop no respondió dentro del tiempo de arranque.")

    def stop(self):
        self._server.should_exit = True
        if self._thread.ident is not None:
            self._thread.join(timeout=5)
            if self._thread.is_alive():
                self._server.force_exit = True
                self._thread.join(timeout=2)
        self._listener.close()
        if self._thread.is_alive():
            raise BootstrapError("El servidor Desktop no se detuvo dentro del tiempo de cierre.")

    def wait_for_exit(self):
        while self._thread.is_alive():
            time.sleep(0.25)


@contextmanager
def _desktop_environment(port):
    values = {"DJANGO_SETTINGS_MODULE": "config.desktop_settings", "KRONCODE_DESKTOP_PORT": str(port)}
    previous = {key: os.environ.get(key) for key in values}
    os.environ.update(values)
    try:
        yield
    finally:
        for key, value in previous.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value


@contextmanager
def desktop_server(username: str | None = None, *, require_password: bool | None = None):
    """Mantener la instalación y el servidor activos para un cliente de escritorio."""
    if settings.configured:
        raise BootstrapError("El servidor Desktop debe iniciarse en un proceso sin Django configurado.")
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as listener:
        if os.name == "nt":
            listener.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        listener.bind((LOOPBACK, 0))
        port = listener.getsockname()[1]
        with _desktop_environment(port), bootstrap(), ProcessSupervisor() as supervisor:
            config_path = local_config_path()
            state = DesktopState.load(config_path)
            locked = state.require_password if require_password is None else require_password
            user_id = select_desktop_profile(username, locked, state.profile_id)
            updated = replace(state, profile_id=user_id, require_password=locked)
            if updated != state:
                updated.save(config_path)
            session = DesktopSession(user_id, locked)
            if not settings.FROZEN:
                call_command("collectstatic", interactive=False, verbosity=0)
            application = terminal_router(get_asgi_application(), supervisor=supervisor)
            application = bind_desktop_session(application, session)
            application = guard_local_asgi(serve_local_static(application), desktop_authority=f"{LOOPBACK}:{port}")
            server = EmbeddedASGIServer(listener, application, supervisor=supervisor)
            try:
                server.start()
                server.wait_until_ready()
                launcher_log().info("Servidor Desktop disponible en loopback.")
                yield server, session
            finally:
                from apps.projects.context_engine import watcher_manager

                watcher_manager.stop_all()
                server.stop()
                launcher_log().info("Servidor Desktop detenido.")
