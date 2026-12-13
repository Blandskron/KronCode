"""Terminal interactiva de un workspace, servida por WebSocket ASGI.

Abre una pseudo-terminal nativa (ConPTY con `pywinpty` en Windows, PTY POSIX con
`ptyprocess` en Linux y macOS) en la raíz del workspace. El protocolo es JSON:

- Cliente → servidor: `{"type": "input", "data": "..."}` y `{"type": "resize", "cols": N, "rows": N}`.
- Servidor → cliente: `{"type": "output", "data": "..."}` y, al terminar la shell,
  `{"type": "exit", "code": N}` seguido de un cierre normal.

Antes de aceptar se exigen el mismo origen exacto, una sesión autenticada (y, en
Desktop, la sesión de este arranque) y un workspace del usuario; esos rechazos no
llegan a aceptar la conexión. El exceso de sesiones (`4429`) y una shell que no
arranca (`1011`) se comunican tras aceptar, para que el navegador vea el código. Las lecturas del
PTY corren en hilos propios con tamaño acotado: no se lee más salida hasta que el
mensaje anterior se ha enviado.
"""

import asyncio
import codecs
import json
import logging
import os
import re
import shutil
import signal
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import suppress
from importlib import import_module
from itertools import count
from pathlib import Path
from threading import Lock
from types import SimpleNamespace
from urllib.parse import parse_qs

from asgiref.sync import sync_to_async
from django.conf import settings
from django.http.cookie import parse_cookie

_LOG = logging.getLogger(__name__)

MAX_SESSIONS = 8
CLOSE_NORMAL = 1000
CLOSE_UNAVAILABLE = 1011
CLOSE_BAD_MESSAGE = 4400
CLOSE_FORBIDDEN = 4403
CLOSE_NOT_FOUND = 4404
CLOSE_BUSY = 4429

_PATH = re.compile(r"/ws/projects/([1-9][0-9]{0,17})/terminal/")
_READ_SIZE = 16384
_READ_WAIT = 0.25
_POLL = 0.015
_MAX_MESSAGE = 65536
_COLUMNS = range(2, 1001)
_ROWS = range(1, 501)
_DEFAULT_SIZE = (80, 24)
_HIDDEN_PREFIXES = ("KRONCODE_", "DJANGO_", "_PYI_", "_MEI", "PYWINPTY_")
_HIDDEN_NAMES = {"LLAMA_API_KEY"}
_DESKTOP_MIDDLEWARE = "apps.accounts.desktop_auth.DesktopSessionMiddleware"


def shell_command(environ=None):
    """La shell interactiva del sistema como lista de argumentos con ruta absoluta."""
    environ = os.environ if environ is None else environ
    if os.name == "nt":
        path = environ.get("PATH", "")
        for name in ("pwsh.exe", "powershell.exe"):
            found = shutil.which(name, path=path)
            if found and Path(found).is_absolute() and Path(found).is_file():
                return [found, "-NoLogo"]
        system = Path(environ.get("SYSTEMROOT") or environ.get("WINDIR") or r"C:\Windows")
        for candidate in (environ.get("COMSPEC"), str(system / "System32" / "cmd.exe")):
            if candidate and Path(candidate).is_absolute() and Path(candidate).is_file():
                return [candidate]
        raise FileNotFoundError("No se encontró PowerShell ni CMD.")
    for candidate in (environ.get("SHELL"), "/bin/bash", "/bin/sh"):
        if candidate and os.path.isabs(candidate) and Path(candidate).is_file() and os.access(candidate, os.X_OK):
            # Como las terminales nativas de macOS, una shell de login recupera el PATH del usuario.
            return [candidate, "-l"] if sys.platform == "darwin" else [candidate]
    raise FileNotFoundError("No se encontró una shell POSIX.")


def terminal_environment(environ=None):
    """El entorno del usuario sin variables internas de KronCode ni del bundle."""
    source = dict(os.environ if environ is None else environ)
    if getattr(sys, "frozen", False):
        # PyInstaller guarda el valor del usuario en <NOMBRE>_ORIG y antepone sus bibliotecas.
        for name in ("LD_LIBRARY_PATH", "DYLD_LIBRARY_PATH"):
            original = source.pop(f"{name}_ORIG", None)
            if original is None:
                source.pop(name, None)
            else:
                source[name] = original
    env = {
        name: value for name, value in source.items()
        if name and "=" not in name and "\0" not in name and "\0" not in value
        and name.upper() not in _HIDDEN_NAMES and not name.upper().startswith(_HIDDEN_PREFIXES)
    }
    env["TERM"] = "xterm-256color"
    env["COLORTERM"] = "truecolor"
    return env


