import json
import os
import shutil
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import skipUnless
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.test import TestCase

from apps.agents.checkpoints import CheckpointManager
from apps.agents.models import AgentSession
from apps.projects.git_manager import GitManager
from apps.projects.models import Workspace
from apps.projects.services import FileSystemException
from apps.tools.permissions import (
    ApprovalRequiredError, Isolation, OperationMode, PermissionDecision, PermissionDeniedError,
    PermissionEngine, PermissionPolicy, RiskLevel,
)
from apps.tools.registry import registry


@skipUnless(shutil.which("git"), "Git CLI")
class GitToolTests(TestCase):
    def setUp(self):
        temp = Path(self.enterContext(TemporaryDirectory())).resolve()
        self.enterContext(patch.dict(os.environ, {"KRONCODE_DATA_DIR": str(temp / "data")}))
        self.root = temp / "repo"
        self.root.mkdir()
        self.user = get_user_model().objects.create_user("dev")
        self.ws = Workspace.objects.create(name="repo", user=self.user, root_path=str(self.root))
        self.session = AgentSession.objects.create(user=self.user, workspace=self.ws, task_description="test")
        self.git = GitManager(self.ws)
        self.git.init()
        self.git._run("config", "user.name", "Dev")
        self.git._run("config", "user.email", "dev@example.org")
        self.path = "-mi código.txt"
        (self.root / self.path).write_bytes(b"old\n")
        self.git.stage(self.path)
        self.git.commit("initial")

    def invoke(self, tool, approved=False, **args):
        return registry.execute_tool(tool, args, workspace=self.ws, user=self.user,
                                     approved=approved, session=self.session)

    def change(self, path, data=b"new\n"):
        target = self.root / path
        original = target.read_bytes() if target.exists() else None
        CheckpointManager(self.session).recorder()(path, target, original, data)
        target.write_bytes(data)

    def test_modes(self):
        for mode in OperationMode:
            for name in ("git_status", "git_log", "git_diff", "git_branches",
                         "git_create_branch", "git_stage", "git_commit"):
                tool = registry.get_tool(name)
                decision = PermissionEngine.evaluate(
                    mode=mode, policy=PermissionPolicy(), name=name, risk=tool["risk_level"],
                    workspace=self.ws, isolation=Isolation(worktree=True),
                )
                if tool["mutating"]:
                    self.assertEqual(tool["risk_level"], RiskLevel.R4)
                    self.assertEqual(decision, PermissionDecision.REQUIRE_APPROVAL
                                     if mode == OperationMode.AGENT else PermissionDecision.DENY)
                else:
                    self.assertEqual(decision, PermissionDecision.ALLOW)
        for name, args in (("git_create_branch", {"name": "topic"}),
                           ("git_stage", {"files": [self.path]}),
                           ("git_commit", {"files": [self.path], "message": "text"})):
            with self.assertRaises(ApprovalRequiredError):
                self.invoke(name, **args)

    def test_read_tools_and_forbidden_commands(self):
        self.session.mode = "ask"
        self.session.save()
        (self.root / self.path).write_bytes(b"personal\n")
        self.assertIn("personal", self.invoke("git_diff", filepath=self.path))
        self.assertIn(self.path, self.invoke("git_status"))
        self.assertEqual(json.loads(self.invoke("git_log"))[0]["subject"], "initial")
        self.assertTrue(json.loads(self.invoke("git_branches")))
        self.session.mode = "agent"
        self.session.save()
        for command in ("reset --hard", "clean -fd", "push --force", "checkout -- .", "restore ."):
            self.assertIsNone(registry.get_tool("git_" + command.split()[0]))
            with self.assertRaises((FileSystemException, ValueError)):
                self.invoke("run_command", True, executable="git", args=command.split())
        self.assertEqual((self.root / self.path).read_bytes(), b"personal\n")

    def test_only_session_files_and_literal_names(self):
        (self.root / "other").write_bytes(b"personal\n")
        self.git.stage("other")
        self.change(self.path)
        self.change("second")
        files = [self.path, "second"]
        self.invoke("git_stage", True, files=files)
        self.invoke("git_commit", True, files=files, message="literal & text")
        self.assertEqual(self.git.status()["files"], [{"xy": "A.", "path": "other"}])
        self.assertEqual(self.git._run("log", "-1", "--format=%B").strip(), "literal & text")

    def test_protect_user_changes(self):
        for paths in ([], ["."], [self.path], ["../outside"], [".git/config"]):
            with self.assertRaises((FileSystemException, ValueError)):
                self.invoke("git_stage", True, files=paths)
        (self.root / self.path).write_bytes(b"before session\n")
        self.change(self.path)
        with self.assertRaises(PermissionDeniedError):
            self.invoke("git_commit", True, files=[self.path], message="oops")
        self.change("added")
        (self.root / "added").write_bytes(b"user edit\n")
        with self.assertRaises(PermissionDeniedError):
            self.invoke("git_stage", True, files=["added"])
        self.assertEqual(self.git._run("diff", "--cached"), "")

    def test_optional_profile(self):
        self.ws.git_preferences = {"gitflow": True, "conventional_commits": True,
                                   "coauthors": ["Test Person <test@example.org>"]}
        self.ws.save()
        with self.assertRaises(PermissionDeniedError):
            self.invoke("git_create_branch", True, name="topic")
        self.invoke("git_create_branch", True, name="feature/test")
        self.change(self.path)
        with self.assertRaises(PermissionDeniedError):
            self.invoke("git_commit", True, files=[self.path], message="oops")
        self.invoke("git_commit", True, files=[self.path], message="feat(repo): test")
        self.assertIn("Co-authored-by: Test Person <test@example.org>", self.git._run("log", "-1", "--format=%B"))
        self.ws.git_preferences = {"coauthors": ["Bad\nTrailer: <a@b>"]}
        with self.assertRaises(ValidationError):
            self.ws.save()

    def test_failed_staging_stops_commit(self):
        self.change(self.path)
        with patch.object(GitManager, "stage_files", side_effect=FileSystemException("failed")), \
                patch.object(GitManager, "commit_files") as commit:
            with self.assertRaises(FileSystemException):
                self.invoke("git_commit", True, files=[self.path], message="test")
            commit.assert_not_called()

    def test_index_and_policy_are_checked_even_after_approval(self):
        self.change(self.path)
        file = self.root / self.path
        file.write_bytes(b"user index\n")
        self.git.stage(self.path)
        file.write_bytes(b"new\n")
        with self.assertRaises(PermissionDeniedError):
            self.invoke("git_commit", True, files=[self.path], message="oops")
        self.assertIn("user index", self.git.diff(self.path, staged=True))
        self.ws.permission_policy = {"denied_tools": ["git_create_branch"]}
        self.ws.save()
        with self.assertRaises(PermissionDeniedError):
            self.invoke("git_create_branch", True, name="blocked")

    def test_filters_and_sensitive_paths(self):
        with self.assertRaises(PermissionDeniedError):
            self.invoke("git_diff", filepath=".env")
        self.git._run("config", "filter.example.clean", "unused")
        with self.assertRaises(PermissionDeniedError):
            self.invoke("git_status")
