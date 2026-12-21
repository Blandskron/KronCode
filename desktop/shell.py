"""Ventana nativa de KronCode Desktop sobre pywebview."""

import gc
import math
import os
import shutil
import subprocess
import sys
import time
from dataclasses import replace
from pathlib import Path
from threading import Event, Lock, Thread
from urllib.parse import urlsplit

from apps.core.paths import bundle_root, local_config_path, local_paths
from apps.core.process_env import clean_subprocess_env
from desktop import bridge
from desktop.config import MIN_WINDOW, DesktopState, WindowGeometry
from desktop.launcher import launcher_log
from desktop.lock import InstanceActive
from desktop.recovery import RECOVERY_HTML, SPLASH_HTML, RecoveryActions, failure_message


TITLE = "KronCode"
SHELL_METHODS = frozenset({"select_workspace_folder", "select_gguf_file", "reveal_path", "set_unsaved"})
_CLOSE_QUESTION = {
    "global.quitConfirmation": "Hay archivos con cambios sin guardar. Si cierras KronCode se perderán. ¿Quieres cerrarlo?",
    "global.quit": "Cerrar", "global.cancel": "Cancelar",
}
RECOVERY_METHODS = frozenset({"recovery_details", "read_log", "restore_backup", "restart"})
_STOP_TIMEOUT = 20
_SPLASH_TIMEOUT = 15


def open_in_file_manager(path):
    """Mostrar una carpeta de KronCode en el explorador del sistema."""
    if os.name == "nt":
        program = Path(os.environ.get("SystemRoot", r"C:\Windows")) / "explorer.exe"
        argv = [str(program), str(path)]
    elif sys.platform == "darwin":
        argv = ["/usr/bin/open", str(path)]
    else:
        program = shutil.which("xdg-open")
        if program is None:
            return False
        argv = [program, str(path)]
    try:
        process = subprocess.Popen(
            argv, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            env=clean_subprocess_env(), shell=False, close_fds=True,
        )
    except OSError:
        return False
    Thread(target=process.wait, name="kroncode-file-manager", daemon=True).start()
    return True


def host_only(method):
    """Excluir un método del puente: pywebview omite lo marcado como no serializable."""
    method._serializable = False
    return method


def bridge_methods(api):
    """Nombres que pywebview publicará en `window.pywebview.api`, con su misma regla."""
    names = set()
    for name in dir(api):
        if name.startswith("_"):
            continue
        attribute = getattr(api, name)
        if getattr(attribute, "_serializable", True):
            names.add(name)
    return names


class DesktopApi:
    """Puente `js_api` mínimo.

    pywebview publica todo atributo público, también los objetos anidados; por
    eso el estado interno es privado. Ningún método recibe rutas del WebView:
    los diálogos los responde el usuario y las carpetas se nombran por clave.
    """

    def __init__(self, *, locations, file_manager=open_in_file_manager, relaunch=None):
        self._locations = dict(locations)
        self._file_manager = file_manager
        self._relaunch = relaunch
        self._window = None
        self._origin = None
        self._recovery = None
        self._dialog = Lock()

    @host_only
    def attach(self, window):
        self._window = window

    @host_only
    def enter_shell(self, origin):
        address = urlsplit(origin)
        if address.scheme != "http" or address.hostname != "127.0.0.1" or not address.port:
            raise ValueError("La ventana sólo puede conectarse al servidor loopback de KronCode.")
        self._recovery = None
        self._origin = f"http://127.0.0.1:{address.port}"

    @host_only
    def enter_recovery(self, actions):
        self._origin = None
        self._recovery = actions

    def _trusted_page(self):
        if self._origin is None or self._window is None:
            return False
        try:
            current = urlsplit(self._window.get_current_url() or "")
        except Exception:
            return False
        return f"{current.scheme}://{current.netloc}" == self._origin

    def _choose(self, dialog, **options):
        import webview

        if not self._trusted_page() or not self._dialog.acquire(blocking=False):
            return None
        try:
            selection = self._window.create_file_dialog(getattr(webview.FileDialog, dialog), **options)
        finally:
            self._dialog.release()
        if not selection:
            return None
        return os.path.abspath(selection[0] if isinstance(selection, (list, tuple)) else selection)

    def select_workspace_folder(self):
        selected = self._choose("FOLDER")
        return selected if selected and Path(selected).is_dir() else None

    def select_gguf_file(self):
        selected = self._choose("OPEN", file_types=("Modelos GGUF (*.gguf)",))
        if not selected or Path(selected).suffix.lower() != ".gguf" or not Path(selected).is_file():
            return None
        return selected

    def reveal_path(self, location):
        if not isinstance(location, str) or location not in self._locations:
            return False
        if self._recovery is None and not self._trusted_page():
            return False
        target = self._locations[location]
        if not target.is_dir() or target.is_symlink() or target.is_junction():
            return False
        return self._file_manager(target)

    def set_unsaved(self, unsaved):
        """La página avisa de si hay cambios sin guardar: la ventana preguntará antes de cerrarse."""
        if not self._trusted_page():
            return False
        self._window.confirm_close = unsaved is True
        return True

    def recovery_details(self):
        return self._recovery.details() if self._recovery else None

    def read_log(self):
        return self._recovery.log_tail() if self._recovery else ""

    def restore_backup(self, identifier):
        if self._recovery is None or not isinstance(identifier, str):
            return {"ok": False, "message": "La restauración sólo está disponible en la pantalla de recuperación."}
        return self._recovery.restore(identifier)

    def restart(self):
        if self._recovery is None or self._relaunch is None:
            return False
        if not self._relaunch():
            return False
        launcher_log().info("Reinicio solicitado desde la pantalla de recuperación.")
        self._window.destroy()
        return True


