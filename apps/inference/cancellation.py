"""Cancelación cooperativa de peticiones de inferencia."""

import logging
import threading
from contextlib import contextmanager
from uuid import uuid4

from .exceptions import InferenceCancelledError


logger = logging.getLogger(__name__)


class CancellationToken:
    """Señal de un solo uso, segura entre hilos.

    Las funciones registradas con `on_cancel` se ejecutan en el hilo que cancela. Un
    cliente asíncrono debe registrar `loop.call_soon_threadsafe` para volver a su bucle.
    """

    def __init__(self, request_id=None):
        self.request_id = request_id or uuid4().hex
        self._event = threading.Event()
        self._lock = threading.Lock()
        self._callbacks = {}

    @property
    def cancelled(self):
        return self._event.is_set()

    def wait(self, timeout=None):
        return self._event.wait(timeout)

    def raise_if_cancelled(self):
        if self.cancelled:
            raise InferenceCancelledError()

    def on_cancel(self, callback):
        """Registrar `callback` y devolver una función que lo retira."""
        key = object()
        with self._lock:
            if not self.cancelled:
                self._callbacks[key] = callback
                return lambda: self._discard(key)
        self._run(callback)
        return lambda: None

    def cancel(self):
        """Cancelar. Devuelve False si ya estaba cancelado."""
        with self._lock:
            if self.cancelled:
                return False
            self._event.set()
            callbacks = list(self._callbacks.values())
            self._callbacks.clear()
        for callback in callbacks:
            self._run(callback)
        return True

    def _discard(self, key):
        with self._lock:
            self._callbacks.pop(key, None)

    @staticmethod
    def _run(callback):
        # Un fallo al abortar un cliente no debe impedir que se aborten los demás.
        try:
            callback()
        except Exception as error:
            logger.warning("Falló una función de cancelación: %s", type(error).__name__)


class CancellationRegistry:
    """Peticiones en curso de este proceso, por `request_id`."""

    def __init__(self):
        self._lock = threading.Lock()
        self._tokens = {}

    @contextmanager
    def track(self, request_id=None):
        token = CancellationToken(request_id)
        with self._lock:
            if token.request_id in self._tokens:
                raise ValueError("Ya hay una petición en curso con ese identificador.")
            self._tokens[token.request_id] = token
        try:
            yield token
        finally:
            with self._lock:
                self._tokens.pop(token.request_id, None)

    def cancel(self, request_id):
        """Cancelar una petición en curso. Devuelve False si no existe o ya se canceló."""
        with self._lock:
            token = self._tokens.get(request_id)
        return token.cancel() if token else False


cancellations = CancellationRegistry()
