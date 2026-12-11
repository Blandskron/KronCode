import os
import secrets
import sqlite3
import subprocess
import sys
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import Mock, patch

import psutil
from django.core.exceptions import ImproperlyConfigured
from django.test import SimpleTestCase

from apps.core.secrets import django_secret_key, local_secret_key
from desktop import APP_VERSION
from desktop.config import DesktopState, resolve_secret
from desktop.launcher import BootstrapError, bootstrap


class DesktopFixtures(SimpleTestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name).resolve()
        self.config = self.root / "config"
        self.config.mkdir()
        self.database = self.root / "kroncode.sqlite3"
        self.backup = self.root / "kroncode.sqlite3.bak-0.2.0"
        self.key = secrets.token_urlsafe(48)
        self.env = {
            **os.environ, "KRONCODE_DATA_DIR": str(self.root),
            "DJANGO_SECRET_KEY": self.key, "PYTHONIOENCODING": "utf-8",
        }

    def existing_database(self):
        with closing(sqlite3.connect(self.database)) as database:
            database.execute("CREATE TABLE legacy_notes (body TEXT)")
            database.execute("INSERT INTO legacy_notes VALUES ('contenido anterior')")
            database.commit()
        DesktopState("0.2.0", "configured").save(self.config)


class LauncherLockTests(DesktopFixtures):
    def test_other_process_is_rejected_and_lock_recovers_after_termination(self):
        lockfile = self.config / "launcher.lock"
        run = [
            sys.executable, "-c",
            "import os, sys\nfrom pathlib import Path\nfrom desktop.lock import instance_lock\n"
            "with instance_lock(Path(sys.argv[1])):\n"
            "    print(os.getpid(), flush=True)\n    sys.stdin.read()\n",
            str(lockfile),
        ]
        with subprocess.Popen(
            run, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
        ) as owner:
            process = None
            try:
                ready = owner.stdout.readline().strip()
                self.assertTrue(ready.isdecimal(), ready)
                candidate = psutil.Process(int(ready))
                self.assertTrue(candidate.pid == owner.pid or candidate.ppid() == owner.pid)
                process = candidate
                denied = subprocess.run(
                    [sys.executable, "-m", "desktop"], env=self.env, capture_output=True,
                    text=True, encoding="utf-8", timeout=30,
                )
                self.assertEqual(denied.returncode, 2, denied.stderr)
                self.assertIn(f"PID {process.pid}", denied.stderr)
                self.assertFalse(self.database.exists())
            finally:
                if process is None:
                    owner.kill()
                else:
                    process.kill()
                owner.communicate(timeout=10)
        self.assertTrue(lockfile.exists())
        recovered = subprocess.run(run, input="", capture_output=True, text=True, timeout=10)
        self.assertEqual(recovered.returncode, 0, recovered.stderr)
        self.assertTrue(recovered.stdout.strip().isdecimal())


class DesktopSecretTests(DesktopFixtures):
    def writable_keyring(self):
        backend = Mock()
        saved = {}
        backend.get_password.side_effect = lambda service, user: saved.get((service, user))
        backend.set_password.side_effect = lambda service, user, key: saved.update({(service, user): key})
        return backend

    def test_existing_key_is_adopted_and_reused_by_django(self):
        local_secret_key(self.config, initial_key=self.key)
        backend = self.writable_keyring()
        with patch("desktop.config._native_keyring", return_value=backend):
            key, storage = resolve_secret(self.config, None, None)
            self.assertEqual((key, storage), (self.key, "keyring"))
            self.assertEqual(backend.set_password.call_args.args[2], self.key)
            DesktopState(None, storage).save(self.config)
            self.assertEqual(django_secret_key(self.config, None), key)

    def test_keyring_only_installation_refuses_to_replace_an_unavailable_key(self):
        backend = self.writable_keyring()
        with patch("desktop.config._native_keyring", return_value=backend):
            key, storage = resolve_secret(self.config, None, None)
            DesktopState(None, storage).save(self.config)
            self.assertEqual(django_secret_key(self.config, None), key)
            self.assertEqual(key, backend.set_password.call_args.args[2])
            backend.get_password.side_effect = RuntimeError(self.key)
            with self.assertRaisesMessage(ImproperlyConfigured, "La clave registrada no está disponible"):
                resolve_secret(self.config, "keyring", None)
            with self.assertRaises(ImproperlyConfigured):
                django_secret_key(self.config, None)
        self.assertFalse((self.config / "django-secret-key").exists())

    def test_unavailable_keyring_falls_back_to_a_private_file(self):
        with patch("desktop.config._native_keyring", side_effect=RuntimeError(self.key)):
            key, storage = resolve_secret(self.config, None, None)
            self.assertEqual(storage, "file")
            self.assertEqual(resolve_secret(self.config, storage, None), (key, "file"))
        path = self.config / "django-secret-key"
        self.assertEqual(path.read_text(encoding="utf-8").strip(), key)
        if os.name == "nt":
            command = (
                "$ErrorActionPreference = 'Stop'; "
                "$acl = [IO.File]::GetAccessControl($env:KRONCODE_ACL_TEST_PATH); "
                "$sid = [Security.Principal.WindowsIdentity]::GetCurrent().User; "
                "$rules = @($acl.GetAccessRules($true,$true,[Security.Principal.SecurityIdentifier])); "
                "if (!$acl.AreAccessRulesProtected -or !$rules.Count) { exit 1 }; "
                "foreach ($rule in $rules) { if ($rule.IdentityReference.Value -ne $sid.Value) { exit 1 } }; exit 0"
            )
            result = subprocess.run(
                ["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", command],
                env={**os.environ, "KRONCODE_ACL_TEST_PATH": str(path)}, capture_output=True, timeout=20,
            )
            self.assertEqual(result.returncode, 0, result.stderr)
        else:
            self.assertEqual(path.stat().st_mode & 0o777, 0o600)


