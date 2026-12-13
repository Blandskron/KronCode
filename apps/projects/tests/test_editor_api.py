"""API de archivos del IDE: lectura, guardado, conflictos, codificaciones y límites del workspace."""

import os
import stat
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import skipUnless
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.test import Client, TestCase
from django.urls import reverse

from apps.audit.models import AuditEvent
from apps.projects import files, services
from apps.projects.models import Workspace
from apps.projects.services import CanonicalPathGuard, WorkspaceService
from apps.tools.registry import registry


class EditorApiTestCase(TestCase):
    def setUp(self):
        temporary = TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.base = Path(temporary.name).resolve()
        self.root = self.base / "repo"
        self.root.mkdir()
        self.client = Client(headers={"host": "localhost", "origin": "http://localhost"})
        self.user = get_user_model().objects.create_user("editor")
        self.client.force_login(self.user)
        self.workspace = Workspace.objects.create(user=self.user, name="Repo", root_path=str(self.root))

    def url(self, name):
        return reverse(f"fs_{name}", args=[self.workspace.pk])

    def write(self, name, data):
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
        return path

    def call(self, method, name, expected, **body):
        if method == "get":
            response = self.client.get(self.url(name), body)
        else:
            response = getattr(self.client, method)(self.url(name), body, content_type="application/json")
        self.assertEqual(response.status_code, expected, response.content[:300])
        return response.json()

    def read(self, path, expected=200, **options):
        return self.call("get", "file", expected, path=path, **options)

    def save(self, path, content, etag, expected=200, **options):
        return self.call("put", "file", expected, path=path, content=content, etag=etag, **options)

    def leftovers(self):
        return [path.name for path in self.root.rglob(".kroncode-*")]


class ReadTests(EditorApiTestCase):
    def test_reads_text_with_its_properties(self):
        self.write("src/main.py", "año = 1\r\n".encode())
        data = self.read("src/main.py")
        self.assertEqual(data["content"], "año = 1\r\n")
        self.assertEqual((data["encoding"], data["line_ending"], data["size"]), ("utf-8", "crlf", 10))
        self.assertFalse(data["sensitive"] or data["read_only"])
        self.assertEqual(len(data["etag"]), 64)

    def test_detects_encodings(self):
        for encoding, data in (
            ("utf-8-bom", b"\xef\xbb\xbf" + "ñ".encode()), ("utf-16-le", b"\xff\xfe" + "ñ".encode("utf-16-le")),
            ("utf-16-be", b"\xfe\xff" + "ñ".encode("utf-16-be")), ("utf-32-le", b"\xff\xfe\0\0" + "ñ".encode("utf-32-le")),
            ("windows-1252", b"\xf1"),
        ):
            with self.subTest(encoding=encoding):
                self.write("a.txt", data)
                result = self.read("a.txt")
                self.assertEqual((result["content"], result["encoding"]), ("ñ", encoding))

    def test_rejects_binary_and_large_files(self):
        self.write("logo.png", b"\x89PNG\r\n\x1a\n\x00\x00")
        self.write("raro.dat", b"\x81\x8d" + b"a" * 9000)
        self.write("tarde.dat", "ñ".encode() * 9000 + b"\xff\x00")
        for name in ("logo.png", "raro.dat", "tarde.dat"):
            with self.subTest(name=name):
                self.assertEqual(self.read(name, 415)["code"], "binary")
        with patch.object(files, "MAX_TEXT_BYTES", 100):
            self.write("grande.txt", b"a" * 100)
            self.read("grande.txt")
            self.write("grande.txt", b"a" * 101)
            error = self.read("grande.txt", 413)
            self.assertEqual((error["code"], error["size"], error["limit"]), ("too_large", 101, 100))
            self.write("modelo.bin", b"\x00" * 500)
            self.assertEqual(self.read("modelo.bin", 415)["size"], 500)

    def test_missing_file_and_folder(self):
        (self.root / "src").mkdir()
        self.assertEqual(self.read("nada.txt", 404)["code"], "not_found")
        self.assertEqual(self.read("src", 422)["code"], "is_folder")
        self.assertEqual(self.read("", 422)["code"], "is_folder")

    def test_tree_lists_one_level_and_marks_secrets(self):
        self.write("src/deep/x.py", b"")
        self.write(".env", b"A=1")
        self.write(".env.example", b"A=")
        self.write(".git/config", b"")
        self.write("node_modules/x.js", b"")
        entries = {item["name"]: item for item in self.call("get", "tree", 200)["entries"]}
        self.assertEqual(set(entries), {"src", ".env", ".env.example"})
        self.assertTrue(entries["src"]["is_dir"])
        self.assertTrue(entries[".env"]["sensitive"])
        self.assertFalse(entries[".env.example"]["sensitive"])
        self.assertEqual(self.call("get", "tree", 200, path="src")["entries"][0]["rel_path"], "src/deep")
        self.call("get", "tree", 404, path="nada")


