import shutil
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import skipUnless
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.test import Client, TestCase
from django.urls import reverse

from apps.projects.git_manager import GitManager
from apps.projects.models import Workspace
from apps.projects.services import FileSystemException


class GitTests(TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.user = get_user_model().objects.create_user("owner")
        self.workspace = Workspace.objects.create(user=self.user, name="Repo", root_path=str(self.root))
        self.manager = GitManager(self.workspace)
        self.url = reverse("project_git", args=[self.workspace.pk])
        self.client = Client(headers={"host": "localhost", "origin": "http://localhost"})

    def test_missing(self):
        with patch("apps.projects.git_manager.shutil.which", return_value=None):
            self.assertEqual(GitManager(self.workspace).status()["state"], "git_missing")

    def test_access(self):
        self.assertEqual(self.client.get(self.url).status_code, 401)
        self.client.force_login(get_user_model().objects.create_user("other"))
        self.assertEqual(self.client.get(self.url).status_code, 404)
        self.client.force_login(self.user)
        for action, code in [("_run", 400), ("status", 200)]:
            response = self.client.post(self.url, {"action": action}, content_type="application/json")
            self.assertEqual(response.status_code, code, response.content)

    @skipUnless(shutil.which("git"), "Git CLI")
    def test_workflow(self):
        git = self.manager
        self.assertTrue(git.status()["can_init"])
        git.init()
        for key, value in [("user.name", "Test"), ("user.email", "test@example.org")]:
            git._run("config", "--local", key, value)
        self.assertEqual(git.log(), [])
        path = "-f"
        file = self.root / path
        file.write_bytes(b"first\n")
        git.stage(path)
        git.unstage(path)
        self.assertTrue(file.exists())
        git.stage(path)
        git.commit("primero")
        branch = git.status()["branch"]["head"]
        git.switch("feature/test", create=True)
        self.assertIn("feature/test", git.branches())
        git.switch(branch)
        name = "con acénto.txt"
        file.rename(self.root / name)
        git.stage(path)
        git.stage(name)
        self.assertEqual(git.status()["files"], [{"xy": "R.", "path": name, "original": path}])
        git.commit("cambio")
        self.assertEqual(git.log(1)[0]["subject"], "cambio")
        (self.root / name).write_bytes(b"second\n")
        self.assertIn("+second", git.diff(name))
        git.stage(name)
        self.assertIn("+second", git.diff(name, staged=True))
        git.unstage(name)
        self.assertFalse(git.diff(name, staged=True))
        nested = self.root / "source"
        nested.mkdir()
        self.workspace.root_path = str(nested)
        GitManager(self.workspace).init()
        git.clone("source", "copy")
        self.assertTrue((self.root / "copy" / ".git").is_dir())
        with self.assertRaises(FileSystemException):
            git.clone("source", "copy")

    def test_invalid_arguments(self):
        git = self.manager
        with patch("apps.projects.git_manager.subprocess.run") as run:
            for source, dest in [("--upload-pack=x", "copy"), ("https://secret@example.org/a", "copy"),
                                 ("https://example.org/a", "../outside")]:
                with self.assertRaises(FileSystemException):
                    git.clone(source, dest)
            with self.assertRaises(FileSystemException):
                git.switch("--upload-pack=x")
            for path in ("../outside", ".git/config", ".env", "."):
                with self.assertRaises(FileSystemException):
                    git.stage(path)
            run.assert_not_called()
