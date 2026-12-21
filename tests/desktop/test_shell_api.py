import os
import secrets
import sqlite3
import subprocess
import sys
from contextlib import closing, contextmanager
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event
from types import SimpleNamespace
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.core.exceptions import ImproperlyConfigured
from django.test import Client, SimpleTestCase, TestCase
from django.urls import reverse

from desktop import APP_VERSION, bridge
from desktop.config import MIN_WINDOW, DesktopState, WindowGeometry
from desktop.launcher import BootstrapError
from desktop.lock import InstanceActive, instance_lock
from desktop.recovery import GENERIC_FAILURE, RECOVERY_HTML, RecoveryActions, failure_message
from desktop.shell import (
    RECOVERY_METHODS, SHELL_METHODS, DesktopApi, DesktopShell, GeometryTracker, bridge_methods, fit_to_screens, save_geometry,
)


ROOT = Path(__file__).resolve().parents[2]
ORIGIN = "http://127.0.0.1:50123"


class FakeWindow:
    def __init__(self, url=ORIGIN + "/projects/", selection=None):
        self.url = url
        self.selection = selection
        self.dialogs = []
        self.loaded = []
        self.destroyed = False
        self.confirm_close = False
        self.events = SimpleNamespace(loaded=Event())
        self.events.loaded.set()

    def get_current_url(self):
        return self.url

    def create_file_dialog(self, dialog_type, **options):
        self.dialogs.append((dialog_type, options))
        return self.selection

    def load_url(self, url):
        self.loaded.append(("url", url))

    def load_html(self, html):
        self.loaded.append(("html", html))

    def destroy(self):
        self.destroyed = True


class TemporaryInstallation(SimpleTestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name).resolve()
        self.config = self.root / "config"
        self.logs = self.root / "logs"
        for path in (self.config, self.logs):
            path.mkdir()
        self.database = self.root / "kroncode.sqlite3"


class DesktopApiTests(TemporaryInstallation):
    def api(self, window=None, opened=None):
        opened = [] if opened is None else opened
        api = DesktopApi(
            locations={"logs": self.logs, "data": self.root},
            file_manager=lambda path: opened.append(path) or True,
        )
        api.attach(window or FakeWindow())
        api.enter_shell(ORIGIN)
        return api

    def test_bridge_publishes_only_the_allowed_methods(self):
        api = self.api()
        self.assertEqual(bridge_methods(api), SHELL_METHODS | RECOVERY_METHODS)
        # pywebview recorre también los objetos públicos anidados: no debe haber ninguno.
        public = {name for name in dir(api) if not name.startswith("_")}
        self.assertTrue(all(callable(getattr(api, name)) for name in public))
        self.assertEqual(public - bridge_methods(api), {"attach", "enter_shell", "enter_recovery"})

    def test_folder_dialog_is_chosen_by_the_user_on_the_trusted_origin(self):
        workspace = self.root / "workspace"
        workspace.mkdir()
        window = FakeWindow(selection=(str(workspace),))
        self.assertEqual(self.api(window).select_workspace_folder(), str(workspace))
        self.assertEqual(len(window.dialogs), 1)

        cancelled = FakeWindow(selection=None)
        self.assertIsNone(self.api(cancelled).select_workspace_folder())
        missing = FakeWindow(selection=(str(self.root / "missing"),))
        self.assertIsNone(self.api(missing).select_workspace_folder())

    def test_foreign_pages_cannot_use_the_bridge(self):
        for url in ("https://example.com/", "http://127.0.0.1:50124/", "http://localhost:50123/", None):
            with self.subTest(url=url):
                window = FakeWindow(url=url, selection=(str(self.root),))
                api = self.api(window)
                self.assertIsNone(api.select_workspace_folder())
                self.assertIsNone(api.select_gguf_file())
                self.assertFalse(api.reveal_path("logs"))
                self.assertEqual(window.dialogs, [])

    def test_gguf_dialog_accepts_only_existing_gguf_files(self):
        model = self.root / "modelo.GGUF"
        model.write_bytes(b"GGUF")
        other = self.root / "notas.txt"
        other.write_text("x", encoding="utf-8")
        window = FakeWindow(selection=[str(model)])
        self.assertEqual(self.api(window).select_gguf_file(), str(model))
        self.assertEqual(window.dialogs[0][1], {"file_types": ("Modelos GGUF (*.gguf)",)})
        self.assertIsNone(self.api(FakeWindow(selection=[str(other)])).select_gguf_file())

    def test_reveal_accepts_location_names_not_paths(self):
        opened = []
        api = self.api(opened=opened)
        self.assertTrue(api.reveal_path("logs"))
        self.assertEqual(opened, [self.logs])
        for value in (str(self.logs), "../logs", "models", "", None, ["logs"]):
            with self.subTest(value=value):
                self.assertFalse(api.reveal_path(value))
        self.assertEqual(opened, [self.logs])

    def test_concurrent_dialogs_are_rejected(self):
        window = FakeWindow(selection=(str(self.root),))
        api = self.api(window)
        api._dialog.acquire()
        try:
            self.assertIsNone(api.select_workspace_folder())
        finally:
            api._dialog.release()
        self.assertEqual(window.dialogs, [])

    def test_recovery_methods_are_closed_while_the_shell_runs(self):
        api = self.api()
        self.assertIsNone(api.recovery_details())
        self.assertEqual(api.read_log(), "")
        self.assertFalse(api.restore_backup("0.2.0")["ok"])
        self.assertFalse(api.restart())

    def test_shell_mode_requires_the_loopback_origin(self):
        api = DesktopApi(locations={})
        for origin in ("https://127.0.0.1:1", "http://localhost:1", "http://127.0.0.1"):
            with self.subTest(origin=origin), self.assertRaises(ValueError):
                api.enter_shell(origin)

    def test_restart_relaunches_and_closes_the_recovery_window(self):
        launched = []
        window = FakeWindow()
        api = DesktopApi(locations={}, relaunch=lambda: launched.append(True) or True)
        api.attach(window)
        api.enter_recovery(RecoveryActions(message="x", database=self.database, logs=self.logs, config_dir=self.config))
        self.assertTrue(api.restart())
        self.assertEqual(launched, [True])
        self.assertTrue(window.destroyed)


