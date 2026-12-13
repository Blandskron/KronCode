import logging
import math
import os
import time
from dataclasses import dataclass
from pathlib import Path
from threading import Event, Lock, Thread
from typing import Callable

from apps.core.process_env import clean_subprocess_env


_LOG = logging.getLogger(__name__)
_TICK = 0.04
_WORKER_ENV = {"KRONCODE_DATA_DIR", "KRONCODE_TIME_ZONE", "LLAMA_API_KEY"}


@dataclass(frozen=True)
class ProcessStatus:
    pid: int | None
    exit_code: int | None
    restarts: int
    waiting_to_restart: bool


@dataclass
class _Service:
    argv: tuple[str, ...]
    cwd: Path
    env: dict[str, str]
    log_path: Path | None
    restart_limit: int
    heartbeat_timeout: float | None
    shutdown_request: Callable[[], None] | None
    process: object = None
    exit_code: int | None = None
    restarts: int = 0
    restart_at: float | None = None
    heartbeat_at: float = 0
    expired: bool = False


def _launch(service):
    if os.name == "nt":
        from .win32_job import JobProcess as launch
    else:
        from .posix_group import GroupProcess as launch

    path = service.log_path
    if path is not None and (
        path.is_symlink() or path.is_junction() or (path.exists() and not path.is_file())
    ):
        raise ValueError("El log del proceso debe ser un archivo local directo.")
    with (path or Path(os.devnull)).open("ab") as output:
        return launch(service.argv, service.cwd, service.env, output)


