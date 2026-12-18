from pathlib import Path
from subprocess import CompletedProcess, TimeoutExpired
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.test import TestCase

from apps.projects.services import FileSystemException
from ..registry import registry


class WorkspaceToolTests(TestCase):
    def setUp(self):
        temporary = TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name).resolve()
        self.user = get_user_model().objects.create_user(username="tool-owner")
        self.workspace = SimpleNamespace(root_path=str(self.root), user_id=self.user.pk)

    def invoke(self, name, args, **options):
        return registry.execute_tool(name, args, workspace=self.workspace, user=self.user, **options)

    def preview(self, args):
        return self.invoke("replace_file_content", args, preview=True)

    def test_workspace_comes_from_server_context(self):
        (self.root / "readme.txt").write_text("local", encoding="utf-8")
        args = {"workspace_id": 999, "filepath": "readme.txt"}
        self.assertEqual(self.invoke("read_file", args), "local")
        self.assertNotIn("workspace_id", registry.get_tool("read_file")["schema"].model_fields)
        with self.assertRaises(FileSystemException):
            registry.execute_tool(
                "read_file", args, workspace=self.workspace, user=SimpleNamespace(pk=self.user.pk + 1),
            )

    def test_sensitive_files_are_blocked_for_reading_and_editing(self):
        for filename in (".env", ".ENV.local", "server.pem", "server.key", "id_rsa.pub", ".git/hooks/pre-commit"):
            with self.subTest(filename=filename):
                target = self.root / filename
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_text("example", encoding="utf-8")
                with self.assertRaises(FileSystemException):
                    self.invoke("read_file", {"filepath": filename})
                with self.assertRaises(FileSystemException):
                    self.preview({"filepath": filename, "target_content": "example", "replacement_content": "new"})
                self.assertEqual(target.read_text(encoding="utf-8"), "example")

    def test_edit_uses_current_preview_and_preserves_crlf(self):
        path = self.root / "source.txt"
        path.write_bytes(b"first\r\nsecond\r\n")
        args = {"filepath": "source.txt", "target_content": "first\nsecond", "replacement_content": "updated\nsecond"}
        diff, digest = self.preview(args)
        self.assertIn("+updated", diff)
        self.assertEqual(path.read_bytes(), b"first\r\nsecond\r\n")
        with self.assertRaises(FileSystemException):
            self.invoke("replace_file_content", args, expected_digest=digest)
        self.invoke("replace_file_content", args, approved=True, expected_digest=digest)
        self.assertEqual(path.read_bytes(), b"updated\r\nsecond\r\n")

    def test_edit_rejects_ambiguous_match_and_preserves_changes_after_preview(self):
        path = self.root / "source.txt"
        args = {"filepath": "source.txt", "target_content": "example", "replacement_content": "new"}
        path.write_text("example example", encoding="utf-8")
        with self.assertRaises(FileSystemException):
            self.preview(args)
        path.write_text("example", encoding="utf-8")
        _, digest = self.preview(args)
        path.write_text("example changed", encoding="utf-8")
        with self.assertRaises(FileSystemException):
            self.invoke("replace_file_content", args, approved=True, expected_digest=digest)
        self.assertEqual(path.read_text(encoding="utf-8"), "example changed")

    @patch("apps.tools.catalog.execution.run_supervised")
    def test_subprocess_rejects_free_commands_and_invalid_test_selectors(self, run):
        with self.assertRaises(ValueError):
            self.invoke("run_command", {"command": "python --version"}, approved=True)
        with self.assertRaises(FileSystemException):
            self.invoke("run_command", {"executable": "python", "args": ["--version", "&"]}, approved=True)
        for selector in ("../other", "--option", "one;two", "one && two"):
            with self.subTest(selector=selector), self.assertRaises(FileSystemException):
                self.invoke("run_tests", {"test_path": selector}, approved=True)
        run.assert_not_called()

    @patch.dict("os.environ", {"KRON_TEST_SECRET": "example"})
    @patch("apps.tools.catalog.execution.run_supervised")
    def test_subprocess_uses_argv_clean_environment_and_approval(self, run):
        run.return_value = CompletedProcess([], 0, "Python", "")
        args = {"executable": "python", "args": ["--version"]}
        with self.assertRaises(FileSystemException):
            self.invoke("run_command", args)
        run.assert_not_called()
        self.assertIn("Exit code: 0", self.invoke("run_command", args, approved=True))
        argv, = run.call_args.args
        self.assertEqual(argv[1:], ["--version"])
        self.assertIs(run.call_args.kwargs["shell"], False)
        self.assertEqual(run.call_args.kwargs["cwd"], self.root)
        self.assertNotIn("KRON_TEST_SECRET", run.call_args.kwargs["env"])
        run.side_effect = TimeoutExpired(argv, 1)
        with self.assertRaisesMessage(FileSystemException, "Timeout"):
            self.invoke("run_command", args, approved=True)

    @patch("apps.tools.catalog.execution.run_supervised")
    def test_run_tests_selects_django_or_pytest(self, run):
        run.return_value = CompletedProcess([], 0, "OK", "")
        self.invoke("run_tests", {}, approved=True)
        self.assertEqual(run.call_args.args[0][1:], ["-P", "-m", "pytest"])
        script = self.root / "manage.py"
        script.touch()
        self.invoke("run_tests", {"test_path": "apps.tools"}, approved=True)
        self.assertEqual(run.call_args.args[0][1:], [str(script), "test", "apps.tools"])

    @patch("apps.tools.catalog.execution._git_executable", return_value="git")
    @patch("apps.tools.catalog.execution.run_supervised")
    def test_git_keeps_operands_literal_and_stops_after_failed_staging(self, run, git):
        (self.root / ".git").mkdir()
        target = "-file; name.txt"
        message = "Literal message & text"
        run.return_value = CompletedProcess([], 0, "OK", "")
        self.invoke("git_commit", {"files": target, "message": message}, approved=True)
        add, commit = (call.args[0] for call in run.call_args_list)
        self.assertEqual(add[-3:], ["add", "--", target])
        self.assertEqual(commit[-6:], ["commit", "--only", "-m", message, "--", target])
        self.assertIn("--literal-pathspecs", add)
        self.invoke("git_restore", {"target": target}, approved=True)
        self.assertEqual(run.call_args.args[0][-3:], ["restore", "--", target])
        run.reset_mock()
        run.return_value = CompletedProcess([], 1, "", "failed")
        self.assertIn("Exit code: 1", self.invoke("git_commit", {"files": target, "message": message}, approved=True))
        run.assert_called_once()
