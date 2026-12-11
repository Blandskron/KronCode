import os
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest import skipUnless
from unittest.mock import patch

from django.test import SimpleTestCase

from apps.projects.services import CanonicalPathGuard, FileSystemException, WorkspaceService

class TestWorkspaceService(SimpleTestCase):
    def setUp(self):
        temporary = TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.base = Path(temporary.name).resolve()
        self.root = self.base / "workspace"
        self.root.mkdir()
        self.workspace = SimpleNamespace(root_path=str(self.root))

    def test_is_safe_path_valid(self):
        self.assertTrue(WorkspaceService.is_safe_path(self.root, self.root / "src/main.py"))
        
    def test_is_safe_path_invalid_traversal(self):
        self.assertFalse(WorkspaceService.is_safe_path(self.root, self.root / "../secret.txt"))
        
    def test_is_safe_path_invalid_prefix(self):
        self.assertFalse(WorkspaceService.is_safe_path(self.root, self.base / "workspace_other" / "file.txt"))

    def test_environment_example_is_visible_but_environment_file_is_protected(self):
        (self.root / ".env").write_text("needle", encoding="utf-8")
        (self.root / ".env.example").write_text("needle", encoding="utf-8")
        self.assertEqual([item["name"] for item in WorkspaceService.get_tree(self.workspace)], [".env.example"])
        self.assertEqual([item["file"] for item in WorkspaceService.search_text(self.workspace, "needle")], [".env.example"])

    def test_resolved_destination_must_stay_in_workspace(self):
        original_resolve = CanonicalPathGuard._resolve
        alias = self.root / "external"

        def resolve(path, *, strict=False):
            if path == alias:
                return self.base / "outside"
            return original_resolve(path, strict=strict)

        with patch.object(CanonicalPathGuard, "_resolve", side_effect=resolve):
            with self.assertRaises(FileSystemException):
                CanonicalPathGuard.resolve_in_workspace(self.workspace, "external")

    def test_symlink_and_sensitive_alias_are_blocked(self):
        outside = self.base / "outside.txt"
        outside.write_text("needle", encoding="utf-8")
        secret = self.root / ".env"
        secret.write_text("needle", encoding="utf-8")
        try:
            (self.root / "external.txt").symlink_to(outside)
            (self.root / "internal.txt").symlink_to(secret)
        except OSError as exc:
            if getattr(exc, "winerror", None) == 1314:
                self.skipTest("Windows no concede permiso para crear enlaces simbólicos.")
            raise
        for name in ("external.txt", "internal.txt"):
            with self.subTest(name=name), self.assertRaises(FileSystemException):
                CanonicalPathGuard.resolve_in_workspace(self.workspace, name)
        self.assertEqual(WorkspaceService.get_tree(self.workspace), [])
        self.assertEqual(WorkspaceService.search_text(self.workspace, "needle"), [])

    @skipUnless(os.name == "nt", "Las junctions son específicas de Windows.")
    def test_real_junction_cannot_escape_and_cannot_replace_workspace_root(self):
        from _winapi import CreateJunction

        outside = self.base / "outside"
        outside.mkdir()
        (outside / "file.txt").write_text("needle", encoding="utf-8")
        junction = self.root / "external"
        try:
            CreateJunction(str(outside), str(junction))
        except PermissionError:
            self.skipTest("El entorno no concede permiso para crear junctions.")
        self.addCleanup(junction.rmdir)
        self.assertFalse(CanonicalPathGuard.is_safe_path(self.root, junction / "file.txt"))
        self.assertEqual(WorkspaceService.search_text(self.workspace, "needle"), [])
        redirected = SimpleNamespace(root_path=str(junction))
        with self.assertRaises(FileSystemException):
            CanonicalPathGuard.workspace_root(redirected)
