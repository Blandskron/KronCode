"""Prueba de caja negra del ejecutable compilado en `dist/KronCode/`.

Se activa con `KRONCODE_FROZEN_SMOKE=1` después de `python packaging/build_bundle.py`.
Sin esa variable se omite: la suite normal no exige una compilación previa.
"""

import ctypes
import json
import os
import shutil
import socket
import sqlite3
import subprocess
import time
import unittest
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.request import ProxyHandler, build_opener

import psutil
from django.db.migrations.loader import MigrationLoader
from django.test import SimpleTestCase

from apps.core.db import persistent_journal_mode
from desktop.config import SERVICE, DesktopState, _account, _native_keyring


ROOT = Path(__file__).resolve().parents[2]
COMMAND = [str(ROOT / "dist" / "KronCode" / ("KronCode.exe" if os.name == "nt" else "KronCode"))]
TIMEOUT = 25
_PYTHON_NAMES = ("python", "python3", "py")
_PRIVATE_PREFIXES = ("PYTHON", "DJANGO_", "KRONCODE_", "LLM_", "VIRTUAL_ENV")


def clean_environment(data_dir):
    """Entorno del usuario sin Python accesible ni variables de desarrollo."""
    env = {name: value for name, value in os.environ.items() if not name.upper().startswith(_PRIVATE_PREFIXES)}
    env["PATH"] = os.pathsep.join(
        entry for entry in env.get("PATH", "").split(os.pathsep)
        if entry and not any(shutil.which(name, path=entry) for name in _PYTHON_NAMES)
    )
    env["KRONCODE_DATA_DIR"] = str(data_dir)
    return env


def wait_for(predicate, process, message, timeout=TIMEOUT):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        value = predicate()
        if value:
            return value
        if process.poll() is not None:
            raise AssertionError(f"{message} El proceso terminó con {process.returncode}.")
        time.sleep(0.1)
    raise AssertionError(message)


def visible_windows(pids):
    """Ventanas visibles de nivel superior de los procesos indicados, por título."""
    from ctypes import wintypes

    user32 = ctypes.WinDLL("user32", use_last_error=True)
    callback_type = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    user32.EnumWindows.argtypes = [callback_type, wintypes.LPARAM]
    user32.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
    user32.GetWindowTextW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
    user32.IsWindowVisible.argtypes = [wintypes.HWND]
    found = {}

    @callback_type
    def collect(handle, _):
        owner = wintypes.DWORD()
        user32.GetWindowThreadProcessId(handle, ctypes.byref(owner))
        if owner.value in pids and user32.IsWindowVisible(handle):
            title = ctypes.create_unicode_buffer(256)
            user32.GetWindowTextW(handle, title, len(title))
            found[title.value] = handle
        return True

    user32.EnumWindows(collect, 0)
    return found


def request_close(handle):
    from ctypes import wintypes

    user32 = ctypes.WinDLL("user32", use_last_error=True)
    user32.PostMessageW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
    user32.PostMessageW(handle, 0x0010, 0, 0)  # WM_CLOSE, como el botón de cierre.


