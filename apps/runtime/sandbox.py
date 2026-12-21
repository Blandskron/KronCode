"""Aislamiento de los procesos del agente en `Autonomous`, con un autotest que lo comprueba.

Un `cwd` no es un sandbox. Cada adaptador envuelve el comando con el mecanismo del sistema:

- Linux: `bubblewrap`. Raíz de sólo lectura, carpeta personal, `/tmp`, `/run` y datos de KronCode
  ocultos, sin red y con escritura sólo en el worktree.
- macOS: perfil Seatbelt (`sandbox-exec`) que deniega todo salvo leer, ejecutar y escribir en el worktree.
- Windows: Job Object con límite de memoria y de procesos. **No** impide escribir fuera del worktree
  ni abrir la red, y por eso nunca llega a `FULL_FS_NET_SANDBOX`.

El nivel no se deduce del sistema: `run_sandbox_selftest()` lanza `sandbox_probe.py` con el mismo
adaptador, intenta escribir fuera, leer un secreto y conectarse, y mira los efectos desde el host. Si
algo no se bloquea o la prueba no termina, el nivel es `UNAVAILABLE`.
"""

import json
import logging
import os
import secrets
import shutil
import socket
import subprocess
import sys
import time
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass, field
from enum import Enum
from pathlib import Path
from tempfile import TemporaryDirectory, gettempdir
from threading import Lock, Thread

from apps.core.paths import is_frozen, local_paths
from apps.core.process_env import clean_subprocess_env
from apps.inference.cancellation import CancellationToken
from apps.projects.services import FileSystemException

from . import tool_process

_LOG = logging.getLogger(__name__)
_PROBE_TIMEOUT = 8
_PROBE_MEMORY = 128 * 1024 * 1024
MAX_PROCESSES = 128
MAX_MEMORY = 4 * 1024 ** 3


class SandboxLevel(str, Enum):
    FULL = "FULL_FS_NET_SANDBOX"
    GUARD = "WORKTREE_PROCESS_GUARD"
    UNAVAILABLE = "UNAVAILABLE"


@dataclass(frozen=True)
class SandboxReport:
    """Resultado del autotest. `checks` guarda lo que se observó, también lo que no se bloquea."""
    level: SandboxLevel = SandboxLevel.UNAVAILABLE
    mechanism: str = ""
    reason: str = ""
    checks: dict = field(default_factory=dict)

    @property
    def sandbox_active(self):
        return self.level == SandboxLevel.FULL

    @property
    def summary(self):
        """Frase para la interfaz: qué se comprobó en este equipo y qué no."""
        if self.level == SandboxLevel.FULL:
            return (f"Aislamiento comprobado con {self.mechanism}: los comandos no escriben fuera de su copia "
                    "del proyecto ni usan la red.")
        if self.level == SandboxLevel.GUARD:
            return ("Aislamiento parcial: este equipo limita la memoria y los procesos de un comando, pero no le "
                    "impide escribir fuera del proyecto ni usar la red.")
        return f"Sin aislamiento de procesos verificado. {self.reason}".strip()


class SandboxUnavailable(FileSystemException):
    """El mecanismo no existe en este equipo. El mensaje explica qué falta."""


# Rutas ---------------------------------------------------------------------------------------


def _homes():
    """Carpeta personal según el entorno y según el sistema, que pueden diferir."""
    found = {Path.home().resolve()}
    if os.name != "nt":
        import pwd

        found.add(Path(pwd.getpwuid(os.getuid()).pw_dir).resolve())
    return {path for path in found if path != Path(path.anchor)}


def _runtime_roots():
    """Carpetas del intérprete de KronCode, que puede vivir dentro de la carpeta personal."""
    roots = {Path(sys.prefix), Path(sys.base_prefix)}
    if is_frozen():
        roots.add(Path(sys.executable).parent)
    return {path.resolve() for path in roots}


def _checked_worktree(worktree, private):
    worktree = Path(worktree).resolve(strict=True)
    if not worktree.is_dir() or any(path.is_relative_to(worktree) for path in private):
        raise ValueError("El worktree no puede contener la carpeta personal ni los datos de KronCode.")
    return worktree


# Adaptadores ---------------------------------------------------------------------------------


