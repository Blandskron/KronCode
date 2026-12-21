"""Guardián separado del grupo para cerrar y recoger sus procesos en POSIX."""

import ctypes
import os
import select
import signal
import subprocess
import sys
import time
from pathlib import Path


_HELPER = str(Path(__file__).resolve())
_ON_PARENT_EXIT = 0.25
_POLL_INTERVAL = 0.03


def _command(mode, *arguments):
    """Relanza este archivo. En el bundle no hay `python`: KronCode atiende `--process-guard`."""
    entry = ["--process-guard"] if getattr(sys, "frozen", False) else [_HELPER]
    return [sys.executable, *entry, mode, *arguments]


def _forget_bundle():
    """El arranque de PyInstaller apunta a sus bibliotecas: un programa del sistema no debe heredarlas."""
    original = os.environ.pop("LD_LIBRARY_PATH_ORIG", None)
    if original is None:
        os.environ.pop("LD_LIBRARY_PATH", None)
    else:
        os.environ["LD_LIBRARY_PATH"] = original
    for name in [name for name in os.environ if name.startswith("_PYI_")]:
        del os.environ[name]


def _linux_control(option, value):
    libc = ctypes.CDLL(None, use_errno=True)
    if libc.prctl(option, value, 0, 0, 0) != 0:
        error = ctypes.get_errno()
        raise OSError(error, os.strerror(error))


def _signal_group(pid, signum):
    try:
        os.killpg(pid, signum)
    except ProcessLookupError:
        return False
    return True


def _control(timeout):
    if select.select([0], [], [], timeout)[0]:
        message = os.read(0, 64)
        return float(message.splitlines()[0]) if message else _ON_PARENT_EXIT
    return None


def _reap_descendants(child):
    if child.poll() is None:
        return
    while True:
        try:
            pid, _ = os.waitpid(-1, os.WNOHANG)
        except ChildProcessError:
            return
        if not pid:
            return


def _stop_group(child, grace):
    _signal_group(child.pid, signal.SIGTERM)
    deadline = time.monotonic() + grace
    while time.monotonic() < deadline:
        _reap_descendants(child)
        if not _signal_group(child.pid, 0):
            return
        time.sleep(_POLL_INTERVAL)
    _signal_group(child.pid, signal.SIGKILL)
    child.wait(timeout=1)
    deadline = time.monotonic() + 1
    while time.monotonic() < deadline:
        _reap_descendants(child)
        if not _signal_group(child.pid, 0):
            return
        time.sleep(_POLL_INTERVAL)


def _guard(argv):
    if sys.platform == "linux":
        _linux_control(36, 1)  # PR_SET_CHILD_SUBREAPER
        argv = _command("exec", str(os.getpid()), *argv)
    if _control(0) is not None:
        return 1
    child = subprocess.Popen(
        argv, stdin=subprocess.DEVNULL, stdout=sys.stderr, stderr=sys.stderr,
        start_new_session=True, close_fds=True, shell=False,
    )
    try:
        print(child.pid, flush=True)
        while child.poll() is None:
            grace = _control(_POLL_INTERVAL)
            if grace is not None:
                _stop_group(child, grace)
                return 0
        return child.returncode if child.returncode >= 0 else 128 - child.returncode
    finally:
        # También elimina descendientes si el proceso principal salió por sí solo.
        if _signal_group(child.pid, 0):
            _stop_group(child, _ON_PARENT_EXIT)


def _exec(parent_pid, argv):
    _linux_control(1, int(signal.SIGKILL))  # PR_SET_PDEATHSIG
    if os.getppid() != parent_pid:
        return 1
    os.execv(argv[0], argv)


class GroupProcess:
    def __init__(self, argv, cwd, env, output):
        self._guardian = subprocess.Popen(
            _command("guard", *argv), cwd=cwd, env=env,
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=output,
            start_new_session=True, close_fds=True, shell=False,
        )
        try:
            if not select.select([self._guardian.stdout], [], [], 8)[0]:
                raise TimeoutError("El guardián POSIX no confirmó el arranque.")
            self.pid = int(self._guardian.stdout.readline())
        except (OSError, ValueError):
            self.close()
            raise RuntimeError("El guardián POSIX no pudo lanzar el proceso.") from None
        finally:
            self._guardian.stdout.close()

    def poll(self):
        return self._guardian.poll()

    def request_stop(self, grace):
        try:
            self._guardian.stdin.write(f"{grace}\n".encode("ascii"))
            self._guardian.stdin.flush()
        except BrokenPipeError:
            pass

    def force_stop(self):
        if self.poll() is None:
            _signal_group(self.pid, signal.SIGKILL)

    def close(self):
        try:
            self._guardian.stdin.close()
        except BrokenPipeError:
            pass
        try:
            self._guardian.wait(timeout=3)
        except subprocess.TimeoutExpired:
            if hasattr(self, "pid"):
                self.force_stop()
            self._guardian.kill()
            self._guardian.wait()
            raise TimeoutError("El guardián POSIX no se detuvo.")


def main(argv):
    if getattr(sys, "frozen", False):
        _forget_bundle()
    if argv[0] == "guard":
        return _guard(argv[1:])
    return _exec(int(argv[1]), argv[2:])


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
