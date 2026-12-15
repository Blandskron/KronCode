"""Vigilancia incremental de archivos con `watchdog` y *batching debounce* de 400 ms (`KC-06-T02`).

Diseñado para:
1. Filtrar tormentas (`git checkout`, `npm install`, `.kroncode-*`) *antes* de encolar rutas.
2. Agrupar ráfagas con un único hilo ligero por observador (`debounce_seconds=0.4`, `max_wait_seconds=2.0`)
   sin crear miles de `threading.Timer`.
3. Cerrar descriptores `ReadDirectoryChangesW` / `inotify` de forma determinista al cambiar de workspace
   o apagar KronCode, evitando carpetas bloqueadas en Windows.
"""

from __future__ import annotations

import atexit
import logging
import os
from pathlib import Path
from threading import Condition, Lock, Thread
import time
from typing import TYPE_CHECKING, Callable

from watchdog.events import FileMovedEvent, FileSystemEvent, FileSystemEventHandler
from watchdog.observers import Observer

from apps.projects.services import CanonicalPathGuard

from .index_store import SyncReport, sync_paths, sync_workspace_index, workspace_index_uuid
from .scanner import ALWAYS_EXCLUDED_DIRS

if TYPE_CHECKING:
    from apps.projects.models import Workspace

_LOG = logging.getLogger(__name__)
DEFAULT_DEBOUNCE_SECONDS = 0.4
DEFAULT_MAX_WAIT_SECONDS = 2.0

_TEMP_SUFFIXES = ("~", ".swp", ".swo", ".tmp", ".bak", "-wal", "-shm", "-journal")


def filter_watch_path(root: Path, raw_path: str | bytes) -> str | None:
    """Convierte una ruta de evento en ruta POSIX relativa si merece encolarse; si es ruido, devuelve `None`."""
    path_str = os.fsdecode(raw_path).replace("\\", "/")
    root_str = str(root).replace("\\", "/").rstrip("/")

    if os.name == "nt":
        if path_str.casefold() == root_str.casefold():
            return None
        prefix = root_str.casefold() + "/"
        if not path_str.casefold().startswith(prefix):
            return None
        rel = path_str[len(root_str) + 1:]
    else:
        if path_str == root_str:
            return None
        prefix = root_str + "/"
        if not path_str.startswith(prefix):
            return None
        rel = path_str[len(root_str) + 1:]

    rel = rel.strip("/")
    if not rel:
        return None

    parts = rel.split("/")
    for part in parts:
        cleaned_part = part.rstrip(" .").casefold()
        if not cleaned_part or cleaned_part == ".." or cleaned_part in ALWAYS_EXCLUDED_DIRS:
            return None

    leaf = parts[-1]
    leaf_lower = leaf.casefold()
    if leaf_lower.startswith(".kroncode-") or leaf_lower.endswith(_TEMP_SUFFIXES):
        return None

    return rel


class _DebouncedEventHandler(FileSystemEventHandler):
    def __init__(self, watcher: "WorkspaceIndexWatcher"):
        super().__init__()
        self._watcher = watcher

    def on_created(self, event: FileSystemEvent) -> None:
        if not event.is_directory:
            self._watcher._enqueue_raw(event.src_path)

    def on_modified(self, event: FileSystemEvent) -> None:
        if not event.is_directory:
            self._watcher._enqueue_raw(event.src_path)

    def on_deleted(self, event: FileSystemEvent) -> None:
        # También aceptamos carpetas borradas para que `sync_paths` purgue sus descendientes.
        self._watcher._enqueue_raw(event.src_path)

    def on_moved(self, event: FileMovedEvent) -> None:
        self._watcher._enqueue_raw(event.src_path)
        self._watcher._enqueue_raw(event.dest_path)