class DesktopMigrationTests(DesktopFixtures):
    def test_first_bootstrap_creates_a_database_without_a_backup(self):
        result = subprocess.run(
            [sys.executable, "-m", "desktop"], env=self.env, capture_output=True, timeout=50,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(DesktopState.load(self.config), DesktopState(APP_VERSION, "configured"))
        self.assertTrue(self.database.is_file())
        self.assertEqual(list(self.root.glob("*.bak-*")), [])

    def test_cli_upgrade_keeps_previous_database_and_does_not_repeat_backup(self):
        self.existing_database()
        command = [sys.executable, "-m", "desktop"]
        result = subprocess.run(command, env=self.env, capture_output=True, timeout=50)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(DesktopState.load(self.config), DesktopState(APP_VERSION, "configured"))
        with closing(sqlite3.connect(self.backup)) as previous:
            self.assertEqual(previous.execute("SELECT body FROM legacy_notes").fetchall(), [("contenido anterior",)])
            self.assertIsNone(previous.execute(
                "SELECT name FROM sqlite_master WHERE name='django_migrations'"
            ).fetchone())
        with closing(sqlite3.connect(self.database)) as current:
            self.assertGreater(current.execute("SELECT COUNT(*) FROM django_migrations").fetchone()[0], 0)
        snapshot = self.backup.read_bytes()
        repeated = subprocess.run(command, env=self.env, capture_output=True, timeout=50)
        self.assertEqual(repeated.returncode, 0, repeated.stderr)
        self.assertEqual(self.backup.read_bytes(), snapshot)

    def test_backup_failure_prevents_migration(self):
        self.existing_database()
        with patch.dict(os.environ, self.env), patch(
            "desktop.launcher.copy_legacy_database", side_effect=sqlite3.DatabaseError(self.key),
        ), patch("desktop.launcher.call_command") as migrate:
            with self.assertRaisesMessage(BootstrapError, "La migración se canceló"):
                with bootstrap():
                    self.fail("Se inició con un respaldo fallido")
            migrate.assert_not_called()
        self.assertEqual(DesktopState.load(self.config).version, "0.2.0")
        self.assertNotIn(self.key, (self.root / "logs/launcher.log").read_text(encoding="utf-8"))

    def test_migration_failure_preserves_backup_and_allows_retry(self):
        self.existing_database()
        with patch.dict(os.environ, self.env), patch("desktop.launcher._configure_django"), patch(
            "desktop.launcher.call_command", side_effect=RuntimeError(self.key),
        ) as migrate:
            with self.assertRaisesMessage(BootstrapError, "La migración de SQLite falló"):
                with bootstrap():
                    self.fail("Se inició con una migración fallida")
            self.assertEqual(DesktopState.load(self.config).version, "0.2.0")
            snapshot = self.backup.read_bytes()
            migrate.side_effect = None
            with bootstrap():
                self.assertEqual(DesktopState.load(self.config).version, APP_VERSION)
        self.assertEqual(self.backup.read_bytes(), snapshot)
        self.assertNotIn(self.key, (self.root / "logs/launcher.log").read_text(encoding="utf-8"))

    def test_launcher_rotates_logs(self):
        log = self.root / "logs/launcher.log"
        log.parent.mkdir()
        log.write_bytes(b"#" * (1024 * 1024))
        with patch.dict(os.environ, self.env), patch("desktop.launcher._configure_django"), patch(
            "desktop.launcher.call_command",
        ), bootstrap():
            self.assertTrue(log.with_suffix(".log.1").is_file())
            self.assertIn("Preparación de KronCode Desktop completada.", log.read_text(encoding="utf-8"))