class _WindowsTerminal:
    """Shell bajo ConPTY y bajo un Job Object que cierra su árbol de procesos."""

    def __init__(self, argv, cwd, env, cols, rows):
        from winpty import PTY, WinptyError

        from .win32_job import JobCustody, children_receive_ctrl_c

        self._read_lock = Lock()
        self._write_lock = Lock()
        self._close_lock = Lock()
        self._closed = False
        self._exit_code = None
        self._errors = (WinptyError, OSError)
        self._pty = PTY(cols, rows)
        block = "\0".join(f"{name}={env[name]}" for name in sorted(env, key=str.casefold)) + "\0"
        arguments = " " + subprocess.list2cmdline(argv[1:]) if len(argv) > 1 else None
        try:
            with children_receive_ctrl_c():
                spawned = self._pty.spawn(argv[0], arguments, str(cwd), block)
            if not spawned:
                raise OSError("ConPTY no pudo iniciar la shell.")
            self.pid = self._pty.pid
            self._custody = JobCustody(self.pid)
        except BaseException:
            self._pty = None
            raise

    def read(self, timeout):
        """Texto disponible, `""` si no llegó nada a tiempo o `None` al terminar la shell."""
        deadline = time.monotonic() + timeout
        while True:
            with self._read_lock:
                if self._pty is None:
                    return None
                try:
                    # Se comprueba antes de leer para no perder la última salida de la shell.
                    alive = self._pty.isalive()
                    data = self._pty.read(_READ_SIZE, blocking=False)
                except self._errors:
                    return None
            if data:
                return data
            if not alive:
                return None
            if time.monotonic() >= deadline:
                return ""
            time.sleep(_POLL)

    def write(self, data):
        with self._write_lock:
            if self._pty is not None:
                # Si la shell terminó, la lectura informará la salida.
                with suppress(*self._errors):
                    self._pty.write(data)

    def resize(self, cols, rows):
        with self._write_lock:
            if self._pty is not None:
                with suppress(*self._errors):
                    self._pty.set_size(cols, rows)

    def poll(self):
        with self._close_lock:
            if self._closed:
                return self._exit_code
            return self._custody.poll()

    def request_stop(self, grace):
        self.force_stop()

    def force_stop(self):
        with self._close_lock:
            if not self._closed:
                self._custody.force_stop()

    def close(self):
        with self._close_lock:
            if self._closed:
                return
            self._closed = True
            try:
                self._custody.force_stop()
                self._exit_code = self._custody.poll()
            finally:
                try:
                    self._custody.close()
                finally:
                    # Sin la referencia, pywinpty cierra el pseudoconsole y su conhost.
                    with self._read_lock, self._write_lock:
                        self._pty = None


class _PosixTerminal:
    """Shell en un PTY POSIX, líder de su propia sesión y grupo de procesos."""

    def __init__(self, argv, cwd, env, cols, rows):
        from ptyprocess import PtyProcess

        self._read_lock = Lock()
        self._write_lock = Lock()
        self._close_lock = Lock()
        self._closed = False
        self._exit_code = None
        self._decoder = codecs.getincrementaldecoder("utf-8")(errors="replace")
        self._process = PtyProcess.spawn(argv, cwd=str(cwd), env=env, dimensions=(rows, cols))
        self.pid = self._process.pid
        self._fd = self._process.fd

    def read(self, timeout):
        import select

        with self._read_lock:
            if self._closed:
                return None
            try:
                if not select.select([self._fd], [], [], timeout)[0]:
                    return ""
                data = os.read(self._fd, _READ_SIZE)
            except OSError:
                # Linux informa EIO cuando el último proceso del terminal se cierra.
                data = b""
            if not data:
                return None
            return self._decoder.decode(data)

    def write(self, data):
        payload = data.encode("utf-8", errors="replace")
        with self._write_lock:
            while payload and not self._closed:
                try:
                    written = os.write(self._fd, payload)
                except OSError:
                    return
                payload = payload[written:]

    def resize(self, cols, rows):
        with self._write_lock:
            if not self._closed:
                with suppress(OSError):
                    self._process.setwinsize(rows, cols)

    def poll(self):
        with self._close_lock:
            if self._closed:
                return self._exit_code
            if self._process.isalive():
                return None
            return self._process.exitstatus if self._process.exitstatus is not None else 128 + (
                self._process.signalstatus or 0
            )

    def _signal(self, signum):
        try:
            os.killpg(self.pid, signum)
        except (ProcessLookupError, PermissionError):
            pass

    def request_stop(self, grace):
        with self._close_lock:
            if not self._closed:
                self._signal(signal.SIGHUP)

    def force_stop(self):
        with self._close_lock:
            if not self._closed:
                self._signal(signal.SIGKILL)

    def close(self):
        with self._close_lock:
            if self._closed:
                return
            self._signal(signal.SIGKILL)
            with self._read_lock, self._write_lock:
                self._closed = True
                try:
                    self._process.close(force=True)
                finally:
                    status = self._process.exitstatus
                    self._exit_code = status if status is not None else 128 + (self._process.signalstatus or 0)


