import errno
import os
import stat
from contextlib import contextmanager

import psutil


class InstanceActive(RuntimeError):
    """El bloqueo exclusivo pertenece a otro launcher."""


def _lock(file):
    if os.name == "nt":
        import msvcrt

        msvcrt.locking(file.fileno(), msvcrt.LK_NBLCK, 1)
    else:
        import fcntl

        fcntl.flock(file.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)


def _active_pid(file):
    try:
        file.seek(1)
        pid = int(file.read(32))
        if 0 < pid < 2**31 and psutil.pid_exists(pid):
            return pid
    except (ValueError, OSError):
        pass
    return None


@contextmanager
def instance_lock(path):
    if path.is_symlink() or path.is_junction() or (path.exists() and not path.is_file()):
        raise OSError("El bloqueo del launcher debe ser un archivo regular.")
    flags = os.O_RDWR | os.O_CREAT | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_BINARY", 0)
    descriptor = os.open(path, flags, 0o600)
    with os.fdopen(descriptor, "r+b", buffering=0) as file:
        if not stat.S_ISREG(os.fstat(file.fileno()).st_mode):
            raise OSError("El bloqueo del launcher debe ser un archivo regular.")
        try:
            _lock(file)
        except OSError as error:
            if error.errno not in {errno.EACCES, errno.EAGAIN, errno.EDEADLK}:
                raise
            pid = _active_pid(file)
            detail = f" (PID {pid})" if pid else ""
            raise InstanceActive(f"KronCode ya se está ejecutando{detail}.") from None
        # Byte cero reservado para el bloqueo en Windows. Al cerrar se libera el bloqueo del SO.
        file.seek(1)
        file.write(f"{os.getpid()}\n".encode("ascii"))
        file.truncate()
        yield
