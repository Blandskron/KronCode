"""Subprocesos de herramientas que se pueden cancelar y que mueren con todo su árbol.

`subprocess.run(timeout=…)` sólo termina al hijo directo: un `pytest -n` o un servidor lanzado por
las pruebas seguiría vivo. Aquí el proceso nace dentro del mismo contenedor que usa
`ProcessSupervisor` (Job Object con `KILL_ON_JOB_CLOSE` en Windows, grupo de procesos con
guardián en POSIX), y un timeout o una cancelación terminan el árbol completo.

La cancelación llega por `cancellation_scope(token)`: el worker del agente la abre alrededor de
cada herramienta y `run()` la consulta cada `_TICK` segundos.
"""

import os
import subprocess
import time
from contextlib import contextmanager
from contextvars import ContextVar
from pathlib import Path
from tempfile import NamedTemporaryFile

from apps.inference.cancellation import CancellationToken
from apps.projects.services import FileSystemException

_TICK = 0.04
_HEAD = _TAIL = 64 * 1024
_current: ContextVar[CancellationToken | None] = ContextVar("kroncode_tool_cancellation", default=None)


class ToolCancelled(FileSystemException):
    """La sesión se canceló o agotó su tiempo mientras la herramienta se ejecutaba."""

    def __init__(self):
        super().__init__("La herramienta se detuvo porque la sesión se canceló.")


@contextmanager
def cancellation_scope(token):
    reset = _current.set(token)
    try:
        yield token
    finally:
        _current.reset(reset)


def current_token():
    return _current.get()


def _launcher():
    if os.name == "nt":
        from .win32_job import JobProcess
        return JobProcess
    from .posix_group import GroupProcess
    return GroupProcess


def _read(path):
    """Salida combinada. Si es enorme, conserva el principio y el final, donde suelen estar los fallos."""
    size = path.stat().st_size
    with path.open("rb") as handle:
        if size <= _HEAD + _TAIL:
            data = handle.read()
        else:
            head = handle.read(_HEAD)
            handle.seek(size - _TAIL)
            data = head + f"\n… ({size - _HEAD - _TAIL} bytes omitidos) …\n".encode() + handle.read()
    return data.decode("utf-8", errors="replace")


def _discard(path):
    """Borra el log. Windows puede tardar en soltarlo, y ese error no debe ocultar un timeout."""
    for _ in range(25):
        try:
            path.unlink(missing_ok=True)
            return
        except PermissionError:
            time.sleep(_TICK)


def run(argv, *, cwd, env, timeout, shell=False, token=None, limits=None):
    """Como `subprocess.run(capture_output=True, text=True)`, con stdout y stderr juntos en `stdout`.

    Lanza `subprocess.TimeoutExpired` al agotar `timeout` y `ToolCancelled` si se cancela; en ambos
    casos el árbol de procesos ya terminó. `limits` (`memory`, `processes`) sólo existe en Windows.
    """
    if shell is not False:
        raise ValueError("Las herramientas no admiten shell.")
    argv = [str(arg) for arg in argv]
    if not Path(argv[0]).is_absolute():
        raise ValueError("El ejecutable requiere una ruta absoluta.")
    token = token or current_token()
    output = NamedTemporaryFile(prefix="kroncode-tool-", suffix=".log", delete=False)
    path = Path(output.name)
    process = None
    try:
        with output:
            options = {"limits": limits} if limits else {}
            process = _launcher()(argv, Path(cwd), dict(env), output, **options)
        deadline = time.monotonic() + timeout
        while (code := process.poll()) is None:
            if token is not None and token.cancelled:
                raise ToolCancelled()
            if time.monotonic() >= deadline:
                raise subprocess.TimeoutExpired(argv, timeout)
            time.sleep(_TICK)
        return subprocess.CompletedProcess(argv, code, _read(path), "")
    finally:
        if process is not None:
            # Termina lo que quede del árbol: también los nietos que el hijo dejó en marcha.
            process.close()
        _discard(path)
