"""Descargas de modelos que se pueden pausar y reanudar, también tras reiniciar KronCode.

Los bytes se escriben en `<archivo>.part`, y ese archivo es la única referencia del avance: al
reanudar se vuelve a calcular el SHA-256 de lo que hay en disco. El modelo sólo recibe su nombre
definitivo cuando coinciden el tamaño y el hash y la cabecera GGUF es segura.
"""

import errno
import hashlib
import logging
import os
import re
import shutil
import time
from collections import deque
from contextlib import contextmanager
from pathlib import PurePosixPath, PureWindowsPath
from threading import BoundedSemaphore, Event, RLock, Thread
from urllib.parse import urljoin, urlsplit

import httpx
from django.conf import settings
from django.db import DatabaseError, IntegrityError, OperationalError, connections, transaction
from django.utils import timezone

from apps.accounts.vault import VaultError, vault
from apps.inference.cancellation import CancellationToken
from apps.inference.exceptions import (
    AuthenticationProviderError, InferenceCancelledError, InferenceError, ModelNotFoundError,
    ProviderUnreachableError, RateLimitProviderError,
)
from apps.inference.http import is_loopback_url, open_response
from apps.models_registry.gguf_inspector import GGUFError, inspect_header
from apps.projects.services import CanonicalPathGuard, FileSystemException

from .models import DownloadTask


logger = logging.getLogger(__name__)

BLOCK = 2**20
DISK_MARGIN = 500 * 2**20
MAX_PARALLEL = 2
MAX_REDIRECTS = 5
SAVE_INTERVAL = 1.0
DATABASE_ATTEMPTS = 20
STOP_TIMEOUT = 10
# Sin datos durante este tiempo, la descarga queda en pausa.
READ_TIMEOUT = 60
TOKEN_HOST = "huggingface.co"

_REDIRECTS = (301, 302, 303, 307, 308)
_RANGE = re.compile(r"bytes (\d+)-(\d+)/(\d+)")
_NAME_FORBIDDEN = re.compile(r'[<>:"|?*\\\x00-\x1f\x7f]')
_Status = DownloadTask.Status


class DownloadError(Exception):
    """La operación no se puede hacer. El mensaje se puede mostrar tal cual."""


class _Interrupted(DownloadError):
    """Fallo pasajero: la descarga queda en pausa y conserva lo descargado."""


class _Corrupted(DownloadError):
    """Lo descargado no sirve y se elimina."""


# ------------------------------------------------------------------ Validación

def check_url(url, origin=None):
    """Aceptar HTTPS, o HTTP sólo en este equipo. `origin` es la dirección que redirige."""
    try:
        parts = urlsplit(url)
        host, _ = parts.hostname, parts.port
    except ValueError:
        raise DownloadError("La dirección de descarga no es válida.") from None
    local = is_loopback_url(url)
    if not host or parts.username is not None or not (parts.scheme == "https" or (parts.scheme == "http" and local)):
        raise DownloadError("La dirección de descarga debe usar HTTPS y no puede contener credenciales.")
    if origin is not None and local and not is_loopback_url(origin):
        raise DownloadError("El servidor redirige la descarga a una dirección de este equipo.")
    return url


def resolve_target(file_name):
    """Ruta definitiva dentro de la carpeta de modelos. Nunca fuera de ella."""
    parts = PurePosixPath(file_name).parts
    if (
        not parts or not file_name.lower().endswith(".gguf") or _NAME_FORBIDDEN.search(file_name)
        or any(part.startswith(".") or part != part.strip(" ").rstrip(".") or PureWindowsPath(part).is_reserved() for part in parts)
    ):
        raise DownloadError("El nombre del archivo de destino no es válido.")
    try:
        settings.LOCAL_PATHS.models.mkdir(mode=0o700, parents=True, exist_ok=True)
        return CanonicalPathGuard.resolve_in_directory(settings.LOCAL_PATHS.models, file_name)
    except (FileSystemException, OSError):
        raise DownloadError("El archivo de destino está fuera de la carpeta de modelos.") from None