class Clock:
    def __init__(self):
        self.now = 100.0

    def __call__(self):
        return self.now


class GeometryTests(TemporaryInstallation):
    def test_maximize_keeps_the_normal_geometry_even_if_events_arrive_out_of_order(self):
        clock = Clock()
        tracker = GeometryTracker(WindowGeometry(1300, 820, 40, 30), clock=clock)
        tracker.resized(1400, 900)
        tracker.moved(60, 50)
        clock.now += 5
        # El tamaño de pantalla completa llega antes que el aviso de maximizado.
        tracker.resized(2560, 1400)
        tracker.moved(-8, -8)
        tracker.maximized()
        tracker.resized(2560, 1400)
        self.assertEqual(tracker.snapshot(), WindowGeometry(1400, 900, 60, 50, True))
        tracker.restored()
        tracker.resized(1500, 950)
        self.assertEqual(tracker.snapshot(), WindowGeometry(1500, 950, 60, 50, False))

    def test_minimized_window_keeps_its_state(self):
        clock = Clock()
        tracker = GeometryTracker(WindowGeometry(1300, 820, 40, 30, maximized=True), clock=clock)
        tracker.minimized()
        tracker.moved(-32000, -32000)
        tracker.restored()
        self.assertEqual(tracker.snapshot(), WindowGeometry(1300, 820, 40, 30, True))

    def test_snapshot_respects_the_minimum_size(self):
        tracker = GeometryTracker(WindowGeometry(600, 400))
        snapshot = tracker.snapshot()
        self.assertEqual((snapshot.width, snapshot.height), MIN_WINDOW)

    def test_position_outside_every_screen_is_discarded(self):
        screens = [SimpleNamespace(x=0, y=0, width=1920, height=1080)]
        visible = fit_to_screens(WindowGeometry(1280, 800, 100, 100), screens)
        self.assertEqual((visible.x, visible.y), (100, 100))
        lost = fit_to_screens(WindowGeometry(4000, 3000, 2500, 100), screens)
        self.assertEqual((lost.width, lost.height, lost.x, lost.y), (1920, 1080, None, None))
        self.assertEqual(fit_to_screens(WindowGeometry(1280, 800, 5, 5), []), WindowGeometry(1280, 800, 5, 5))

    def test_geometry_is_stored_with_the_rest_of_the_desktop_state(self):
        DesktopState("0.3.0", "keyring", 4, True).save(self.config)
        save_geometry(self.config, WindowGeometry(1440, 900, -1200, 20, True))
        state = DesktopState.load(self.config)
        self.assertEqual(state, DesktopState("0.3.0", "keyring", 4, True, WindowGeometry(1440, 900, -1200, 20, True)))

    def test_invalid_geometry_is_rejected(self):
        for table in (
            "[window]\nwidth = 10\nheight = 800\n",
            "[window]\nwidth = 1280\nheight = 800\nx = 3\n",
            "[window]\nwidth = 1280\nheight = 800\nmaximized = 1\n",
            "[window]\nwidth = 1280\nheight = 800\nextra = 1\n",
        ):
            with self.subTest(table=table):
                (self.config / "desktop.toml").write_text('key_storage = "file"\n' + table, encoding="utf-8")
                with self.assertRaises(ImproperlyConfigured):
                    DesktopState.load(self.config)


