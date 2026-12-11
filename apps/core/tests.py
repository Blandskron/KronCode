import os
import sqlite3
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from asgiref.testing import ApplicationCommunicator
from django.core.management import call_command
from django.db import connections
from django.db.backends.sqlite3.base import DatabaseWrapper
from django.test import SimpleTestCase, override_settings

from .db import persistent_journal_mode
from .paths import LocalPaths, local_paths, model_path
from .static_asgi import serve_local_static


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
