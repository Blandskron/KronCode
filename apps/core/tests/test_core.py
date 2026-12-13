import os
import sqlite3
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Barrier
from unittest.mock import patch

from asgiref.testing import ApplicationCommunicator
from django.conf import settings
from django.contrib.auth import get_user_model
from django.core.exceptions import ImproperlyConfigured
from django.core.management import call_command
from django.db import connections
from django.db.backends.sqlite3.base import DatabaseWrapper
from django.http import HttpRequest
from django.test import Client, SimpleTestCase, TestCase, override_settings
from django.urls import path, reverse
from django.views.defaults import server_error

from apps.core.db import persistent_journal_mode
from apps.core.middleware import guard_local_asgi
from apps.core.paths import LocalPaths, local_paths, model_path
from apps.core.secrets import django_secret_key
from apps.core.static_asgi import serve_local_static


def fail_request(request):
    raise RuntimeError("Private diagnostic only")


urlpatterns = [path("test-error/", fail_request)]


@override_settings(DEBUG=False)
class ErrorPageTests(SimpleTestCase):
    def setUp(self):
        self.client = Client(headers={"host": "localhost"}, raise_request_exception=False)

    def test_404_uses_local_brand_and_returns_to_the_app(self):
        response = self.client.get("/pagina-que-no-existe/")
        self.assertContains(response, "<title>Página no encontrada · KronCode</title>", status_code=404)
        self.assertContains(response, 'href="/">Volver al inicio', status_code=404)
        self.assertContains(response, 'href="/static/img/kroncode-icon.svg"', status_code=404)
        self.assertContains(response, 'href="/static/manifest.webmanifest"', status_code=404)
        self.assertIn("script-src 'self'", response.headers["Content-Security-Policy"])

    @override_settings(ROOT_URLCONF=__name__)
    def test_500_uses_brand_without_request_context_or_database(self):
        response = self.client.get("/test-error/")
        self.assertContains(response, "<title>Error interno · KronCode</title>", status_code=500)
        self.assertContains(response, 'href="/">Volver al inicio', status_code=500)
        self.assertNotContains(response, "Private diagnostic only", status_code=500)
        self.assertIn("script-src 'self'", response.headers["Content-Security-Policy"])
        standalone = server_error(HttpRequest())
        self.assertEqual(standalone.content, response.content)


class MainViewBrandTests(TestCase):
    def test_account_and_primary_views_share_local_identity(self):
        client = Client(headers={"host": "localhost"})
        for name in ("login", "register"):
            with self.subTest(view=name):
                self.assertContains(client.get(reverse(name)), "· KronCode</title>")
        client.force_login(get_user_model().objects.create_user(username="brand-test"))
        for name in ("profile", "account_settings", "chat_list", "project_list", "session_list", "audit_list"):
            with self.subTest(view=name):
                response = client.get(reverse(name))
                self.assertContains(response, "· KronCode</title>")
                self.assertContains(response, 'href="/static/img/kroncode-icon.svg"')
                self.assertContains(response, 'href="/static/manifest.webmanifest"')


class LocalDataTests(SimpleTestCase):
    def test_override_paths_and_legacy_model_compatibility(self):
        with TemporaryDirectory() as directory:
            base = Path(directory).resolve()
            override = base / "override"
            with patch.dict(os.environ, {"KRONCODE_DATA_DIR": str(override), "LLM_MODEL_PATH": ""}):
                paths = local_paths()
                self.assertEqual(paths.database, override / "kroncode.sqlite3")
                self.assertEqual(paths.logs, override / "logs")
                self.assertEqual(paths.static, override / "static")
                self.assertFalse(override.exists())
                self.assertEqual(model_path(paths, base), override / "models" / "model.gguf")

            legacy = base / "models" / "model.gguf"
            legacy.parent.mkdir()
            legacy.touch()
            with patch.dict(os.environ, {"KRONCODE_DATA_DIR": "", "LLM_MODEL_PATH": ""}):
                self.assertEqual(model_path(paths, base), legacy)
            with patch.dict(os.environ, {"LLM_MODEL_PATH": str(base / "custom.gguf")}):
                self.assertEqual(model_path(paths, base), base / "custom.gguf")

    def test_adoption_leaves_source_and_existing_destination_intact(self):
        with TemporaryDirectory() as directory:
            base = Path(directory).resolve()
            source = base / "db.sqlite3"
            paths = LocalPaths(data=base / "data", logs=base / "logs")
            with closing(sqlite3.connect(source)) as connection:
                connection.execute("CREATE TABLE sample (value TEXT)")
                connection.execute("INSERT INTO sample VALUES ('original')")
                connection.commit()

            with override_settings(LOCAL_PATHS=paths, BASE_DIR=base):
                with patch.dict(os.environ, {"KRONCODE_DATA_DIR": str(paths.data)}):
                    call_command("prepare_local_data", verbosity=0)
                    self.assertFalse(paths.database.exists())
                    call_command("prepare_local_data", import_legacy=True, verbosity=0)
                    with closing(sqlite3.connect(paths.database)) as connection:
                        self.assertEqual(connection.execute("SELECT value FROM sample").fetchone(), ("original",))
                        connection.execute("UPDATE sample SET value = 'updated'")
                        connection.commit()
                    call_command("prepare_local_data", import_legacy=True, verbosity=0)

            with closing(sqlite3.connect(source)) as connection:
                self.assertEqual(connection.execute("SELECT value FROM sample").fetchone(), ("original",))
            with closing(sqlite3.connect(paths.database)) as connection:
                self.assertEqual(connection.execute("SELECT value FROM sample").fetchone(), ("updated",))
            self.assertTrue(paths.logs.is_dir())
            if os.name != "nt":
                self.assertEqual(paths.data.stat().st_mode & 0o077, 0)