class SaveTests(EditorApiTestCase):
    def test_keeps_line_endings(self):
        for original, sent, expected in (
            (b"a\r\nb\r\n", "a\nc\n", b"a\r\nc\r\n"), (b"a\r\nb\r\n", "a\r\nc\r\n", b"a\r\nc\r\n"),
            (b"a\nb\n", "a\r\nc\r\n", b"a\nc\n"), (b"a\nb\r\n", "a\nc\r\n", b"a\nc\r\n"), (b"", "a\r\n", b"a\r\n"),
        ):
            with self.subTest(original=original, sent=sent):
                path = self.write("a.txt", original)
                result = self.save("a.txt", sent, self.read("a.txt")["etag"])
                self.assertEqual(path.read_bytes(), expected)
                self.assertEqual(result["etag"], self.read("a.txt")["etag"])

    def test_keeps_encoding(self):
        for mark, codec in ((b"\xef\xbb\xbf", "utf-8"), (b"\xff\xfe", "utf-16-le"), (b"\xfe\xff", "utf-16-be"), (b"", "cp1252")):
            with self.subTest(codec=codec, mark=mark):
                path = self.write("a.txt", mark + "ñ".encode(codec))
                self.save("a.txt", "ñandú", self.read("a.txt")["etag"])
                self.assertEqual(path.read_bytes(), mark + "ñandú".encode(codec))

    def test_text_that_does_not_fit_the_encoding_offers_utf8(self):
        path = self.write("a.txt", b"\xf1")
        etag = self.read("a.txt")["etag"]
        for content in ("ñ 日本", "Ã±"):  # El segundo se leería después como otro texto.
            error = self.save("a.txt", content, etag, 422)
            self.assertEqual((error["code"], error["encoding"]), ("encoding", "windows-1252"))
        self.assertEqual(path.read_bytes(), b"\xf1")
        self.assertEqual(self.save("a.txt", "ñ 日本", etag, encoding="utf-8")["encoding"], "utf-8")
        self.assertEqual(path.read_text(encoding="utf-8"), "ñ 日本")

    def test_external_change_is_a_conflict_and_is_not_overwritten(self):
        path = self.write("a.txt", b"uno")
        etag = self.read("a.txt")["etag"]
        path.write_bytes(b"otro programa")
        error = self.save("a.txt", "mío", etag, 409)
        self.assertEqual((error["code"], error["etag"]), ("conflict", self.read("a.txt")["etag"]))
        self.assertEqual(path.read_bytes(), b"otro programa")
        path.unlink()
        self.assertEqual(self.save("a.txt", "mío", etag, 409)["code"], "deleted")
        self.assertFalse(path.exists())

    def test_change_during_the_save_is_a_conflict(self):
        path = self.write("a.txt", b"uno")
        etag = self.read("a.txt")["etag"]

        def late_change(descriptor):
            path.write_bytes(b"tarde")

        with patch.object(services.os, "fsync", side_effect=late_change):
            self.assertEqual(self.save("a.txt", "mío", etag, 409)["code"], "conflict")
        self.assertEqual(path.read_bytes(), b"tarde")
        self.assertEqual(self.leftovers(), [])

    def test_failed_write_keeps_the_original_and_leaves_no_temporary(self):
        path = self.write("a.txt", b"uno")
        etag = self.read("a.txt")["etag"]
        for error, status, code in ((PermissionError("en uso"), 403, "denied"), (OSError("disco lleno"), 422, "failed")):
            with self.subTest(code=code), patch.object(services.os, "replace", side_effect=error):
                self.assertEqual(self.save("a.txt", "dos", etag, status)["code"], code)
            self.assertEqual(path.read_bytes(), b"uno")
            self.assertEqual(self.leftovers(), [])

    def test_read_only_file_is_respected(self):
        path = self.write("a.txt", b"uno")
        path.chmod(stat.S_IREAD)
        self.addCleanup(path.chmod, stat.S_IREAD | stat.S_IWRITE)
        if os.access(path, os.W_OK):
            self.skipTest("Esta cuenta puede escribir en archivos de sólo lectura.")
        data = self.read("a.txt")
        self.assertTrue(data["read_only"])
        self.assertEqual(self.save("a.txt", "dos", data["etag"], 403)["code"], "read_only")

    @skipUnless(os.name == "posix", "Los permisos de ejecución son de POSIX.")
    def test_keeps_permissions(self):
        path = self.write("run.sh", b"a\n")
        path.chmod(0o755)
        self.save("run.sh", "b\n", self.read("run.sh")["etag"])
        self.assertEqual(stat.S_IMODE(path.stat().st_mode), 0o755)

    def test_accepts_more_than_the_general_request_limit(self):
        path = self.write("a.txt", b"")
        content = "ñ\n" * 1_300_000
        self.save("a.txt", content, self.read("a.txt")["etag"])
        self.assertEqual(path.stat().st_size, 3_900_000)
        etag = self.read("a.txt")["etag"]
        self.assertEqual(self.save("a.txt", "a" * (files.MAX_TEXT_BYTES + 1), etag, 413)["code"], "too_large")
        self.assertEqual(self.save("a.txt", "a\x00b", etag, 415)["code"], "binary")