def sqlite_with(path, value):
    with closing(sqlite3.connect(path)) as database:
        database.execute("CREATE TABLE notes (body TEXT)")
        database.execute("INSERT INTO notes VALUES (?)", (value,))
        database.commit()


class RecoveryTests(TemporaryInstallation):
    def actions(self, **options):
        return RecoveryActions(
            message="fallo", database=self.database, logs=self.logs, config_dir=self.config, **options,
        )

    def test_failure_messages_do_not_forward_internal_errors(self):
        self.assertEqual(failure_message(BootstrapError("La migración falló.")), "La migración falló.")
        self.assertEqual(failure_message(InstanceActive("Ya abierto.")), "Ya abierto.")
        self.assertEqual(failure_message(OSError(r"C:\secreto\token=abc")), GENERIC_FAILURE)

    def test_log_tail_is_redacted(self):
        token = "ghp_" + "a" * 36
        (self.logs / "launcher.log").write_text(f"INFO inicio\nERROR token={token!r}\n", encoding="utf-8")
        tail = self.actions().log_tail()
        self.assertIn("INFO inicio", tail)
        self.assertNotIn(token, tail)

    def test_only_enumerated_backups_can_be_restored(self):
        sqlite_with(self.root / "kroncode.sqlite3.bak-0.2.0", "respaldo")
        (self.root / "kroncode.sqlite3.bak-..").write_bytes(b"x")
        self.assertEqual([backup.identifier for backup in self.actions().backups()], ["0.2.0"])
        for identifier in ("../kroncode.sqlite3.bak-0.2.0", "0.1.0", ".."):
            with self.subTest(identifier=identifier):
                self.assertFalse(self.actions().restore(identifier)["ok"])

    def test_restore_is_refused_while_another_instance_holds_the_lock(self):
        sqlite_with(self.root / "kroncode.sqlite3.bak-0.2.0", "respaldo")
        DesktopState(APP_VERSION, "configured").save(self.config)
        self.database.write_bytes(b"corrupta")
        with instance_lock(self.config / "launcher.lock"):
            result = self.actions().restore("0.2.0")
        self.assertFalse(result["ok"])
        self.assertEqual(self.database.read_bytes(), b"corrupta")
        self.assertEqual(self.actions(instance_running=True).details()["backups"], [])

    def test_restore_sets_aside_the_damaged_database(self):
        sqlite_with(self.root / "kroncode.sqlite3.bak-0.2.0", "respaldo")
        DesktopState(APP_VERSION, "configured", 1).save(self.config)
        self.database.write_bytes(b"corrupta")
        self.database.with_name("kroncode.sqlite3-wal").write_bytes(b"wal")
        result = self.actions().restore("0.2.0")
        self.assertTrue(result["ok"], result)
        with closing(sqlite3.connect(self.database)) as database:
            self.assertEqual(database.execute("SELECT body FROM notes").fetchall(), [("respaldo",)])
        damaged = sorted(path.name for path in self.root.glob("kroncode.sqlite3.damaged-*"))
        self.assertEqual(len(damaged), 2)
        self.assertTrue(damaged[1].endswith("-wal"))
        self.assertEqual(DesktopState.load(self.config), DesktopState("0.2.0", "configured", 1))


