"""Instaladores: comprobaciones estáticas y ciclo real de instalación.

El ciclo real instala y desinstala KronCode en el equipo, así que sólo se activa con
`KRONCODE_INSTALLER_SMOKE=1` en un runner desechable, después de
`python packaging/build_installer.py`.
"""

import hashlib
import importlib.util
import os
import re
import struct
import subprocess
import sys
import time
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from django.test import SimpleTestCase

from apps.core.__version__ import __version__
from desktop import APP_VERSION


ROOT = Path(__file__).resolve().parents[2]
PACKAGING = ROOT / "packaging"
OUTPUT = ROOT / "dist" / "installers"


def _load_builder():
    spec = importlib.util.spec_from_file_location("kroncode_build_installer", PACKAGING / "build_installer.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


builder = _load_builder()


class InstallerDefinitionTests(SimpleTestCase):
    def test_every_installer_uses_the_application_version(self):
        self.assertEqual(APP_VERSION, __version__)
        self.assertEqual(builder.app_version(), __version__)
        self.assertEqual(builder.numeric_version("0.3.0-alpha.1"), "0.3.0.1")
        self.assertEqual(builder.numeric_version("1.2.3"), "1.2.3.0")
        with self.assertRaises(builder.InstallerError):
            builder.numeric_version("1.2")
        for kind in ("deb", "appimage", "dmg"):
            self.assertIn(__version__, builder.command(kind, __version__))
        with patch.object(builder, "find_iscc", return_value=Path("ISCC.exe")):
            self.assertIn(f"/DAppVersion={__version__}", builder.command("inno", __version__))

    def test_checksum_matches_the_file(self):
        with TemporaryDirectory() as directory:
            path = Path(directory) / "KronCode.bin"
            path.write_bytes(b"kroncode")
            line = builder.write_checksum(path).read_text(encoding="utf-8")
        self.assertEqual(line, f"{hashlib.sha256(b'kroncode').hexdigest()}  KronCode.bin\n")

    def test_windows_setup_is_per_user_and_keeps_data_by_default(self):
        script = (PACKAGING / "windows" / "kroncode.iss").read_text(encoding="utf-8-sig")
        self.assertRegex(script, r"(?m)^PrivilegesRequired=lowest$")
        self.assertIn("AppMutex=KronCodeDesktop", script)
        self.assertNotIn("[UninstallDelete]", script)
        self.assertEqual(re.findall(r"(?m)^Type: .*$", script), ['Type: filesandordirs; Name: "{app}\\_internal"'])
        self.assertEqual(script.count("DelTree("), 1)
        uninstall = script[script.index("procedure CurUninstallStepChanged"):]
        self.assertLess(uninstall.index("UninstallSilent"), uninstall.index("DelTree("))
        self.assertIn("MB_DEFBUTTON2", uninstall)

    def test_linux_package_has_no_removal_scripts_and_declares_webkit(self):
        script = (PACKAGING / "linux" / "build_deb.sh").read_text(encoding="utf-8")
        self.assertIn("gir1.2-webkit2-4.1", script)
        for hook in ("preinst", "postinst", "prerm", "postrm"):
            self.assertNotIn(hook, script)

    def test_windows_icon_contains_every_size(self):
        data = (PACKAGING / "windows" / "kroncode.ico").read_bytes()
        _, kind, count = struct.unpack_from("<HHH", data)
        self.assertEqual(kind, 1)
        self.assertEqual([data[6 + 16 * index] or 256 for index in range(count)], [16, 24, 32, 48, 64, 128, 256])


@unittest.skipUnless(os.environ.get("KRONCODE_INSTALLER_SMOKE") == "1", "requiere KRONCODE_INSTALLER_SMOKE=1 en un runner")
class InstallerCycleTests(SimpleTestCase):
    def setUp(self):
        from apps.core.paths import local_paths

        with patch.dict(os.environ):
            os.environ.pop("KRONCODE_DATA_DIR", None)
            self.data = local_paths().data
        self.assertFalse(self.data.exists(), "Este equipo ya tiene datos de KronCode: la prueba no los toca.")

    def _artifact(self, pattern):
        paths = list(OUTPUT.glob(pattern))
        self.assertEqual(len(paths), 1, paths)
        digest, name = paths[0].with_name(paths[0].name + ".sha256").read_text(encoding="utf-8").split()
        self.assertEqual((digest, name), (hashlib.sha256(paths[0].read_bytes()).hexdigest(), paths[0].name))
        return paths[0]

    def _smoke(self, executable):
        result = subprocess.run(
            [sys.executable, "manage.py", "test", "tests.packaging.test_frozen_smoke", "--verbosity=2"],
            cwd=ROOT, shell=False,
            env={**os.environ, "KRONCODE_FROZEN_SMOKE": "1", "KRONCODE_FROZEN_COMMAND": str(executable)},
            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=240,
        )
        output = result.stdout.decode("utf-8", errors="replace")
        self.assertEqual(result.returncode, 0, output)
        # El guardián POSIX no se ejecuta en Windows, que usa un Job Object.
        if os.name == "nt":
            self.assertIn("OK (skipped=1)", output)
            self.assertRegex(output, r"(?m)^test_process_guard_launches_and_stops_a_tree .*\.\.\. skipped ")
        else:
            self.assertNotIn("skipped", output)

    def _plant_model(self):
        model = self.data / "models" / "modelo.gguf"
        model.parent.mkdir(parents=True)
        model.write_bytes(b"GGUF de prueba")
        return model

    @unittest.skipUnless(os.name == "nt", "instalador de Windows")
    def test_windows_setup_installs_upgrades_and_uninstalls(self):
        setup = self._artifact("*.exe")
        target = Path(os.environ["LOCALAPPDATA"]) / "Programs" / "KronCode"
        self.assertFalse(target.exists())
        silent = ["/VERYSILENT", "/SUPPRESSMSGBOXES", "/NORESTART"]
        install = [str(setup), *silent, "/CURRENTUSER", f"/LOG={OUTPUT / 'setup.log'}"]
        subprocess.run(install, check=True, shell=False, timeout=180)
        self._smoke(target / "KronCode.exe")

        model = self._plant_model()
        stale = target / "_internal" / "version_anterior.pyd"
        stale.write_bytes(b"")
        subprocess.run(install, check=True, shell=False, timeout=180)
        self.assertFalse(stale.exists(), "La actualización mezcló archivos de dos versiones.")
        self.assertTrue((target / "KronCode.exe").is_file())

        subprocess.run([str(target / "unins000.exe"), *silent], check=True, shell=False, timeout=180)
        deadline = time.monotonic() + 60
        while target.exists() and time.monotonic() < deadline:  # El desinstalador termina desde una copia temporal.
            time.sleep(0.5)
        self.assertFalse(target.exists())
        self.assertEqual(model.read_bytes(), b"GGUF de prueba")

    @unittest.skipUnless(sys.platform.startswith("linux"), "paquete Debian")
    def test_deb_installs_and_uninstalls(self):
        package = self._artifact("*.deb")
        subprocess.run(["sudo", "apt-get", "install", "-y", str(package)], check=True, shell=False, timeout=300)
        owner = Path("/opt/kroncode/KronCode").stat()
        self.assertEqual((owner.st_uid, owner.st_mode & 0o022), (0, 0), "El binario instalado debe ser de sólo lectura.")
        self._smoke("/usr/bin/kroncode")

        model = self._plant_model()
        subprocess.run(["sudo", "apt-get", "purge", "-y", "kroncode"], check=True, shell=False, timeout=180)
        self.assertFalse(Path("/opt/kroncode").exists())
        self.assertFalse(Path("/usr/bin/kroncode").is_symlink())
        self.assertEqual(model.read_bytes(), b"GGUF de prueba")
        # Deja el equipo como estaba para las demás pruebas.
        model.unlink()
        model.parent.rmdir()
        self.data.rmdir()

    @unittest.skipUnless(sys.platform.startswith("linux"), "AppImage")
    def test_appimage_runs_without_installation(self):
        self._smoke(self._artifact("*.AppImage"))