class ProcessSupervisor:
    """Un registro en memoria de árboles que pertenecen al launcher actual."""

    def __init__(self, *, backoff=0.25, max_backoff=4):
        if not (0 < backoff <= max_backoff < math.inf):
            raise ValueError("El intervalo de reinicio no es válido.")
        self._backoff = backoff
        self._max_backoff = max_backoff
        self._services: dict[str, _Service] = {}
        self._lock = Lock()
        self._shutdown_lock = Lock()
        self._closing = Event()
        self._monitor = Thread(target=self._watch, name="kroncode-process-monitor", daemon=True)
        self._monitor.start()

    def __enter__(self):
        return self

    def __exit__(self, *_exc):
        self.shutdown()

    def start(self, name, argv, *, cwd, log_path=None, environment=None,
              restart_limit=0, heartbeat_timeout=None, shutdown_request=None):
        if not isinstance(argv, (list, tuple)) or not argv or any(
            not isinstance(arg, str) or "\0" in arg for arg in argv
        ):
            raise ValueError("El proceso requiere una lista de argumentos explícitos.")
        executable = Path(argv[0])
        if not executable.is_absolute() or not executable.resolve(strict=True).is_file():
            raise ValueError("El ejecutable supervisado debe ser un archivo con ruta absoluta.")
        if os.name == "nt" and executable.suffix.lower() != ".exe":
            raise ValueError("En Windows se requiere un ejecutable .exe.")
        root = Path(cwd).resolve(strict=True)
        if not root.is_dir():
            raise ValueError("El directorio del proceso no es válido.")
        if type(restart_limit) is not int or restart_limit < 0:
            raise ValueError("El límite de reinicio no es válido.")
        if heartbeat_timeout is not None and not (0 < heartbeat_timeout < math.inf):
            raise ValueError("El plazo de heartbeat no es válido.")
        env = clean_subprocess_env()
        if environment:
            if not environment.keys() <= _WORKER_ENV:
                raise ValueError("La configuración de entorno contiene variables no autorizadas.")
            env.update(environment)
        path = Path(log_path) if log_path is not None else None
        service = _Service(
            tuple(argv), root, env, path, restart_limit, heartbeat_timeout, shutdown_request,
        )
        with self._lock:
            if self._closing.is_set() or name in self._services:
                raise RuntimeError("El supervisor está cerrado o ya registró ese nombre.")
            service.process = _launch(service)
            service.heartbeat_at = time.monotonic()
            self._services[name] = service
            return service.process.pid

    def adopt(self, name, process):
        """Custodiar un proceso que otro componente ya lanzó; el supervisor lo detiene al cerrar.

        `process` ofrece `pid`, `poll()`, `request_stop(grace)`, `force_stop()` y un `close()`
        idempotente. Un proceso adoptado nunca se reinicia.
        """
        if any(not hasattr(process, attribute) for attribute in ("pid", "poll", "request_stop", "force_stop", "close")):
            raise ValueError("El proceso adoptado no ofrece la interfaz de custodia.")
        service = _Service((), Path(), {}, None, 0, None, None, process=process, heartbeat_at=time.monotonic())
        with self._lock:
            if self._closing.is_set() or name in self._services:
                raise RuntimeError("El supervisor está cerrado o ya registró ese nombre.")
            self._services[name] = service
            return process.pid

    def release(self, name):
        """Dejar de custodiar un proceso adoptado sin detenerlo: su dueño lo cierra."""
        with self._lock:
            service = self._services.get(name)
            if service is not None and not service.argv:
                del self._services[name]

    def status(self, name):
        with self._lock:
            service = self._services[name]
            return ProcessStatus(
                service.process.pid if service.process is not None else None,
                service.exit_code, service.restarts, service.restart_at is not None,
            )

    def heartbeat(self, name):
        with self._lock:
            service = self._services[name]
            if service.process is not None and not service.expired:
                service.heartbeat_at = time.monotonic()

    def _schedule_restart(self, service):
        if service.restarts < service.restart_limit:
            delay = min(self._backoff * (2 ** min(service.restarts, 30)), self._max_backoff)
            service.restart_at = time.monotonic() + delay

    def _observe(self, service, now):
        if service.process is not None:
            code = service.process.poll()
            if code is not None:
                process, service.process = service.process, None
                service.exit_code = code
                process.close()
                self._schedule_restart(service)
            elif (service.heartbeat_timeout is not None and not service.expired
                  and now - service.heartbeat_at >= service.heartbeat_timeout):
                service.process.request_stop(0)
                service.expired = True
            return
        if service.restart_at is not None and now >= service.restart_at:
            service.restart_at = None
            service.restarts += 1
            try:
                service.process = _launch(service)
            except (OSError, RuntimeError, ValueError):
                _LOG.warning("No se pudo reiniciar un proceso supervisado.")
                self._schedule_restart(service)
            else:
                service.heartbeat_at = time.monotonic()
                service.expired = False

    def _watch(self):
        while not self._closing.wait(_TICK):
            with self._lock:
                if self._closing.is_set():
                    return
                now = time.monotonic()
                for service in self._services.values():
                    try:
                        self._observe(service, now)
                    except (OSError, RuntimeError, ValueError):
                        _LOG.warning("No se pudo comprobar o recoger un proceso supervisado.")

    def shutdown(self, grace=3):
        if not (0 <= grace <= 3):
            raise ValueError("El plazo de cierre debe estar entre cero y tres segundos.")
        with self._shutdown_lock:
            self._closing.set()
            self._monitor.join()
            with self._lock:
                active = [(service.process, service.shutdown_request) for service in self._services.values()
                          if service.process is not None]
                for service in self._services.values():
                    service.process = None
                    service.restart_at = None
            failures = []
            deadline = time.monotonic() + grace
            for process, request in active:
                try:
                    if request is not None:
                        request()
                    else:
                        process.request_stop(grace)
                except Exception as error:
                    failures.append(error)
            waiting = [process for process, _ in active]
            while waiting and time.monotonic() < deadline:
                remaining = []
                for process in waiting:
                    try:
                        if process.poll() is None:
                            remaining.append(process)
                    except (OSError, RuntimeError) as error:
                        failures.append(error)
                waiting = remaining
                if waiting:
                    time.sleep(_TICK)
            for process, _ in active:
                try:
                    if process.poll() is None:
                        process.force_stop()
                except (OSError, RuntimeError) as error:
                    failures.append(error)
                finally:
                    try:
                        process.close()
                    except (OSError, RuntimeError) as error:
                        failures.append(error)
            if failures:
                raise ExceptionGroup("Falló el cierre de procesos supervisados.", failures)