class RecoveryFlowTests(TemporaryInstallation):
    def run_app(self, *arguments):
        env = {
            **os.environ, "KRONCODE_DATA_DIR": str(self.root), "PYTHONIOENCODING": "utf-8",
            "DJANGO_SECRET_KEY": self.key,
        }
        env.pop("DJANGO_SETTINGS_MODULE", None)
        return subprocess.run(
            [sys.executable, str(ROOT / "kroncode_app.py"), *arguments], cwd=ROOT, env=env,
            capture_output=True, text=True, encoding="utf-8", timeout=120,
        )

    def setUp(self):
        super().setUp()
        self.key = secrets.token_urlsafe(48)

    def test_headless_check_corrupt_database_restore_and_restart(self):
        healthy = self.run_app("--headless-check")
        self.assertEqual(healthy.returncode, 0, healthy.stderr)
        self.assertIn("headless-check: OK", healthy.stdout)

        backup = self.root / "kroncode.sqlite3.bak-0.2.0"
        with closing(sqlite3.connect(self.database)) as source, closing(sqlite3.connect(backup)) as target:
            source.backup(target)
        self.database.write_bytes(b"no es una base SQLite" * 64)
        for sidecar in ("-wal", "-shm"):
            self.database.with_name(self.database.name + sidecar).unlink(missing_ok=True)

        broken = self.run_app("--headless-check")
        self.assertEqual(broken.returncode, 1)
        self.assertIn("La migración de SQLite falló", broken.stderr)

        actions = RecoveryActions(
            message=failure_message(BootstrapError("x")), database=self.database, logs=self.logs,
            config_dir=self.config,
        )
        self.assertIn("Preparación", actions.log_tail())
        self.assertTrue(actions.details()["can_restore"])
        self.assertTrue(actions.restore("0.2.0")["ok"])

        recovered = self.run_app("--headless-check")
        self.assertEqual(recovered.returncode, 0, recovered.stderr)
        log = (self.logs / "launcher.log").read_text(encoding="utf-8")
        self.assertIn("Servidor Desktop detenido.", log)
        self.assertIn("KronCode Desktop liberó la instalación.", log)
        self.assertNotIn(self.key, log)