class ManageTests(EditorApiTestCase):
    def test_creates_without_overwriting(self):
        self.call("post", "create", 200, path="src", kind="folder")
        created = self.call("post", "create", 200, path="src/a.py", kind="file")
        self.assertEqual(created["etag"], self.read("src/a.py")["etag"])
        self.write("src/a.py", b"x")
        for kind in ("file", "folder"):
            self.assertEqual(self.call("post", "create", 409, path="src/a.py", kind=kind)["code"], "exists")
        self.assertEqual((self.root / "src/a.py").read_bytes(), b"x")
        self.call("post", "create", 404, path="nada/a.py", kind="file")
        for name in ("a.", "a ", "a\n.txt"):
            with self.subTest(name=name):
                self.assertEqual(self.call("post", "create", 422, path=name, kind="file")["code"], "invalid_name")

    def test_renames_and_moves_without_overwriting(self):
        self.write("a.txt", b"a")
        self.write("b.txt", b"b")
        (self.root / "src" / "in").mkdir(parents=True)
        self.assertEqual(self.call("post", "rename", 409, path="a.txt", new_path="b.txt")["code"], "exists")
        self.assertEqual((self.root / "b.txt").read_bytes(), b"b")
        self.call("post", "rename", 200, path="a.txt", new_path="src/c.txt")
        self.call("post", "rename", 200, path="b.txt", new_path="B.txt")
        self.assertIn("B.txt", os.listdir(self.root))
        self.call("post", "rename", 422, path="src", new_path="src/in/src")
        self.call("post", "rename", 404, path="nada", new_path="x")
        self.assertEqual(
            self.call("post", "rename", 200, path="src", new_path="lib"), {"path": "lib", "is_dir": True, "sensitive": False},
        )
        self.assertEqual((self.root / "lib" / "c.txt").read_bytes(), b"a")

    def test_changed_file_is_not_renamed_or_deleted_with_an_old_etag(self):
        path = self.write("a.txt", b"uno")
        etag = self.read("a.txt")["etag"]
        path.write_bytes(b"dos")
        self.assertEqual(self.call("post", "rename", 409, path="a.txt", new_path="b.txt", etag=etag)["code"], "conflict")
        self.assertEqual(self.call("post", "delete", 409, path="a.txt", etag=etag)["code"], "conflict")
        self.assertTrue(path.exists())
        self.call("post", "delete", 200, path="a.txt", etag=self.read("a.txt")["etag"])
        self.assertFalse(path.exists())

    def test_folder_with_content_requires_recursive(self):
        (self.root / "vacia").mkdir()
        self.call("post", "delete", 200, path="vacia")
        self.write("src/in/a.py", b"")
        error = self.call("post", "delete", 409, path="src")
        self.assertEqual((error["code"], error["entries"], error["more"]), ("not_empty", 2, False))
        self.assertTrue((self.root / "src/in/a.py").exists())
        self.call("post", "delete", 200, path="src", recursive=True)
        self.assertFalse((self.root / "src").exists())
        self.call("post", "delete", 404, path="src")

    def test_folder_with_a_repository_is_not_deleted(self):
        self.write("vendor/lib/.git/config", b"")
        self.assertEqual(self.call("post", "delete", 403, path="vendor", recursive=True)["code"], "repository")
        self.assertTrue((self.root / "vendor/lib/.git/config").exists())

    def test_incomplete_deletion_is_reported(self):
        self.write("src/a.py", b"")
        with patch.object(files.shutil, "rmtree", side_effect=PermissionError):
            self.assertEqual(self.call("post", "delete", 409, path="src", recursive=True)["code"], "partial")

    def test_changes_are_audited(self):
        self.write("a.txt", b"")
        self.call("post", "rename", 200, path="a.txt", new_path="b.txt")
        self.call("post", "delete", 200, path="b.txt")
        events = AuditEvent.objects.filter(user=self.user, action="system").values_list("description", flat=True)
        self.assertTrue(any("Renombrado" in text and "b.txt" in text for text in events))
        self.assertTrue(any("Archivo eliminado" in text for text in events))