class GeometryTracker:
    """Conservar la última geometría normal a partir de los eventos de la ventana.

    pywebview entrega cada evento en su propio hilo, así que un cambio de tamaño
    causado por maximizar puede llegar antes que el aviso de maximizado. Ese
    último cambio reciente se descarta al maximizar o minimizar.
    """

    SETTLE = 0.3

    def __init__(self, geometry, clock=time.monotonic):
        self._clock = clock
        self._lock = Lock()
        self._size = (geometry.width, geometry.height)
        self._position = None if geometry.x is None else (geometry.x, geometry.y)
        self._previous = {"size": self._size, "position": self._position}
        self._changed = {"size": -math.inf, "position": -math.inf}
        self._maximized = geometry.maximized
        self._minimized = False

    def _update(self, kind, value):
        with self._lock:
            if self._maximized or self._minimized:
                return
            current = self._size if kind == "size" else self._position
            if value == current:
                return
            self._previous[kind] = current
            self._changed[kind] = self._clock()
            if kind == "size":
                self._size = value
            else:
                self._position = value

    def resized(self, width, height):
        if width >= MIN_WINDOW[0] // 2 and height >= MIN_WINDOW[1] // 2:
            self._update("size", (int(width), int(height)))

    def moved(self, x, y):
        # Windows sitúa las ventanas minimizadas cerca de (-32000, -32000).
        if x > -30000 and y > -30000:
            self._update("position", (int(x), int(y)))

    def _discard_recent(self):
        now = self._clock()
        if now - self._changed["size"] < self.SETTLE:
            self._size = self._previous["size"]
        if now - self._changed["position"] < self.SETTLE:
            self._position = self._previous["position"]

    def maximized(self):
        with self._lock:
            if not self._maximized and not self._minimized:
                self._discard_recent()
            self._maximized = True

    def minimized(self):
        with self._lock:
            if not self._maximized and not self._minimized:
                self._discard_recent()
            self._minimized = True

    def restored(self):
        with self._lock:
            if self._minimized:
                self._minimized = False
            else:
                self._maximized = False

    def snapshot(self):
        with self._lock:
            x, y = self._position or (None, None)
            width = max(MIN_WINDOW[0], self._size[0])
            height = max(MIN_WINDOW[1], self._size[1])
            return WindowGeometry(width, height, x, y, self._maximized)

    def connect(self, events):
        events.resized += self.resized
        events.moved += self.moved
        events.maximized += self.maximized
        events.minimized += self.minimized
        events.restored += self.restored


def fit_to_screens(geometry, screens):
    """Descartar una posición fuera de las pantallas actuales y ajustar el tamaño."""
    areas = [(screen.x, screen.y, screen.width, screen.height) for screen in screens or ()]
    if not areas:
        return geometry
    widest = max(area[2] for area in areas)
    tallest = max(area[3] for area in areas)
    width = max(MIN_WINDOW[0], min(geometry.width, widest))
    height = max(MIN_WINDOW[1], min(geometry.height, tallest))
    x, y = geometry.x, geometry.y
    if x is not None:
        # La barra de título debe quedar visible en alguna pantalla.
        visible = any(
            left <= x + 48 <= left + w and top <= y + 8 <= top + h for left, top, w, h in areas
        )
        if not visible:
            x = y = None
    return replace(geometry, width=width, height=height, x=x, y=y)


def stored_geometry(config_dir):
    try:
        state = DesktopState.load(config_dir)
    except Exception:
        return WindowGeometry()
    return state.window or WindowGeometry()


def save_geometry(config_dir, geometry):
    """Guardar la geometría; el llamador debe conservar el bloqueo de la instalación."""
    state = DesktopState.load(config_dir)
    if state.key_storage is not None and state.window != geometry:
        replace(state, window=geometry).save(config_dir)


def relaunch_command():
    if getattr(sys, "frozen", False):
        return [sys.executable, *sys.argv[1:]]
    return [sys.executable, str(Path(sys.argv[0]).resolve()), *sys.argv[1:]]


def relaunch():
    try:
        subprocess.Popen(
            relaunch_command(), cwd=str(bundle_root()), shell=False,
            stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            close_fds=True, start_new_session=os.name != "nt",
        )
    except OSError:
        return False
    return True