@unittest.skipUnless(os.environ.get("KRONCODE_FROZEN_SMOKE") == "1", "requiere KRONCODE_FROZEN_SMOKE=1 y dist/KronCode")
class FrozenSmokeTests(SimpleTestCase):
    def setUp(self):
        directory = TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(directory.cleanup)
        self.data = Path(directory.name).resolve()
        self.addCleanup(self._forget_key)
        self.env = clean_environment(self.data)
        for name in _PYTHON_NAMES:
            self.assertIsNone(shutil.which(name, path=self.env["PATH"] or os.devnull), name)
        self.family = {}

    def _forget_key(self):
        # La instalación temporal no debe dejar su clave en el llavero del usuario.
        config = self.data / "config"
        if DesktopState.load(config).key_storage == "keyring":
            _native_keyring().delete_password(SERVICE, _account(config))

    def _start(self, *arguments, **extra):
        process = subprocess.Popen(
            [*COMMAND, *arguments], cwd=self.data, env={**self.env, **extra}, shell=False,
            stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        )
        self.addCleanup(self._kill_family, process)
        return process

    def _track(self, process):
        # Process compara PID e instante de creación, así que un PID reutilizado no confunde.
        try:
            for child in psutil.Process(process.pid).children(recursive=True):
                self.family[child.pid] = child
        except psutil.NoSuchProcess:
            pass

    def _kill_family(self, process):
        self._track(process)
        for member in (process, *self.family.values()):
            try:
                member.kill()
            except (psutil.NoSuchProcess, ProcessLookupError):
                pass
        process.wait(timeout=10)

    def _finish(self, process):
        deadline = time.monotonic() + TIMEOUT
        while process.poll() is None and time.monotonic() < deadline:
            self._track(process)
            time.sleep(0.1)
        self.assertEqual(process.poll(), 0, self._log())
        _, alive = psutil.wait_procs(list(self.family.values()), timeout=5)
        self.assertEqual(alive, [], "Quedaron procesos hijos después del cierre.")

    def _diagnosis(self, process):
        members = []
        for child in self.family.values():
            try:
                kind = next((part for part in child.cmdline() if part.startswith("--type=")), "principal")
                members.append(f"{child.name()} {kind}")
            except psutil.Error:
                pass
        return f"Ventanas: {list(visible_windows({process.pid, *self.family}))}\nProcesos: {members}"

    def _log(self):
        path = self.data / "logs" / "launcher.log"
        return path.read_text(encoding="utf-8", errors="replace") if path.is_file() else "(sin launcher.log)"

    def test_headless_check_prepares_a_new_installation_without_python(self):
        started = time.monotonic()
        self._finish(self._start("--headless-check"))
        print(f"headless-check congelado: {time.monotonic() - started:.1f} s")
        log = self._log()
        self.assertIn("Servidor Desktop disponible en loopback.", log)
        self.assertIn("Servidor Desktop detenido.", log)
        if os.name == "nt":
            # Un backend ausente en el bundle degradaría en silencio al archivo privado.
            self.assertEqual(DesktopState.load(self.data / "config").key_storage, "keyring")
        with closing(sqlite3.connect(self.data / "kroncode.sqlite3")) as database:
            self.assertEqual(database.execute("PRAGMA journal_mode").fetchone()[0], persistent_journal_mode())
            applied = set(database.execute("SELECT app, name FROM django_migrations"))
        self.assertEqual(applied, set(MigrationLoader(None).disk_migrations))

    @unittest.skipUnless(os.name == "nt", "la ventana congelada se prueba con WebView2")
    def test_window_opens_the_desktop_session_and_closes_cleanly(self):
        with socket.socket() as probe:
            probe.bind(("127.0.0.1", 0))
            port = probe.getsockname()[1]
        process = self._start(WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS=f"--remote-debugging-port={port}")
        opener = build_opener(ProxyHandler({}))
        seen = ["la depuración de WebView2 no respondió"]

        def authenticated_page():
            self._track(process)
            try:
                with opener.open(f"http://127.0.0.1:{port}/json", timeout=1) as response:
                    pages = json.load(response)
            except (OSError, ValueError):
                return None
            # El fragmento lleva el código de sesión de un solo uso: no se muestra.
            seen[:] = [f"{page['type']}: {page['url'].split('#', 1)[0][:120]}" for page in pages]
            return next((page for page in pages if page["url"].endswith("/accounts/profile/")), None)

        try:
            wait_for(authenticated_page, process, "La ventana no completó la sesión Desktop.", timeout=60)
        except AssertionError as error:
            self.fail(f"{error}\nPáginas: {seen}\n{self._diagnosis(process)}\n{self._log()}")
        handle = wait_for(lambda: visible_windows({process.pid, *self.family}).get("KronCode"),
                          process, "La ventana no es visible.")
        request_close(handle)
        self._finish(process)
        self.assertIn("Cierre de la ventana solicitado", self._log())
        self.assertIn("Servidor Desktop detenido.", self._log())