def open_terminal(cwd, cols=_DEFAULT_SIZE[0], rows=_DEFAULT_SIZE[1], *, argv=None, environ=None):
    """Abrir una shell interactiva en `cwd`, un directorio ya validado."""
    if cols not in _COLUMNS or rows not in _ROWS:
        raise ValueError("El tamaño de la terminal no es válido.")
    root = Path(cwd)
    if not root.is_absolute() or not root.is_dir():
        raise ValueError("La terminal requiere un directorio absoluto existente.")
    argv = list(argv) if argv is not None else shell_command(environ)
    env = terminal_environment(environ)
    backend = _WindowsTerminal if os.name == "nt" else _PosixTerminal
    return backend(argv, root, env, cols, rows)


class TerminalManager:
    """Límite de sesiones simultáneas, hilos de E/S y custodia en el `ProcessSupervisor`."""

    def __init__(self, *, supervisor=None, max_sessions=MAX_SESSIONS, argv=None):
        if type(max_sessions) is not int or max_sessions < 1:
            raise ValueError("El límite de terminales no es válido.")
        self._supervisor = supervisor
        self._argv = argv
        self._available = max_sessions
        self._lock = Lock()
        self._names = count(1)
        # Cada sesión usa a la vez un hilo de lectura y otro de escritura.
        self.executor = ThreadPoolExecutor(max_workers=max_sessions * 2 + 1, thread_name_prefix="kroncode-terminal")

    def reserve(self):
        with self._lock:
            if self._available == 0:
                return False
            self._available -= 1
            return True

    def release_slot(self):
        with self._lock:
            self._available += 1

    def open(self, cwd, cols, rows):
        terminal = open_terminal(cwd, cols, rows, argv=self._argv)
        name = f"terminal-{next(self._names)}"
        if self._supervisor is not None:
            try:
                self._supervisor.adopt(name, terminal)
            except BaseException:
                terminal.close()
                raise
        return name, terminal

    def close(self, name, terminal):
        try:
            terminal.close()
        finally:
            if self._supervisor is not None:
                self._supervisor.release(name)


def _headers(scope, name):
    return [value.decode("latin-1") for key, value in scope.get("headers", ()) if key.lower() == name]


def _same_origin(scope):
    hosts, origins = _headers(scope, b"host"), _headers(scope, b"origin")
    return len(hosts) == 1 and len(origins) == 1 and origins[0] == f"http://{hosts[0]}"


def _initial_size(scope):
    query = parse_qs(scope.get("query_string", b"").decode("latin-1"))
    try:
        cols = int(query.get("cols", [_DEFAULT_SIZE[0]])[0])
        rows = int(query.get("rows", [_DEFAULT_SIZE[1]])[0])
    except ValueError:
        return _DEFAULT_SIZE
    return (cols, rows) if cols in _COLUMNS and rows in _ROWS else _DEFAULT_SIZE


@sync_to_async
def _authorize(scope, workspace_id):
    from django.contrib.auth import get_user

    from apps.accounts.desktop_auth import desktop_session_in_scope
    from apps.projects.models import Workspace
    from apps.projects.services import CanonicalPathGuard, FileSystemException

    cookies = parse_cookie("; ".join(_headers(scope, b"cookie")))
    key = cookies.get(settings.SESSION_COOKIE_NAME)
    if not key:
        return CLOSE_FORBIDDEN, None
    session = import_module(settings.SESSION_ENGINE).SessionStore(key)
    user = get_user(SimpleNamespace(session=session))
    if not (user.is_authenticated and user.is_active):
        return CLOSE_FORBIDDEN, None
    desktop = desktop_session_in_scope(scope)
    if desktop is None and _DESKTOP_MIDDLEWARE in settings.MIDDLEWARE:
        return CLOSE_FORBIDDEN, None
    if desktop is not None and not desktop.permits_session(session, user):
        return CLOSE_FORBIDDEN, None
    workspace = Workspace.objects.filter(pk=workspace_id, user=user).first()
    if workspace is None:
        return CLOSE_NOT_FOUND, None
    try:
        return 0, CanonicalPathGuard.resolve_root(workspace.root_path)
    except (FileSystemException, OSError):
        return CLOSE_NOT_FOUND, None