class DatabasePragmaTests(SimpleTestCase):
    def test_wal_requires_a_sqlite_release_with_the_fix(self):
        for version, mode in (
            ((3, 44, 6), "wal"), ((3, 46, 1), "delete"), ((3, 50, 6), "delete"),
            ((3, 50, 7), "wal"), ((3, 51, 2), "delete"), ((3, 51, 3), "wal"), ((3, 53, 1), "wal"),
        ):
            with self.subTest(version=version), patch("sqlite3.sqlite_version_info", version):
                self.assertEqual(persistent_journal_mode(), mode)

    def test_persistent_and_in_memory_connections_get_expected_pragmas(self):
        with TemporaryDirectory() as directory:
            for name, expected in (
                (Path(directory) / "test.sqlite3", persistent_journal_mode()), (":memory:", "memory"),
            ):
                with self.subTest(database=name):
                    config = {**connections["default"].settings_dict, "NAME": name}
                    connection = DatabaseWrapper(config, alias="pragma_probe")
                    try:
                        with connection.cursor() as cursor:
                            for pragma, value in {
                                "journal_mode": expected, "busy_timeout": 5000,
                                "synchronous": 2 if expected == "delete" else 1, "foreign_keys": 1,
                            }.items():
                                cursor.execute(f"PRAGMA {pragma}")
                                self.assertEqual(cursor.fetchone()[0], value)
                    finally:
                        connection.close()