def part_path(target):
    part = target.with_name(target.name + ".part")
    if part.is_symlink() or part.is_junction() or (part.exists() and not part.is_file()):
        raise DownloadError("El archivo parcial de la descarga no es un archivo normal.")
    return part


def _check_space(folder, needed):
    free = shutil.disk_usage(folder).free
    if free < needed + DISK_MARGIN:
        raise DownloadError(
            f"No hay espacio suficiente: faltan {(needed + DISK_MARGIN - free) / 2**30:.1f} GB "
            "para descargar el modelo.")


# -------------------------------------------------------------------- Descarga

class _Job:
    """Una descarga en curso en este proceso."""

    def __init__(self, task_id, downloaded=0, total=None):
        self.task_id = task_id
        self.token = CancellationToken()
        self.finished = Event()
        self.downloaded, self.total = downloaded, total
        self._samples = deque(maxlen=20)
        self._saved = 0.0

    def advance(self, downloaded):
        """Anotar el avance. Devuelve True cuando toca guardarlo en la base."""
        now = time.monotonic()
        self.downloaded = downloaded
        if not self._samples or now - self._samples[-1][0] >= 0.25:
            self._samples.append((now, downloaded))
        if now - self._saved < SAVE_INTERVAL:
            return False
        self._saved = now
        return True

    def speed(self):
        samples = list(self._samples)
        if len(samples) < 2 or time.monotonic() - samples[-1][0] > 5:
            return None
        (start, first), (end, last) = samples[0], samples[-1]
        return (last - first) / (end - start) if end > start else None


def _hash_part(part, token):
    """SHA-256 de lo que ya está en disco."""
    digest = hashlib.sha256()
    if part.exists():
        with part.open("rb") as stream:
            while block := stream.read(BLOCK):
                token.raise_if_cancelled()
                digest.update(block)
    return digest


def _fetch(task, job, part):
    """Completar el archivo parcial y devolver su SHA-256."""
    digest = _hash_part(part, job.token)
    offset = part.stat().st_size if part.exists() else 0
    if task.total_bytes is not None and offset > task.total_bytes:
        part.unlink()
        digest, offset = hashlib.sha256(), 0
    if task.total_bytes is not None and offset == task.total_bytes:
        job.advance(offset)
        return digest.hexdigest()

    with _open(task, job.token, offset) as response:
        if response.status_code == 206:
            match = _RANGE.fullmatch(response.headers.get("content-range", ""))
            if match is None or int(match[1]) != offset:
                raise DownloadError("El servidor devolvió un tramo distinto del pedido.")
            total = int(match[3])
        else:
            # El servidor ignora `Range` y envía el archivo entero: hay que empezar de nuevo.
            digest, offset = hashlib.sha256(), 0
            length = response.headers.get("content-length", "")
            if not (length.isascii() and length.isdecimal()):
                raise DownloadError("El servidor no informa el tamaño del archivo.")
            total = int(length)
        if task.total_bytes not in (None, total):
            raise _Corrupted("El archivo del servidor cambió de tamaño. Vuelve a iniciar la descarga.")
        _check_space(part.parent, total - offset)
        task.total_bytes = job.total = total
        _save(task, total_bytes=total, downloaded_bytes=offset)
        job.advance(offset)
        with part.open("ab" if offset else "wb", buffering=BLOCK) as stream:
            for block in response.iter_raw():
                job.token.raise_if_cancelled()
                offset += len(block)
                if offset > total:
                    raise _Corrupted("El servidor envió más datos de los anunciados.")
                stream.write(block)
                digest.update(block)
                if job.advance(offset):
                    _save_progress(task, offset)
            stream.flush()
            os.fsync(stream.fileno())
    if offset != total:
        raise _Interrupted("Se perdió la conexión. Reanuda la descarga para continuar.")
    return digest.hexdigest()