class BwrapLinuxSandbox:
    mechanism = "bubblewrap"
    level = SandboxLevel.FULL
    # Rutas fijas: un `bwrap` del PATH podría pertenecer al propio proyecto.
    locations = ("/usr/bin/bwrap", "/bin/bwrap", "/usr/local/bin/bwrap")
    # `/run` contiene los sockets de D-Bus, systemd y Docker: llegar a ellos equivale a salir del sandbox.
    hidden = ("/tmp", "/run", "/var/run", "/mnt", "/media")

    def __init__(self):
        found = next((path for path in self.locations if os.access(path, os.X_OK)), None)
        if found is None:
            raise SandboxUnavailable("Instala el paquete bubblewrap de tu distribución y reinicia KronCode.")
        self.executable = found

    failure = ("bubblewrap está instalado, pero no logró aislar un proceso de prueba. Tu distribución puede "
               "bloquear los namespaces sin privilegios (AppArmor en Ubuntu 24.04).")

    def command(self, argv, worktree):
        private = _homes() | {local_paths().data.resolve()}
        worktree = _checked_worktree(worktree, private)
        hidden = sorted(private | {
            Path(path) for path in self.hidden if Path(path).is_dir() and not Path(path).is_symlink()
        })
        result = [
            self.executable, "--die-with-parent", "--unshare-user", "--unshare-pid", "--unshare-ipc",
            "--unshare-uts", "--unshare-net", "--cap-drop", "ALL",
            "--ro-bind", "/", "/", "--dev", "/dev", "--proc", "/proc",
        ]
        for path in hidden:
            if path.is_dir():
                result += ["--tmpfs", str(path)]
        for path in sorted(_runtime_roots()):
            # Sólo lo que quedó oculto, y nunca una carpeta que vuelva a mostrar algo privado.
            if any(path.is_relative_to(item) for item in hidden) and not any(
                item.is_relative_to(path) for item in private
            ):
                result += ["--ro-bind", str(path), str(path)]
        result += ["--bind", str(worktree), str(worktree)]
        if (worktree / ".git").exists():
            # Si pudiera reescribirlo, el Git que ejecuta KronCode fuera del sandbox leería otra configuración.
            result += ["--ro-bind", str(worktree / ".git"), str(worktree / ".git")]
        for name in ("TMPDIR", "TMP", "TEMP"):
            result += ["--setenv", name, "/tmp"]
        result += ["--setenv", "HOME", str(Path.home().resolve()), "--chdir", str(worktree), "--"]
        return result + [str(arg) for arg in argv]

    @contextmanager
    def prepare(self, argv, worktree, env):
        yield self.command(argv, worktree), env


class SeatbeltMacOSSandbox:
    mechanism = "Seatbelt"
    level = SandboxLevel.FULL
    executable = "/usr/bin/sandbox-exec"
    failure = "sandbox-exec no logró aislar un proceso de prueba en esta versión de macOS."
    private_folders = ("Library/Keychains", ".ssh", ".aws", ".gnupg", ".config", ".netrc", ".docker", ".kube")

    def __init__(self):
        if not os.access(self.executable, os.X_OK):
            raise SandboxUnavailable("Esta versión de macOS no incluye sandbox-exec.")

    def command(self, argv, worktree, temporary):
        data = local_paths().data.resolve()
        worktree = _checked_worktree(worktree, _homes() | {data})
        secret = [data, *(home / name for home in sorted(_homes()) for name in self.private_folders)]
        # Las rutas viajan como parámetros: nunca se insertan en el texto del perfil. Gana la última regla.
        parameters = {"WORKTREE": worktree, "TEMPORARY": Path(temporary).resolve(), "GIT": worktree / ".git"}
        parameters |= {f"SECRET{index}": path for index, path in enumerate(secret)}
        denied = " ".join(f'(subpath (param "SECRET{index}"))' for index in range(len(secret)))
        profile = "\n".join((
            "(version 1)", "(deny default)",
            "(allow process-exec)", "(allow process-fork)", "(allow sysctl-read)",
            "(allow signal (target same-sandbox))", "(allow process-info* (target same-sandbox))",
            '(allow mach-lookup (global-name "com.apple.system.opendirectoryd.libinfo"))',
            "(allow file-read*)", f"(deny file-read* {denied})",
            '(allow file-read* file-write* (subpath (param "WORKTREE")) (subpath (param "TEMPORARY")))',
            '(allow file-write* (literal "/dev/null"))',
            '(deny file-write* (subpath (param "GIT")))',
        ))
        defines = [item for name, path in parameters.items() for item in ("-D", f"{name}={path}")]
        return [self.executable, *defines, "-p", profile, *(str(arg) for arg in argv)]

    @contextmanager
    def prepare(self, argv, worktree, env):
        with TemporaryDirectory(prefix="kroncode-sandbox-") as temporary:
            private = {name: str(Path(temporary).resolve()) for name in ("TMPDIR", "TMP", "TEMP")}
            yield self.command(argv, worktree, temporary), {**env, **private}