class BoundaryTests(EditorApiTestCase):
    def assert_everything_is_forbidden(self, path):
        for method, name, body in (
            ("get", "file", {}), ("get", "tree", {}), ("put", "file", {"content": "x", "etag": "x"}),
            ("post", "create", {"kind": "file"}), ("post", "rename", {"new_path": "ok.txt"}), ("post", "delete", {"recursive": True}),
        ):
            with self.subTest(path=path, name=name, method=method):
                options = {"acknowledge": "true"} if method == "get" else {"acknowledge": True}
                self.call(method, name, 403, path=path, **options, **body)
        with self.subTest(path=path, name="destino"):
            self.write("origen.txt", b"")
            self.call("post", "rename", 403, path="origen.txt", new_path=path, acknowledge=True)

    def test_paths_outside_the_workspace(self):
        outside = self.base / "fuera.txt"
        outside.write_bytes(b"secreto")
        for path in ("../fuera.txt", "src/../../fuera.txt", str(outside), "/etc/passwd", "a.txt:oculto", ".. /fuera.txt"):
            if os.name != "nt" and path == ".. /fuera.txt":
                continue
            self.assert_everything_is_forbidden(path)
        self.assertEqual(outside.read_bytes(), b"secreto")

    def test_git_folder_is_out_of_reach(self):
        self.write(".git/config", b"[core]")
        self.write(".git/hooks/pre-commit", b"")
        for path in (".git", ".git/config", ".git/hooks/pre-commit", ".GIT/config", "sub/.git/config"):
            self.assert_everything_is_forbidden(path)
        self.assertEqual((self.root / ".git/config").read_bytes(), b"[core]")

    def test_root_cannot_be_changed(self):
        for path in (".", "./"):
            self.call("post", "delete", 403, path=path, recursive=True)
            self.call("post", "rename", 403, path=path, new_path="x")
        self.assertTrue(self.root.is_dir())

    def test_symlinks(self):
        outside = self.base / "fuera"
        outside.mkdir()
        (outside / "a.txt").write_bytes(b"fuera")
        target = self.write("real.txt", b"uno")
        self.write(".env", b"CLAVE=1")
        try:
            (self.root / "externo").symlink_to(outside, target_is_directory=True)
            (self.root / "interno.txt").symlink_to(target)
            (self.root / "notas.txt").symlink_to(self.root / ".env")
        except OSError as exc:
            if getattr(exc, "winerror", None) == 1314:
                self.skipTest("Windows no concede permiso para crear enlaces simbólicos.")
            raise
        self.assert_everything_is_forbidden("externo/a.txt")
        self.assertEqual(self.read("notas.txt", 403)["code"], "sensitive")
        self.save("interno.txt", "dos", self.read("interno.txt")["etag"])
        self.assertTrue((self.root / "interno.txt").is_symlink())
        self.assertEqual(target.read_bytes(), b"dos")
        self.assertEqual(self.call("post", "delete", 403, path="interno.txt")["code"], "link")
        self.assertEqual(self.call("post", "rename", 403, path="interno.txt", new_path="x.txt")["code"], "link")

    @skipUnless(os.name == "nt", "Las junctions son específicas de Windows.")
    def test_junctions(self):
        from _winapi import CreateJunction

        outside = self.base / "fuera"
        outside.mkdir()
        (outside / "a.txt").write_bytes(b"fuera")
        self.write("src/a.txt", b"")
        self.write("grupo/b.txt", b"")
        links = {"externo": outside, "interno": self.root / "src", "grupo/enlace": outside}
        for name, destination in links.items():
            try:
                CreateJunction(str(destination), str(self.root / name))
            except PermissionError:
                self.skipTest("El entorno no concede permiso para crear junctions.")
        self.assert_everything_is_forbidden("externo/a.txt")
        self.assertEqual(self.call("post", "delete", 403, path="interno", recursive=True)["code"], "link")
        self.call("post", "delete", 200, path="grupo", recursive=True)
        self.assertTrue((outside / "a.txt").exists())
        self.assertTrue((self.root / "src/a.txt").exists())
        for name in ("externo", "interno"):
            (self.root / name).rmdir()

    def test_secret_files_need_acknowledgement(self):
        path = self.write(".env", b"CLAVE=1\n")
        self.write("a.txt", b"")
        self.assertEqual(self.read(".env", 403)["code"], "sensitive")
        data = self.read(".env", acknowledge="true")
        self.assertTrue(data["sensitive"])
        self.assertEqual(self.save(".env", "CLAVE=2\n", data["etag"], 403)["code"], "sensitive")
        self.save(".env", "CLAVE=2\n", data["etag"], acknowledge=True)
        self.assertTrue(self.call("post", "rename", 200, path="a.txt", new_path="tls.key", acknowledge=True)["sensitive"])
        self.call("post", "rename", 200, path="tls.key", new_path="a.txt", acknowledge=True)
        self.assertEqual(path.read_bytes(), b"CLAVE=2\n")
        for name, body in (
            ("create", {"path": "tls.key", "kind": "file"}), ("delete", {"path": ".env"}),
            ("rename", {"path": ".env", "new_path": "notas.txt"}), ("rename", {"path": "a.txt", "new_path": "a.pem"}),
        ):
            with self.subTest(body=body):
                self.assertEqual(self.call("post", name, 403, **body)["code"], "sensitive")
        self.assertTrue(AuditEvent.objects.filter(description__contains="posibles credenciales").exists())

    def test_secret_files_stay_out_of_reach_of_the_agent(self):
        self.write(".env", b"aguja")
        with self.assertRaises(services.FileSystemException):
            registry.execute_tool("read_file", {"filepath": ".env"}, workspace=self.workspace, user=self.user)
        with self.assertRaises(services.FileSystemException):
            CanonicalPathGuard.resolve_in_workspace(self.workspace, ".env")
        self.assertEqual(WorkspaceService.get_tree(self.workspace), [])
        self.assertEqual(WorkspaceService.search_text(self.workspace, "aguja"), [])