class WorkspaceIndexWatcher:
    """Observador `watchdog` de un workspace con agrupación diferencial y cierre síncrono."""

    def __init__(
        self,
        workspace: "Workspace",
        *,
        debounce_seconds: float = DEFAULT_DEBOUNCE_SECONDS,
        max_wait_seconds: float = DEFAULT_MAX_WAIT_SECONDS,
        on_sync: Callable[[SyncReport], None] | None = None,
    ):
        if debounce_seconds <= 0 or max_wait_seconds < debounce_seconds:
            raise ValueError("Los intervalos de debounce no son válidos.")
        self.workspace = workspace
        self.workspace_key = workspace_index_uuid(workspace)
        self.root = CanonicalPathGuard.workspace_root(workspace)
        self.debounce_seconds = float(debounce_seconds)
        self.max_wait_seconds = float(max_wait_seconds)
        self._on_sync = on_sync

        self._cond = Condition()
        self._pending: set[str] = set()
        self._first_event_at: float | None = None
        self._last_event_at: float | None = None
        self._stopping = False
        self._started = False

        self.ignored_events = 0
        self.enqueued_events = 0
        self.batches_processed = 0
        self.last_report: SyncReport | None = None

        self._observer: Observer | None = None
        self._worker: Thread | None = None

    @property
    def is_running(self) -> bool:
        return bool(
            self._started
            and not self._stopping
            and self._observer is not None
            and self._observer.is_alive()
        )

    def start(self, *, initial_sync: bool = False) -> SyncReport | None:
        report: SyncReport | None = None
        if initial_sync:
            report = sync_workspace_index(self.workspace)
            self.last_report = report

        with self._cond:
            if self._started:
                return report
            self._stopping = False
            self._started = True

        observer = Observer()
        observer.daemon = True
        handler = _DebouncedEventHandler(self)
        observer.schedule(handler, str(self.root), recursive=True)

        worker = Thread(
            target=self._loop,
            name=f"kroncode-idx-debounce-{self.workspace_key[:8]}",
            daemon=True,
        )
        self._observer = observer
        self._worker = worker
        observer.start()
        worker.start()
        return report

    def stop(self, timeout: float = 3.0) -> None:
        """Detiene `Observer` y worker liberando descriptores de carpeta en Windows."""
        with self._cond:
            if not self._started:
                return
            self._stopping = True
            self._pending.clear()
            self._cond.notify_all()

        observer, self._observer = self._observer, None
        worker, self._worker = self._worker, None

        if observer is not None:
            try:
                observer.unschedule_all()
            except Exception:
                pass
            try:
                observer.stop()
                if observer.ident is not None:
                    observer.join(timeout=timeout)
            except Exception:
                pass

        if worker is not None and worker.ident is not None:
            worker.join(timeout=timeout)

        with self._cond:
            self._started = False

    def __enter__(self) -> "WorkspaceIndexWatcher":
        self.start()
        return self

    def __exit__(self, *_exc) -> None:
        self.stop()

    def _enqueue_raw(self, raw_path: str | bytes) -> None:
        rel = filter_watch_path(self.root, raw_path)
        if rel is None:
            self.ignored_events += 1
            return
        now = time.monotonic()
        with self._cond:
            if self._stopping:
                return
            if not self._pending:
                self._first_event_at = now
            self._last_event_at = now
            self._pending.add(rel)
            self.enqueued_events += 1
            self._cond.notify()

    def _loop(self) -> None:
        while True:
            with self._cond:
                while not self._stopping and not self._pending:
                    self._cond.wait()
                if self._stopping:
                    return

                now = time.monotonic()
                assert self._last_event_at is not None and self._first_event_at is not None
                until_quiet = (self._last_event_at + self.debounce_seconds) - now
                until_cap = (self._first_event_at + self.max_wait_seconds) - now
                wait_for = min(until_quiet, until_cap)
                if wait_for > 0:
                    self._cond.wait(timeout=wait_for)
                    continue

                batch = sorted(self._pending)
                self._pending.clear()
                self._first_event_at = None
                self._last_event_at = None

            if not batch:
                continue

            try:
                report = sync_paths(self.workspace, batch)
                self.last_report = report
                self.batches_processed += 1
                if self._on_sync is not None:
                    self._on_sync(report)
            except Exception:
                _LOG.warning("Fallo al sincronizar lote incremental del índice del workspace.", exc_info=True)


class WorkspaceWatcherManager:
    """Gestor de ciclo de vida del observador activo para no acumular descriptores abiertos."""

    def __init__(self) -> None:
        self._lock = Lock()
        self._active: WorkspaceIndexWatcher | None = None

    @property
    def active_key(self) -> str | None:
        with self._lock:
            if self._active is not None and self._active.is_running:
                return self._active.workspace_key
            return None

    def activate(
        self,
        workspace: "Workspace",
        *,
        initial_sync: bool = False,
        debounce_seconds: float = DEFAULT_DEBOUNCE_SECONDS,
        on_sync: Callable[[SyncReport], None] | None = None,
    ) -> WorkspaceIndexWatcher:
        """Activa la vigilancia del workspace dado, cerrando antes el observador previo si es otro."""
        target_key = workspace_index_uuid(workspace)
        to_stop: WorkspaceIndexWatcher | None = None

        with self._lock:
            if self._active is not None:
                if self._active.workspace_key == target_key and self._active.is_running:
                    if initial_sync:
                        self._active.last_report = sync_workspace_index(workspace)
                    return self._active
                to_stop = self._active
                self._active = None

        if to_stop is not None:
            to_stop.stop()

        watcher = WorkspaceIndexWatcher(
            workspace,
            debounce_seconds=debounce_seconds,
            on_sync=on_sync,
        )
        watcher.start(initial_sync=initial_sync)

        old: WorkspaceIndexWatcher | None = None
        with self._lock:
            old = self._active
            self._active = watcher
        if old is not None and old is not watcher:
            old.stop()
        return watcher

    def stop_workspace(self, workspace: "Workspace") -> None:
        target_key = workspace_index_uuid(workspace)
        to_stop: WorkspaceIndexWatcher | None = None
        with self._lock:
            if self._active is not None and self._active.workspace_key == target_key:
                to_stop = self._active
                self._active = None
        if to_stop is not None:
            to_stop.stop()

    def stop_all(self) -> None:
        with self._lock:
            to_stop = self._active
            self._active = None
        if to_stop is not None:
            to_stop.stop()


watcher_manager = WorkspaceWatcherManager()
atexit.register(watcher_manager.stop_all)