class LocalStaticTests(SimpleTestCase):
    async def request(self, method, path):
        async def fallback(scope, receive, send):
            await send({"type": "http.response.start", "status": 204, "headers": []})
            await send({"type": "http.response.body", "body": b""})

        communicator = ApplicationCommunicator(
            serve_local_static(fallback), {"type": "http", "path": path, "method": method},
        )
        status = await communicator.receive_output()
        body = b""
        while True:
            message = await communicator.receive_output()
            body += message.get("body", b"")
            if not message.get("more_body"):
                break
        await communicator.wait()
        return status["status"], dict(status["headers"]), body

    async def test_collected_assets_are_served_in_production(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            script = b"/* local */" * 10_000
            (root / "chat.js").write_bytes(script)
            (root / "base.css").write_bytes(b".chat { color: black; }")
            with override_settings(DEBUG=False, STATIC_URL="/static/", STATIC_ROOT=root):
                status, headers, body = await self.request("GET", "/static/chat.js")
                self.assertEqual(status, 200)
                self.assertEqual(headers[b"content-type"], b"text/javascript; charset=utf-8")
                self.assertEqual(headers[b"x-content-type-options"], b"nosniff")
                self.assertEqual(body, script)
                status, headers, body = await self.request("HEAD", "/static/base.css")
                self.assertEqual((status, body), (200, b""))
                self.assertEqual(headers[b"content-type"], b"text/css")
                self.assertEqual(headers[b"content-length"], b"23")

    async def test_invalid_static_paths_and_methods_are_rejected(self):
        with TemporaryDirectory() as directory:
            base = Path(directory)
            root = base / "static"
            root.mkdir()
            (base / "outside.txt").write_text("outside", encoding="utf-8")
            (root / ".hidden").touch()
            with override_settings(DEBUG=False, STATIC_URL="/static/", STATIC_ROOT=root):
                for path in ("/static/../outside.txt", "/static/.hidden", "/static/missing.js", "/static/"):
                    self.assertEqual((await self.request("GET", path))[0], 404)
                self.assertEqual((await self.request("POST", "/static/example.js"))[0], 405)
                self.assertEqual((await self.request("GET", "/chat/"))[0], 204)


class SecretKeyTests(SimpleTestCase):
    def test_configured_key_takes_precedence_without_writing_a_file(self):
        with TemporaryDirectory() as directory:
            config = Path(directory) / "config"
            configured = "explicit-test-value"
            self.assertEqual(django_secret_key(config, configured), configured)
            self.assertFalse(config.exists())

    def test_concurrent_starts_adopt_one_private_key(self):
        with TemporaryDirectory() as directory:
            config = Path(directory) / "config"
            ready = Barrier(4)

            def start():
                ready.wait(timeout=5)
                return django_secret_key(config, None)

            with ThreadPoolExecutor(max_workers=4) as pool:
                values = [pool.submit(start) for _ in range(4)]
                keys = {value.result() for value in values}
            self.assertEqual(len(keys), 1)
            key = keys.pop()
            self.assertGreaterEqual(len(key), 50)
            marker = "cambia-esta-clave-en-produccion-por-una-larga-y-segura"
            self.assertEqual(django_secret_key(config, marker), key)
            path = config / "django-secret-key"
            self.assertEqual(list(config.iterdir()), [path])
            if os.name != "nt":
                self.assertEqual(path.stat().st_mode & 0o777, 0o600)

    def test_invalid_existing_key_is_not_silently_replaced(self):
        with TemporaryDirectory() as directory:
            path = Path(directory) / "django-secret-key"
            path.touch(mode=0o600)
            with self.assertRaises(ImproperlyConfigured):
                django_secret_key(path.parent, None)
            self.assertEqual(path.read_bytes(), b"")


class LocalSecurityTests(TestCase):
    def setUp(self):
        self.client = Client(headers={"host": "localhost"})

    def test_installer_leaves_admin_account_creation_interactive(self):
        for filename in ("setup.ps1", "setup.sh"):
            contents = (settings.BASE_DIR / filename).read_text(encoding="utf-8")
            self.assertIn("createsuperuser", contents)
            self.assertNotIn("createsuperuser --noinput", contents)
            self.assertNotIn("DJANGO_SUPERUSER_PASSWORD", contents)

    def test_ping_is_public_and_health_requires_a_session(self):
        self.assertEqual(self.client.get(reverse("ping")).json(), {"status": "ok"})
        denied = self.client.get(reverse("health_check"))
        self.assertEqual(denied.status_code, 401)
        self.assertNotIn("metrics", denied.json())
        self.client.force_login(get_user_model().objects.create_user(username="health-viewer"))
        response = self.client.get(reverse("health_check"))
        self.assertEqual(response.status_code, 200)
        self.assertEqual(set(response.json()["metrics"]), {"cpu_percent", "ram_percent"})
        self.assertIn("no-store", response.headers["Cache-Control"])

    def test_html_has_csp_and_loads_theme_before_the_stylesheet(self):
        response = self.client.get(reverse("login"))
        policy = response.headers["Content-Security-Policy"].split("; ")
        self.assertIn("script-src 'self'", policy)
        self.assertIn("frame-ancestors 'none'", policy)
        html = response.content.decode()
        self.assertLess(html.index('src="/static/js/theme-boot.js"'), html.index('rel="stylesheet"'))
        self.assertNotIn("<script>", html)

    def test_nonlocal_hosts_and_origins_cannot_reach_django_views(self):
        ping_url = reverse("ping")
        self.assertEqual(self.client.get(ping_url, headers={"host": "example.invalid"}).status_code, 403)
        self.assertEqual(self.client.get(ping_url, headers={"host": "localhost:9999"}).status_code, 403)
        self.assertEqual(self.client.get(ping_url, headers={"host": "127.0.0.1"}).status_code, 200)
        login_url = reverse("login")
        for origin in (None, "https://example.invalid", "http://127.0.0.1", "http://localhost:9000"):
            headers = {} if origin is None else {"origin": origin}
            with self.subTest(origin=origin):
                self.assertEqual(self.client.post(login_url, headers=headers).status_code, 403)
        self.assertEqual(self.client.post(login_url, headers={"origin": "http://localhost"}).status_code, 200)


class ASGIHostGuardTests(SimpleTestCase):
    async def request(self, *, headers, method="GET", websocket=False):
        async def app(scope, receive, send):
            if websocket:
                await send({"type": "websocket.accept"})
            else:
                await send({"type": "http.response.start", "status": 204, "headers": []})
                await send({"type": "http.response.body", "body": b""})

        connection = ApplicationCommunicator(guard_local_asgi(app), {
            "type": "websocket" if websocket else "http",
            "method": method,
            "server": ("127.0.0.1", 9000),
            "path": "/static/js/theme-boot.js",
            "headers": headers,
        })
        response = await connection.receive_output()
        await connection.wait()
        return response

    async def test_asgi_guard_rejects_wrong_ports_and_duplicate_hosts(self):
        valid = [(b"host", b"127.0.0.1:9000")]
        self.assertEqual((await self.request(headers=valid))["status"], 204)
        for headers in ([], [(b"host", b"localhost")], valid + valid, [(b"host", b"example.invalid")]):
            with self.subTest(headers=headers):
                self.assertEqual((await self.request(headers=headers))["status"], 403)

    async def test_asgi_guard_requires_same_origin_for_unsafe_methods_and_websocket(self):
        host = [(b"host", b"127.0.0.1:9000")]
        same_origin = [(b"origin", b"http://127.0.0.1:9000")]
        self.assertEqual((await self.request(headers=host, method="POST"))["status"], 403)
        self.assertEqual((await self.request(headers=host + same_origin, method="POST"))["status"], 204)
        self.assertEqual((await self.request(headers=host, websocket=True))["code"], 4403)
        self.assertEqual((await self.request(headers=host + same_origin, websocket=True))["type"], "websocket.accept")
