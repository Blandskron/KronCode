"""Lista de archivos para la apertura rápida (`Ctrl+P`): `.gitignore`, enlaces, credenciales y límite."""

import os
import time
from unittest import skipUnless

from django.contrib.auth import get_user_model

from apps.projects import files
from apps.projects.models import Workspace

from .test_editor_api import EditorApiTestCase


class QuickOpenPathsTests(EditorApiTestCase):
    def paths(self, expected=200):
        return self.call("get", "paths", expected)

    def test_lists_every_file_sorted_and_skips_internal_folders(self):
        for name in ("src/Main.py", "src/app/views.py", "README.md", "b.txt", ".git/config", "node_modules/x/index.js",
                     "__pycache__/a.pyc", "venv/lib/a.py", "src/__pycache__/b.pyc"):
            self.write(name, b"")
        (self.root / "vacía").mkdir()
        data = self.paths()
        self.assertEqual(data["paths"], ["b.txt", "README.md", "src/app/views.py", "src/Main.py"])
        self.assertEqual((data["sensitive"], data["truncated"], data["limit"]), ([], False, files.MAX_PATHS))

    def test_follows_gitignore_files_like_git(self):
        self.write(".gitignore", b"*.log\nbuild/\n/raiz.txt\n!importante.log\n# comentario\n")
        self.write("src/.gitignore", b"generado/\n!depurar.log\n*.tmp\n")
        for name in ("a.log", "importante.log", "build/out.js", "src/build/x.js", "raiz.txt", "src/raiz.txt",
                     "src/b.log", "src/depurar.log", "src/generado/c.py", "src/d.tmp", "e.tmp", "src/main.py"):
            self.write(name, b"")
        self.assertEqual(self.paths()["paths"], [
            ".gitignore", "e.tmp", "importante.log", "src/.gitignore", "src/depurar.log", "src/main.py", "src/raiz.txt",
        ])

    def test_unreadable_or_huge_gitignore_is_ignored(self):
        self.write(".gitignore", b"*.txt\n" + b"#" * files._MAX_IGNORE_BYTES)
        self.write("a.txt", b"")
        self.assertIn("a.txt", self.paths()["paths"])
        (self.root / ".gitignore").unlink()
        (self.root / ".gitignore").mkdir()
        self.assertEqual(self.paths()["paths"], ["a.txt"])

    def test_marks_files_with_credentials(self):
        for name in (".env", ".env.example", "certs/tls.key", "a.txt"):
            self.write(name, b"")
        data = self.paths()
        self.assertEqual(data["paths"], [".env", ".env.example", "a.txt", "certs/tls.key"])
        self.assertEqual(sorted(data["sensitive"]), [".env", "certs/tls.key"])

    def test_stops_at_the_limit_keeping_the_shallowest_files(self):
        for name in ("a.txt", "b.txt", "c/d.txt", "c/e/f.txt"):
            self.write(name, b"")
        data = files.list_paths(self.workspace, limit=3)
        self.assertEqual((data["paths"], data["truncated"]), (["a.txt", "b.txt", "c/d.txt"], True))
        self.assertFalse(files.list_paths(self.workspace, limit=4)["truncated"])

    def test_symlinks_inside_are_listed_and_outside_are_not(self):
        outside = self.base / "fuera"
        outside.mkdir()
        (outside / "secreto.txt").write_bytes(b"fuera")
        self.write("real.txt", b"")
        self.write(".env", b"")
        try:
            (self.root / "externo").symlink_to(outside, target_is_directory=True)
            (self.root / "externo.txt").symlink_to(outside / "secreto.txt")
            (self.root / "interno.txt").symlink_to(self.root / "real.txt")
            (self.root / "notas.txt").symlink_to(self.root / ".env")
            (self.root / "roto.txt").symlink_to(self.root / "no-existe.txt")
        except OSError as exc:
            if getattr(exc, "winerror", None) == 1314:
                self.skipTest("Windows no concede permiso para crear enlaces simbólicos.")
            raise
        data = self.paths()
        self.assertEqual(data["paths"], [".env", "interno.txt", "notas.txt", "real.txt"])
        self.assertEqual(sorted(data["sensitive"]), [".env", "notas.txt"])

    @skipUnless(os.name == "nt", "Las junctions son específicas de Windows.")
    def test_junctions_are_not_followed(self):
        from _winapi import CreateJunction

        outside = self.base / "fuera"
        outside.mkdir()
        (outside / "a.txt").write_bytes(b"")
        self.write("src/b.txt", b"")
        try:
            CreateJunction(str(outside), str(self.root / "externo"))
            CreateJunction(str(self.root / "src"), str(self.root / "interno"))
        except PermissionError:
            self.skipTest("El entorno no concede permiso para crear junctions.")
        self.addCleanup(lambda: [(self.root / name).rmdir() for name in ("externo", "interno")])
        self.assertEqual(self.paths()["paths"], ["src/b.txt"])

    def test_large_workspace_is_listed_quickly(self):
        for folder in range(40):
            directory = self.root / f"paquete{folder}"
            directory.mkdir()
            for number in range(100):
                (directory / f"modulo{number}.py").write_bytes(b"")
        self.write(".gitignore", b"*.pyc\n")
        start = time.perf_counter()
        data = self.paths()
        elapsed = time.perf_counter() - start
        self.assertEqual(len(data["paths"]), 4001)
        # Con margen para equipos de CI lentos; en un portátil tarda unos 0,2 s.
        self.assertLess(elapsed, 5)

    def test_only_the_owner_reaches_the_list(self):
        self.write("a.txt", b"")
        self.client.logout()
        self.assertEqual(self.paths(401)["code"], "login")
        other = get_user_model().objects.create_user("otra")
        self.client.force_login(other)
        self.assertEqual(self.paths(404)["code"], "not_found")
        self.client.force_login(self.user)
        self.assertEqual(self.client.post(self.url("paths")).status_code, 405)

    def test_missing_workspace_folder_is_an_error(self):
        Workspace.objects.filter(pk=self.workspace.pk).update(root_path=str(self.base / "no-existe"))
        self.assertEqual(self.paths(403)["code"], "forbidden")