@contextmanager
def _open(task, token, offset):
    """Abrir la descarga siguiendo las redirecciones a mano: cada destino se valida."""
    secret = _credential(task)
    url = check_url(task.url)
    host = urlsplit(url).netloc
    for _ in range(MAX_REDIRECTS + 1):
        # Un servidor que comprime rompería los tramos y el hash.
        headers = {"Accept-Encoding": "identity"}
        if offset:
            headers["Range"] = f"bytes={offset}-"
        # La clave no debe llegar al servidor de archivos al que redirige el repositorio.
        if secret and urlsplit(url).netloc == host:
            headers["Authorization"] = f"Bearer {secret}"
        with open_response(
            "GET", url, headers=headers, token=token, timeout=READ_TIMEOUT,
            secrets=(secret,) if secret else (), accept=(200, 206, *_REDIRECTS),
        ) as response:
            if response.status_code not in _REDIRECTS:
                yield response
                return
            location = response.headers.get("location", "")
        if not location:
            break
        url = check_url(urljoin(url, location), origin=url)
    raise DownloadError("El servidor redirige la descarga demasiadas veces.")


def _credential(task):
    if not task.credential_ref:
        return ""
    if urlsplit(task.url).hostname != TOKEN_HOST and not is_loopback_url(task.url):
        raise DownloadError("La clave guardada sólo se puede usar con Hugging Face.")
    try:
        secret = vault.get(task.credential_ref)
    except VaultError as error:
        raise DownloadError(str(error)) from None
    if not secret:
        raise DownloadError("No se encontró la clave de Hugging Face en el llavero del sistema.")
    return secret


def _activate(task, part, target, digest):
    if digest != task.sha256:
        raise _Corrupted("El archivo descargado no coincide con su SHA-256 y se eliminó.")
    try:
        threats = inspect_header(part).template_threats
    except GGUFError as error:
        raise DownloadError(str(error)) from None
    if threats:
        raise DownloadError(f"La plantilla de chat del modelo no es segura: {', '.join(threats)}.")
    if target.exists():
        raise DownloadError("Ya existe un modelo con ese nombre.")
    os.replace(part, target)


def _register(task, target):
    """Añadir el modelo al catálogo. Un fallo no invalida la descarga: `scan` lo encuentra después."""
    from apps.models_registry.manager import register_download

    parts = urlsplit(task.url)
    source = "/".join(parts.path.split("/")[1:3]) if parts.hostname == TOKEN_HOST else ""
    try:
        _patiently(lambda: register_download(target, source=source[:200], sha256=task.sha256))
    except (GGUFError, DatabaseError):
        logger.warning("No se pudo registrar un modelo descargado.")


def _patiently(operation):
    """Repetir una operación si otra conexión tiene bloqueada la base de datos."""
    for attempt in range(DATABASE_ATTEMPTS):
        try:
            return operation()
        except OperationalError:
            if attempt + 1 == DATABASE_ATTEMPTS:
                raise
            time.sleep(0.05 * min(attempt + 1, 10))


def _save(task, **values):
    _patiently(lambda: DownloadTask.objects.filter(pk=task.pk).update(updated_at=timezone.now(), **values))


def _save_progress(task, downloaded):
    """El avance es informativo: al reanudar cuenta el archivo parcial, no este número."""
    try:
        DownloadTask.objects.filter(pk=task.pk).update(updated_at=timezone.now(), downloaded_bytes=downloaded)
    except OperationalError:
        pass


