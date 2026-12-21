"""Prueba de caja negra del ejecutable compilado en `dist/KronCode/`.

Se activa con `KRONCODE_FROZEN_SMOKE=1` después de `python packaging/build_bundle.py`.
Sin esa variable se omite: la suite normal no exige una compilación previa.
`KRONCODE_FROZEN_COMMAND` permite probar otro ejecutable, como el que deja un instalador.
En Linux, la ventana requiere `DISPLAY`, un gestor de ventanas y `wmctrl`.
"""

import ctypes
import os
import shutil
import sqlite3
import subprocess
import sys
import time
import unittest
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

import psutil
from django.db.migrations.loader import MigrationLoader
from django.test import SimpleTestCase

from apps.core.db import persistent_journal_mode
from desktop.config import SERVICE, DesktopState, _account, _native_keyring


ROOT = Path(__file__).resolve().parents[2]
COMMAND = [os.environ.get("KRONCODE_FROZEN_COMMAND") or str(ROOT / "dist" / "KronCode" / ("KronCode.exe" if os.name == "nt" else "KronCode"))]
TIMEOUT = 25
_PYTHON_NAMES = ("python", "python3", "py")
_SCREENSHOT = """
Add-Type -AssemblyName System.Windows.Forms, System.Drawing
$area = [System.Windows.Forms.Screen]::PrimaryScreen.Bounds
$image = New-Object System.Drawing.Bitmap $area.Width, $area.Height
[System.Drawing.Graphics]::FromImage($image).CopyFromScreen($area.Location, [System.Drawing.Point]::Empty, $area.Size)
$image.Save($env:KRONCODE_SMOKE_SCREENSHOT)
"""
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
    if os.name != "nt":
        listing = subprocess.run(["wmctrl", "-l", "-p"], capture_output=True, text=True, shell=False, timeout=10)
        rows = (line.split(None, 4) for line in listing.stdout.splitlines())
        return {row[4]: row[0] for row in rows if len(row) == 5 and int(row[2]) in pids}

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
    """Pedir el cierre como el botón de la ventana."""
    if os.name != "nt":
        subprocess.run(["wmctrl", "-i", "-c", handle], check=True, shell=False, timeout=10)
        return

    from ctypes import wintypes

    user32 = ctypes.WinDLL("user32", use_last_error=True)
    user32.PostMessageW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
    user32.PostMessageW(handle, 0x0010, 0, 0)  # WM_CLOSE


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

    def _start(self, *arguments):
        process = subprocess.Popen(
            [*COMMAND, *arguments], cwd=self.data, env=self.env, shell=False,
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

    def _screenshot(self):
        # Sólo en CI: en un equipo personal la captura incluiría otras ventanas.
        target = os.environ.get("KRONCODE_SMOKE_SCREENSHOT")
        if target:
            argv = (
                ["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", _SCREENSHOT]
                if os.name == "nt" else ["import", "-window", "root", target]
            )
            subprocess.run(argv, shell=False, timeout=60, check=False)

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

    @unittest.skipIf(os.name == "nt", "Windows custodia los procesos con un Job Object.")
    def test_process_guard_launches_and_stops_a_tree(self):
        # El bundle se relanza a sí mismo como guardián; aquí sólo cambia quién lo pide.
        from apps.runtime.posix_group import GroupProcess

        output, code = self.data / "tree.log", 'echo "[$LD_LIBRARY_PATH]"; /bin/sleep 60 & echo $!; wait'
        with patch.object(sys, "frozen", True, create=True), patch.object(sys, "executable", COMMAND[0]):
            with output.open("ab") as stream:
                process = GroupProcess(["/bin/sh", "-c", code], self.data, self.env, stream)
            try:
                deadline = time.monotonic() + TIMEOUT
                while len(lines := output.read_text().splitlines()) < 2 and time.monotonic() < deadline:
                    time.sleep(0.05)
                self.assertEqual(len(lines), 2, lines)
                self.assertEqual(lines[0], f"[{self.env.get('LD_LIBRARY_PATH', '')}]")
                tree = [psutil.Process(process.pid), psutil.Process(int(lines[1]))]
                self.assertIsNone(process.poll())
                process.request_stop(1)
            finally:
                process.close()
        _, alive = psutil.wait_procs(tree, timeout=5)
        self.assertEqual(alive, [], "El guardián dejó procesos vivos.")
        with patch.object(sys, "frozen", True, create=True), patch.object(sys, "executable", COMMAND[0]):
            with output.open("ab") as stream:
                process = GroupProcess(["/bin/sh", "-c", "exit 7"], self.data, self.env, stream)
            try:
                process._guardian.wait(timeout=TIMEOUT)
                self.assertEqual(process.poll(), 7)
            finally:
                process.close()

    @unittest.skipUnless(os.name == "nt" or os.environ.get("DISPLAY"), "requiere un escritorio gráfico")
    def test_window_opens_the_desktop_session_and_closes_cleanly(self):
        database = (self.data / "kroncode.sqlite3").as_uri() + "?mode=ro"
        process = self._start()

        def session_started():
            # La página de enlace envía el código con JavaScript: este evento prueba que
            # la ventana ejecutó los scripts del bundle y abrió la sesión.
            self._track(process)
            try:
                with closing(sqlite3.connect(database, uri=True, timeout=1)) as connection:
                    return connection.execute(
                        "SELECT COUNT(*) FROM audit_auditevent WHERE action = 'login'"
                    ).fetchone()[0]
            except sqlite3.Error:
                return None

        try:
            wait_for(session_started, process, "La ventana no completó la sesión Desktop.", timeout=60)
        except AssertionError as error:
            self._screenshot()
            self.fail(f"{error}\n{self._diagnosis(process)}\n{self._log()}")
        handle = wait_for(lambda: visible_windows({process.pid, *self.family}).get("KronCode"),
                          process, "La ventana no es visible.")
        time.sleep(3)  # Margen para pintar el perfil antes de la captura.
        self._screenshot()
        request_close(handle)
        self._finish(process)
        self.assertIn("Cierre de la ventana solicitado", self._log())
        self.assertIn("Servidor Desktop detenido.", self._log())