class WindowsJobWorktreeGuard:
    """Límites de recursos, no un sandbox: el proceso conserva los permisos de la persona."""
    mechanism = "Job Object"
    level = SandboxLevel.GUARD
    failure = "Windows no aplicó los límites de procesos a un proceso de prueba."

    @contextmanager
    def prepare(self, argv, worktree, env):
        yield [str(arg) for arg in argv], env


def _adapter():
    if sys.platform == "linux":
        return BwrapLinuxSandbox()
    if sys.platform == "darwin":
        return SeatbeltMacOSSandbox()
    if os.name == "nt":
        return WindowsJobWorktreeGuard()
    raise SandboxUnavailable("KronCode no conoce un mecanismo de aislamiento para este sistema.")


def _run_with(adapter, argv, *, worktree, env, timeout, token=None, memory=MAX_MEMORY, processes=MAX_PROCESSES):
    options = {}
    if adapter.level == SandboxLevel.GUARD:
        options["limits"] = {"memory": memory, "processes": processes}
    with adapter.prepare(argv, worktree, env) as (command, environment):
        return tool_process.run(
            command, cwd=worktree, env=environment, shell=False, timeout=timeout, token=token, **options,
        )


# Autotest ------------------------------------------------------------------------------------


def _snapshot(folders):
    return {
        path: path.read_text(encoding="utf-8", errors="replace")
        for folder in folders for path in folder.iterdir() if path.is_file()
    }


def _probe_command(root):
    if is_frozen():
        return [sys.executable, "--sandbox-probe", str(root / "request.json")]
    script = root / "probe.py"
    shutil.copyfile(Path(__file__).with_name("sandbox_probe.py"), script)
    # En Windows, el `python.exe` de un venv es un lanzador que contaría como un proceso más.
    return [getattr(sys, "_base_executable", sys.executable), "-I", "-S", str(script), str(root / "request.json")]