def _explain(error):
    """Convertir un fallo en `(estado, mensaje)`."""
    if isinstance(error, (_Interrupted, ProviderUnreachableError, RateLimitProviderError)):
        status = _Status.PAUSED
    else:
        status = _Status.FAILED
    if isinstance(error, DownloadError):
        message = str(error)
    elif isinstance(error, AuthenticationProviderError):
        message = "El repositorio exige una clave válida o aceptar su licencia en Hugging Face."
    elif isinstance(error, ModelNotFoundError):
        message = "El servidor no encontró el archivo."
    elif isinstance(error, (ProviderUnreachableError, httpx.HTTPError)):
        message = "Se perdió la conexión. Reanuda la descarga para continuar."
    elif isinstance(error, InferenceError):
        message = error.message
    elif isinstance(error, OSError) and error.errno in {errno.ENOSPC, errno.EDQUOT}:
        message = "El disco se llenó durante la descarga. Libera espacio y reanúdala."
    elif isinstance(error, OSError):
        message = "No se pudo escribir el archivo del modelo."
    else:
        message = "La descarga falló por un error interno."
        logger.error("Falló una descarga: %s", type(error).__name__)
    return status, message


class DownloadManager:
    """Controla las descargas de este proceso. El estado que sobrevive está en `DownloadTask`."""

    def __init__(self, threaded=True):
        self.threaded = threaded
        self._lock = RLock()
        self._jobs = {}
        self._slots = BoundedSemaphore(MAX_PARALLEL)
        self._recovered = False

    # ------------------------------------------------------------- Operaciones

    def create(self, user, *, url, file_name, sha256, total_bytes=None, credential_ref=""):
        """Registrar una descarga e iniciarla. `sha256` es obligatorio."""
        self._recover()
        sha256 = str(sha256).strip().lower()
        if not re.fullmatch(r"[0-9a-f]{64}", sha256):
            raise DownloadError("La descarga necesita el SHA-256 del archivo.")
        check_url(url)
        target = resolve_target(file_name)
        name = target.relative_to(settings.LOCAL_PATHS.models.resolve()).as_posix()
        if target.exists():
            raise DownloadError("Ya existe un modelo con ese nombre.")
        # En Windows y macOS, dos nombres que sólo cambian en mayúsculas son el mismo archivo.
        if DownloadTask.objects.filter(file_name__iexact=name).exclude(status__in=DownloadTask.FINISHED).exists():
            raise DownloadError("Ese modelo ya se está descargando.")
        task = DownloadTask(
            user=user, url=url, file_name=name, sha256=sha256, total_bytes=total_bytes, credential_ref=credential_ref)
        try:
            with transaction.atomic():
                _patiently(task.save)
        except IntegrityError:
            raise DownloadError("Ese modelo ya se está descargando.") from None
        self._launch(task)
        return task

    def pause(self, task):
        if not self._stop(task):
            raise DownloadError("La descarga no está en curso.")

    def resume(self, task):
        self._recover()
        task.refresh_from_db()
        if task.status not in {_Status.PAUSED, _Status.FAILED}:
            raise DownloadError("La descarga no se puede reanudar.")
        self._launch(task)

    def cancel(self, task):
        """Cancelar y borrar lo descargado."""
        self._recover()
        self._stop(task)
        with self._lock:
            task.refresh_from_db()
            if task.status in DownloadTask.FINISHED:
                if task.status == _Status.COMPLETED:
                    raise DownloadError("La descarga ya terminó.")
                return
            if task.pk in self._jobs:
                raise DownloadError("La descarga todavía se está deteniendo. Inténtalo de nuevo.")
            self._discard(task)
            _save(task, status=_Status.CANCELLED, downloaded_bytes=0, error_message="")

    def snapshot(self, user):
        """Estado de las descargas sin terminar y de las recientes, con velocidad y tiempo restante."""
        self._recover()
        return [self._describe(task) for task in _patiently(lambda: list(DownloadTask.objects.filter(user=user)[:50]))]

    # ----------------------------------------------------------------- Interno

    def _recover(self):
        """Dejar en pausa lo que estaba en curso cuando KronCode se cerró."""
        with self._lock:
            if self._recovered:
                return
            stale = DownloadTask.objects.filter(status__in=DownloadTask.ACTIVE).exclude(pk__in=self._jobs)
            _patiently(lambda: stale.update(
                status=_Status.PAUSED, error_message="KronCode se cerró durante la descarga."))
            self._recovered = True

    def _launch(self, task):
        with self._lock:
            if task.pk in self._jobs:
                raise DownloadError("La descarga ya está en curso.")
            _save(task, status=_Status.QUEUED, error_message="")
            job = self._jobs[task.pk] = _Job(task.pk, task.downloaded_bytes, task.total_bytes)
        if self.threaded:
            # Como hilo auxiliar no impide cerrar KronCode: la descarga se reanuda después.
            Thread(target=self._thread, args=(task.pk, job), name=f"download-{task.pk}", daemon=True).start()
        else:
            self._run(task.pk, job)
        task.refresh_from_db()

    def _thread(self, task_id, job):
        try:
            self._run(task_id, job)
        finally:
            connections.close_all()

    def _run(self, task_id, job):
        try:
            while not self._slots.acquire(timeout=0.1):
                job.token.raise_if_cancelled()
            try:
                self._download(_patiently(lambda: DownloadTask.objects.get(pk=task_id)), job)
            finally:
                self._slots.release()
        except (InferenceCancelledError, DownloadTask.DoesNotExist):
            pass
        finally:
            # Una interrupción deja el estado sin cerrar. `cancel` lo cambia después, si procede.
            open_task = DownloadTask.objects.filter(pk=task_id, status__in=DownloadTask.ACTIVE)
            try:
                _patiently(lambda: open_task.update(
                    status=_Status.PAUSED, downloaded_bytes=job.downloaded, updated_at=timezone.now()))
            except OperationalError:
                logger.error("No se pudo guardar el estado de una descarga.")
                self._recovered = False  # Se corrige en la próxima operación.
            finally:
                with self._lock:
                    self._jobs.pop(task_id, None)
                job.finished.set()

    def _download(self, task, job):
        part = None
        try:
            target = resolve_target(task.file_name)
            target.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
            part = part_path(target)
            job.token.raise_if_cancelled()
            _save(task, status=_Status.DOWNLOADING)
            digest = _fetch(task, job, part)
            _save(task, status=_Status.VERIFYING, downloaded_bytes=job.downloaded)
            job.token.raise_if_cancelled()
            _activate(task, part, target, digest)
            _register(task, target)
            _save(task, status=_Status.COMPLETED, completed_at=timezone.now(), error_message="")
        except Exception as error:
            # Al interrumpir se cierra el socket, y eso también llega aquí como error de red.
            job.token.raise_if_cancelled()
            status, message = _explain(error)
            if isinstance(error, _Corrupted):
                part.unlink(missing_ok=True)
                job.downloaded = 0
            _save(task, status=status, error_message=message, downloaded_bytes=job.downloaded)

    def _stop(self, task):
        with self._lock:
            job = self._jobs.get(task.pk)
        if job is None:
            return False
        job.token.cancel()
        if not job.finished.wait(STOP_TIMEOUT):
            raise DownloadError("La descarga todavía se está deteniendo. Inténtalo de nuevo.")
        task.refresh_from_db()
        return True

    @staticmethod
    def _discard(task):
        try:
            part_path(resolve_target(task.file_name)).unlink(missing_ok=True)
        except OSError:
            raise DownloadError("No se pudo borrar el archivo parcial.") from None

    def _describe(self, task):
        with self._lock:
            job = self._jobs.get(task.pk)
        downloaded, total, speed = task.downloaded_bytes, task.total_bytes, None
        if job is not None:
            downloaded, total, speed = job.downloaded, job.total or total, job.speed()
        remaining = None
        if speed and total and task.status == _Status.DOWNLOADING:
            remaining = round((total - downloaded) / speed)
        return {
            "id": task.pk, "file_name": task.file_name, "status": task.status,
            "status_label": task.get_status_display(), "error": task.error_message,
            "downloaded_bytes": downloaded, "total_bytes": total,
            "bytes_per_second": round(speed) if speed else None, "seconds_remaining": remaining,
        }


downloads = DownloadManager()