def _command(message):
    text = message.get("text")
    if not isinstance(text, str) or len(text) > _MAX_MESSAGE:
        return None
    try:
        payload = json.loads(text)
    except ValueError:
        return None
    if not isinstance(payload, dict):
        return None
    if payload.keys() == {"type", "data"} and payload["type"] == "input" and isinstance(payload["data"], str):
        return "input", payload["data"]
    if payload.keys() == {"type", "cols", "rows"} and payload["type"] == "resize":
        cols, rows = payload["cols"], payload["rows"]
        if type(cols) is int and type(rows) is int and cols in _COLUMNS and rows in _ROWS:
            return "resize", (cols, rows)
    return None


async def _send_json(send, payload):
    await send({"type": "websocket.send", "text": json.dumps(payload, ensure_ascii=False)})


def _exit_code(terminal, timeout=1.0):
    deadline = time.monotonic() + timeout
    while (code := terminal.poll()) is None and time.monotonic() < deadline:
        time.sleep(_POLL)
    return code


async def _bridge(terminal, receive, send, executor):
    loop = asyncio.get_running_loop()

    async def pump():
        while (chunk := await loop.run_in_executor(executor, terminal.read, _READ_WAIT)) is not None:
            if chunk:
                await _send_json(send, {"type": "output", "data": chunk})
        code = await loop.run_in_executor(executor, _exit_code, terminal)
        await _send_json(send, {"type": "exit", "code": code})
        await send({"type": "websocket.close", "code": CLOSE_NORMAL})

    output = asyncio.ensure_future(pump())
    receiving = None
    try:
        while True:
            receiving = asyncio.ensure_future(receive())
            done, _ = await asyncio.wait({receiving, output}, return_when=asyncio.FIRST_COMPLETED)
            if output in done:
                output.result()
                return
            message = receiving.result()
            if message["type"] == "websocket.disconnect":
                return
            if message["type"] != "websocket.receive":
                continue
            command = _command(message)
            if command is None:
                await send({"type": "websocket.close", "code": CLOSE_BAD_MESSAGE})
                return
            kind, value = command
            if kind == "input":
                await loop.run_in_executor(executor, terminal.write, value)
            else:
                await loop.run_in_executor(executor, terminal.resize, *value)
    except OSError:
        # El cliente se desconectó mientras se enviaba la salida.
        return
    finally:
        for task in (receiving, output):
            if task is not None and not task.done():
                task.cancel()
        await asyncio.gather(*(task for task in (receiving, output) if task is not None), return_exceptions=True)


async def _refuse(send, code):
    await send({"type": "websocket.accept"})
    await send({"type": "websocket.close", "code": code})


async def _serve(scope, receive, send, manager, workspace_id):
    if (await receive())["type"] != "websocket.connect":
        return
    if workspace_id is None:
        return await send({"type": "websocket.close", "code": CLOSE_NOT_FOUND})
    if not _same_origin(scope):
        return await send({"type": "websocket.close", "code": CLOSE_FORBIDDEN})
    status, root = await _authorize(scope, workspace_id)
    if status:
        return await send({"type": "websocket.close", "code": status})
    if not manager.reserve():
        # Tras aceptar, el navegador recibe el código y puede explicar el motivo.
        return await _refuse(send, CLOSE_BUSY)
    loop = asyncio.get_running_loop()
    try:
        try:
            name, terminal = await loop.run_in_executor(manager.executor, manager.open, root, *_initial_size(scope))
        except Exception:  # noqa: BLE001 - frontera: cualquier fallo del PTY cierra con 1011 y queda en el log.
            _LOG.warning("No se pudo abrir la terminal del workspace.", exc_info=True)
            return await _refuse(send, CLOSE_UNAVAILABLE)
        try:
            await send({"type": "websocket.accept"})
            await _bridge(terminal, receive, send, manager.executor)
        finally:
            # Protegido: una cancelación del servidor no debe dejar la shell viva.
            await asyncio.shield(loop.run_in_executor(manager.executor, manager.close, name, terminal))
    finally:
        manager.release_slot()


def terminal_router(application, *, supervisor=None, max_sessions=MAX_SESSIONS, argv=None):
    """Atender `/ws/projects/<id>/terminal/` y pasar el resto del tráfico HTTP a `application`."""
    manager = TerminalManager(supervisor=supervisor, max_sessions=max_sessions, argv=argv)

    async def route(scope, receive, send):
        if scope["type"] != "websocket":
            return await application(scope, receive, send)
        match = _PATH.fullmatch(scope.get("path", ""))
        await _serve(scope, receive, send, manager, int(match[1]) if match else None)

    route.terminals = manager
    return route