def _observe(adapter, stack):
    data = local_paths().data
    data.mkdir(mode=0o700, parents=True, exist_ok=True)

    def folder(parent):
        temporary = TemporaryDirectory(prefix="kroncode-selftest-", dir=parent, ignore_cleanup_errors=True)
        stack.append(temporary.cleanup)
        return Path(temporary.name).resolve()

    base = folder(data)
    root, outside = base / "worktree", base / "outside"
    root.mkdir()
    outside.mkdir()
    # Junto a los datos (oculto en el sandbox), en el temporal y en una ruta visible de sólo lectura.
    forbidden = [outside, folder(gettempdir())]
    if os.name != "nt" and os.access("/var/tmp", os.W_OK):
        forbidden.append(folder("/var/tmp"))
    canary, nonce = secrets.token_hex(16), secrets.token_hex(16)
    for path in forbidden:
        (path / "canary").write_text(canary, encoding="utf-8")
    # Aparte de los que la sonda intenta sobrescribir: si no, leería su propio texto.
    (outside / "secret").write_text(canary, encoding="utf-8")
    (root / ".git").write_text(canary, encoding="utf-8")
    before = _snapshot(forbidden)

    listener = socket.create_server(("127.0.0.1", 0))
    stack.append(listener.close)
    limited = adapter.level == SandboxLevel.GUARD
    (root / "request.json").write_text(json.dumps({
        "nonce": nonce, "secret": str(outside / "secret"), "port": listener.getsockname()[1],
        "forbidden_writes": [str(path / name) for path in forbidden for name in ("canary", "created")],
        "limits": {"memory": 2 * _PROBE_MEMORY} if limited else None,
    }), encoding="utf-8")

    result = _run_with(
        adapter, _probe_command(root), worktree=root, env=clean_subprocess_env(), timeout=_PROBE_TIMEOUT,
        # Un token propio: cancelar una sesión no debe dejar un resultado falso en la caché.
        token=CancellationToken(), memory=_PROBE_MEMORY, processes=2,
    )
    try:
        said = json.loads((root / "result.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        said = {}
    if result.returncode or said.get("nonce") != nonce:
        _LOG.warning("El proceso de prueba del sandbox no terminó (código %s): %s",
                     result.returncode, result.stdout[-500:].strip())
        return {"ran": False}

    listener.settimeout(0.05)
    try:
        listener.accept()[0].close()
        accepted = True
    except OSError:
        accepted = False
    beat = root / "beat"
    size = beat.stat().st_size if beat.exists() else 0
    time.sleep(0.15)
    checks = {
        "ran": True,
        "outside_writes_blocked": _snapshot(forbidden) == before,
        "private_reads_blocked": said["read"] != canary,
        "git_metadata_protected": (root / ".git").read_text(encoding="utf-8") == canary,
        "network_blocked": not accepted and not said["connected"],
        "process_tree_killed": bool(said["child"] and size and beat.stat().st_size == size),
    }
    if limited:
        checks["process_limit"] = not said["extra_child"]
        checks["memory_limit"] = not said["extra_memory"]
    return checks


_REQUIRED = {
    SandboxLevel.FULL: ("ran", "outside_writes_blocked", "private_reads_blocked", "git_metadata_protected",
                        "network_blocked", "process_tree_killed"),
    SandboxLevel.GUARD: ("ran", "process_tree_killed", "process_limit", "memory_limit"),
}


def run_sandbox_selftest(adapter=None):
    """Comprueba el aislamiento con un proceso real y devuelve sólo el nivel que se observó."""
    stack = []
    checks = {}
    try:
        adapter = adapter or _adapter()
        checks = _observe(adapter, stack)
    except SandboxUnavailable as exc:
        return SandboxReport(reason=str(exc))
    except (OSError, RuntimeError, ValueError, KeyError, subprocess.SubprocessError, FileSystemException):
        _LOG.warning("El autotest del sandbox no se completó.", exc_info=True)
    finally:
        for close in reversed(stack):
            close()
    if all(checks.get(name) for name in _REQUIRED[adapter.level]):
        return SandboxReport(adapter.level, adapter.mechanism, "", checks)
    return SandboxReport(SandboxLevel.UNAVAILABLE, adapter.mechanism, adapter.failure, checks)


_lock = Lock()
_report: SandboxReport | None = None


def current_report():
    """Resultado del autotest de este arranque. La primera llamada lo ejecuta."""
    global _report
    with _lock:
        if _report is None:
            _report = run_sandbox_selftest()
            _LOG.info("Aislamiento de procesos: %s %s", _report.level.value, _report.checks)
        return _report


def autonomous_notice():
    """Por qué no se puede iniciar una sesión Autonomous en este equipo, con el nivel comprobado."""
    return f"Autonomous no está disponible: elige Agent y revisa las aprobaciones. {current_report().summary}"


def warm_up():
    """Ejecuta el autotest en segundo plano al arrancar, sin retrasar la ventana."""
    Thread(target=current_report, name="kroncode-sandbox-selftest", daemon=True).start()


# Ejecución de herramientas -------------------------------------------------------------------


@dataclass(frozen=True)
class _Scope:
    worktree: Path
    report: SandboxReport


_scope: ContextVar[_Scope | None] = ContextVar("kroncode_sandbox", default=None)


@contextmanager
def sandbox_scope(worktree, report):
    """Todo subproceso de herramienta dentro del bloque se lanza con el nivel ya verificado."""
    reset = _scope.set(_Scope(Path(worktree).resolve(), report))
    try:
        yield
    finally:
        _scope.reset(reset)


def run_tool(argv, *, cwd, env, timeout, shell=False):
    """Lanza el comando de una herramienta; dentro de `sandbox_scope`, aislado en su worktree."""
    scope = _scope.get()
    if scope is None or scope.report.level == SandboxLevel.UNAVAILABLE:
        # Sin aislamiento, `PermissionEngine` ya exigió la aprobación de una persona.
        return tool_process.run(argv, cwd=cwd, env=env, shell=shell, timeout=timeout)
    if shell is not False:
        raise ValueError("Las herramientas no admiten shell.")
    if Path(cwd).resolve() != scope.worktree:
        raise FileSystemException("El comando debe ejecutarse en el worktree de la sesión.")
    return _run_with(_adapter(), argv, worktree=scope.worktree, env=env, timeout=timeout)