class ShellLifecycleTests(TemporaryInstallation):
    def setUp(self):
        super().setUp()
        patcher = patch.dict(os.environ, {"KRONCODE_DATA_DIR": str(self.root)})
        patcher.start()
        self.addCleanup(patcher.stop)
        # El autotest del sandbox escribiría en la carpeta temporal mientras se borra.
        self.warm_up = self.enterContext(patch("apps.runtime.sandbox.warm_up"))
        self.events = []

    def shell(self, factory):
        shell = DesktopShell(server_factory=factory, relaunch=lambda: True)
        shell.window = FakeWindow(url=None)
        shell.api.attach(shell.window)
        shell.tracker = GeometryTracker(WindowGeometry())
        return shell

    def test_closing_saves_geometry_then_stops_the_server(self):
        DesktopState(APP_VERSION, "configured", 1).save(self.config)
        ready = Event()
        events = self.events

        @contextmanager
        def factory(username, *, require_password):
            events.append("started")
            server = SimpleNamespace(origin=ORIGIN)
            session = SimpleNamespace(bootstrap_path=lambda: "/accounts/desktop-handshake/#nonce=abc")
            try:
                ready.set()
                yield server, session
            finally:
                events.append(("stopped", DesktopState.load(self.config).window))

        shell = self.shell(factory)
        shell.tracker.resized(1500, 900)
        shell._boot.start()
        self.assertTrue(ready.wait(10))
        shell._on_closing()
        shell._boot.join(10)
        self.assertFalse(shell._boot.is_alive())
        self.assertEqual(shell.window.loaded, [("url", ORIGIN + "/accounts/desktop-handshake/#nonce=abc")])
        self.assertEqual(self.events, ["started", ("stopped", WindowGeometry(1500, 900))])
        self.warm_up.assert_called_once_with()
        self.assertIsNone(shell.failure)

    def test_unsaved_files_make_the_window_ask_before_closing(self):
        @contextmanager
        def factory(username, *, require_password):
            yield SimpleNamespace(origin=ORIGIN), SimpleNamespace(bootstrap_path=lambda: "/")

        shell = self.shell(factory)
        shell._boot.start()
        for _ in range(100):
            if shell.window.loaded:
                break
            shell._boot.join(0.05)
        shell.window.url = ORIGIN + "/projects/1/"
        self.assertTrue(shell.api.set_unsaved(True))
        self.assertTrue(shell.window.confirm_close)
        # Mientras la ventana pregunta, el cierre aún se puede cancelar: el servidor sigue.
        shell._on_closing()
        self.assertFalse(shell._closed.is_set())
        shell._on_loaded()
        self.assertFalse(shell.window.confirm_close)
        for value in ("true", 1, None):
            shell.api.set_unsaved(value)
            self.assertFalse(shell.window.confirm_close)
        shell.window.url = "https://example.com/"
        self.assertFalse(shell.api.set_unsaved(True))
        self.assertFalse(shell.window.confirm_close)
        shell._on_closing()
        shell._boot.join(10)
        self.assertFalse(shell._boot.is_alive())

    def test_boot_failure_opens_the_recovery_screen(self):
        @contextmanager
        def factory(username, *, require_password):
            raise BootstrapError("La migración de SQLite falló. Revisa o recupera el respaldo antes de continuar.")
            yield

        shell = self.shell(factory)
        shell._boot.start()
        shell._boot.join(10)
        self.assertEqual(shell.window.loaded, [("html", RECOVERY_HTML)])
        details = shell.api.recovery_details()
        self.assertIn("La migración de SQLite falló", details["message"])
        self.assertIsNone(shell.api.select_workspace_folder())

    def test_recovery_waits_for_the_splash_so_the_bridge_is_injected_once(self):
        @contextmanager
        def factory(username, *, require_password):
            raise BootstrapError("Fallo inmediato.")
            yield

        shell = self.shell(factory)
        shell.window.events.loaded.clear()
        shell._boot.start()
        shell._boot.join(0.5)
        self.assertTrue(shell._boot.is_alive())
        self.assertEqual(shell.window.loaded, [])
        shell.window.events.loaded.set()
        shell._boot.join(10)
        self.assertEqual(shell.window.loaded, [("html", RECOVERY_HTML)])

    def test_unexpected_errors_show_a_generic_message(self):
        @contextmanager
        def factory(username, *, require_password):
            raise OSError(r"C:\privado\db token=abc")
            yield

        shell = self.shell(factory)
        shell._boot.start()
        shell._boot.join(10)
        self.assertEqual(shell.api.recovery_details()["message"], GENERIC_FAILURE)


class EvalFreeBridgeTests(SimpleTestCase):
    def test_bridge_never_evaluates_strings_so_the_csp_stays_strict(self):
        from webview import util

        from apps.core.middleware import CSP

        original = util.load_js_files
        self.addCleanup(setattr, util, "load_js_files", original)
        window = SimpleNamespace(run_js=lambda script: script, evaluate_js=None)
        with patch.object(util, "load_js_files", lambda target, platform: ("api();", "finish();")):
            bridge.install(window)
            bridge.install(window)
            code, finish = util.load_js_files(window, "gtkwebkit2")
        self.assertEqual((code, finish), ("api();" + bridge.CREATE_API, "finish();"))
        self.assertEqual(window.evaluate_js("'ó😀'"), "'\\u00f3\\ud83d\\ude00'")
        self.assertNotRegex(bridge.CREATE_API, r"\beval\b|new Function")
        self.assertNotIn("unsafe-eval", CSP)


class WorkspacePickerTemplateTests(TestCase):
    def test_native_folder_button_is_hidden_until_pywebview_is_present(self):
        user = get_user_model().objects.create_user(username="selector", password=secrets.token_urlsafe(16))
        client = Client(headers={"host": "localhost"})
        client.force_login(user)
        response = client.get(reverse("project_list"))
        self.assertContains(response, 'data-native-folder="id_root_path"')
        self.assertContains(response, 'data-native-folder-name="id_name"')
        self.assertRegex(response.content.decode(), r'<button type="button" class="btn" hidden\s')