class DesktopShell:
    """Coordinar la ventana con el ciclo de vida del servidor local.

    La interfaz nativa ocupa el hilo principal. Un hilo de arranque mantiene
    abierto `desktop_server()`; al cerrar la ventana ese hilo sale del contexto,
    que detiene Uvicorn, apaga el `ProcessSupervisor` y libera el bloqueo.
    """

    def __init__(self, *, username=None, require_password=None, server_factory=None, relaunch=relaunch):
        paths = local_paths()
        self._paths = paths
        self._config_dir = local_config_path()
        self._username = username
        self._require_password = require_password
        self._server_factory = server_factory
        self._closed = Event()
        self._owns_installation = False
        self.failure = None
        self.api = DesktopApi(
            locations={"data": paths.data, "logs": paths.logs, "models": paths.models},
            relaunch=relaunch,
        )
        self.tracker = None
        self.window = None
        self._boot = Thread(target=self._serve, name="kroncode-desktop-boot", daemon=True)

    def _factory(self):
        if self._server_factory is not None:
            return self._server_factory
        from desktop.server import desktop_server

        return desktop_server

    def _serve(self):
        try:
            with self._factory()(self._username, require_password=self._require_password) as (server, session):
                log = launcher_log()
                self._owns_installation = True
                self._await_splash()
                if self._closed.is_set():
                    return
                self.api.enter_shell(server.origin)
                log.info("Servidor Desktop listo; abriendo la ventana nativa.")
                self.window.load_url(server.origin + session.bootstrap_path())
                from apps.runtime.sandbox import warm_up  # Exige Django configurado.

                warm_up()
                self._closed.wait()
                log.info("Cierre de la ventana solicitado; deteniendo los servicios locales.")
                try:
                    save_geometry(self._config_dir, self.tracker.snapshot())
                except Exception:
                    log.warning("No se pudo guardar la geometría de la ventana.")
            return
        except Exception as error:
            self.failure = failure_message(error)
            instance_running = isinstance(error, InstanceActive)
        # El error sale de alcance aquí. Su traceback puede retener la conexión
        # SQLite que falló al abrirse, y Windows no deja apartar un archivo abierto.
        gc.collect()
        _close_database_connections()
        if self._closed.is_set() and self._owns_installation:
            print("El cierre de KronCode Desktop no terminó limpiamente.", file=sys.stderr)
            return
        self._show_recovery(self.failure, instance_running)

    def _await_splash(self):
        # pywebview inyecta su puente al terminar cada carga. Si se navega antes, la
        # inyección de la pantalla inicial llega a la página nueva y borra sus llamadas.
        deadline = time.monotonic() + _SPLASH_TIMEOUT
        while not self._closed.is_set() and time.monotonic() < deadline:
            if self.window.events.loaded.wait(0.1):
                return

    def _show_recovery(self, message, instance_running):
        actions = RecoveryActions(
            message=message, database=self._paths.database, logs=self._paths.logs,
            config_dir=self._config_dir, instance_running=instance_running,
        )
        self._await_splash()
        self.api.enter_recovery(actions)
        if not self._closed.is_set():
            self.window.load_html(RECOVERY_HTML)

    def _on_loaded(self):
        # Los avisos de la página anterior ya no valen: salir de ella guardó o descartó sus cambios.
        self.window.confirm_close = False

    def _on_closing(self):
        # Si la ventana va a preguntar, aún se puede cancelar el cierre; `run` avisa cuando termina.
        if not self.window.confirm_close:
            self._closed.set()

    def run(self):
        import webview

        geometry = fit_to_screens(stored_geometry(self._config_dir), _screens(webview))
        self.tracker = GeometryTracker(geometry)
        self.window = webview.create_window(
            TITLE, html=SPLASH_HTML, js_api=self.api, width=geometry.width, height=geometry.height,
            x=geometry.x, y=geometry.y, min_size=MIN_WINDOW, maximized=geometry.maximized,
            text_select=True, zoomable=True, background_color="#121318",
        )
        self.api.attach(self.window)
        if bridge.needs_eval_free_bridge():
            bridge.install(self.window)
        self.tracker.connect(self.window.events)
        self.window.events.loaded += self._on_loaded
        self.window.events.closing += self._on_closing
        storage = self._paths.data / "webview"
        storage.mkdir(mode=0o700, parents=True, exist_ok=True)
        webview.start(self._boot.start, private_mode=False, storage_path=str(storage),
                      localization=_CLOSE_QUESTION)
        self._closed.set()
        self._boot.join(timeout=_STOP_TIMEOUT)
        if self._boot.is_alive():
            return 1
        return 0 if self.failure is None else 1


def _close_database_connections():
    # migrate pudo abrir SQLite en este hilo; Windows no deja apartar un archivo abierto.
    try:
        from django.conf import settings
        from django.db import connections

        if settings.configured:
            connections.close_all()
    except Exception:
        pass


def _screens(webview):
    try:
        return list(webview.screens)
    except Exception:
        return []
