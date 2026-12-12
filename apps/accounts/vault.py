"""Claves de proveedores en el llavero del sistema. Nunca se guardan en SQLite ni en archivos."""

import hashlib
import os
from uuid import uuid4

from django.conf import settings


SERVICE = "KronCode Providers"
_MAX_LENGTH = 1024


class VaultError(Exception):
    """El llavero no está disponible o rechazó la operación. El mensaje nunca incluye la clave."""


def mask(secret):
    """Versión que se puede mostrar y guardar: `sk-…4f9a`."""
    return f"{secret[:3]}…{secret[-4:]}" if len(secret) >= 16 else "…"


class KeyringVaultService:
    def __init__(self, backend=None):
        self._backend = backend

    def _keyring(self):
        if self._backend is None:
            from desktop.config import _native_keyring

            self._backend = _native_keyring()
        return self._backend

    @staticmethod
    def _account(ref):
        # Dos instalaciones con datos distintos no comparten claves.
        identity = os.path.normcase(str(settings.LOCAL_PATHS.data))
        return f"{hashlib.sha256(os.fsencode(identity)).hexdigest()[:16]}:{ref}"

    def _call(self, operation, ref, *arguments):
        try:
            return getattr(self._keyring(), operation)(SERVICE, self._account(ref), *arguments)
        except Exception:
            # El texto del backend puede contener datos de la cuenta.
            raise VaultError("El llavero del sistema no está disponible.") from None

    def store(self, secret, ref=None):
        """Guardar o rotar una clave y devolver su referencia."""
        secret = secret.strip()
        if not 8 <= len(secret) <= _MAX_LENGTH or not all("!" <= character <= "~" for character in secret):
            raise ValueError("La clave no tiene un formato válido.")
        ref = ref or uuid4().hex
        self._call("set_password", ref, secret)
        if self._call("get_password", ref) != secret:
            raise VaultError("No se pudo confirmar la clave guardada en el llavero.")
        return ref

    def get(self, ref):
        return self._call("get_password", ref) if ref else None

    def delete(self, ref):
        if ref and self.get(ref) is not None:
            self._call("delete_password", ref)


vault = KeyringVaultService()