class AccessTests(EditorApiTestCase):
    OPERATIONS = [
        ("get", "tree", {}), ("get", "file", {"path": "a.txt"}), ("put", "file", {"path": "a.txt", "content": "x", "etag": "x"}),
        ("post", "create", {"path": "n.txt", "kind": "file"}), ("post", "rename", {"path": "a.txt", "new_path": "n.txt"}),
        ("post", "delete", {"path": "a.txt"}),
    ]

    def setUp(self):
        super().setUp()
        self.path = self.write("a.txt", b"uno")

    def test_only_the_owner_has_access(self):
        self.client.force_login(get_user_model().objects.create_superuser("otra"))
        for method, name, body in self.OPERATIONS:
            with self.subTest(name=name, method=method):
                self.call(method, name, 404, **body)
        self.client.logout()
        for method, name, body in self.OPERATIONS:
            with self.subTest(name=name, method=method, session=False):
                self.assertEqual(self.call(method, name, 401, **body)["code"], "login")
        self.assertEqual(self.path.read_bytes(), b"uno")

    def test_changes_require_csrf(self):
        strict = Client(enforce_csrf_checks=True, headers={"host": "localhost", "origin": "http://localhost"})
        strict.force_login(self.user)
        for method, name, body in self.OPERATIONS[2:]:
            with self.subTest(name=name):
                response = getattr(strict, method)(self.url(name), body, content_type="application/json")
                self.assertEqual(response.status_code, 403)
        self.assertEqual(os.listdir(self.root), ["a.txt"])

    def test_invalid_requests(self):
        self.assertEqual(self.client.get(self.url("delete")).status_code, 405)
        self.assertEqual(self.client.post(self.url("delete"), {"path": "a.txt"}).status_code, 415)
        for raw in (" ", "[]", "{", '{"path": 1}', '{"path": "a.txt", "otro": 1}', '{"path": ""}', "[" * 100_000):
            with self.subTest(raw=raw[:30]):
                response = self.client.post(self.url("delete"), raw, content_type="application/json")
                self.assertEqual(response.status_code, 400)
        self.assertTrue(self.path.exists())

    def test_file_contents_are_not_cached(self):
        response = self.client.get(self.url("file"), {"path": "a.txt"})
        self.assertIn("no-store", response.headers["Cache-Control"])

    def test_missing_workspace_folder(self):
        Workspace.objects.filter(pk=self.workspace.pk).update(root_path=str(self.base / "desconectada"))
        self.assertEqual(self.read("a.txt", 403)["code"], "forbidden")
