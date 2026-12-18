"""Contratos del catálogo tipado y del flujo de aprobación."""

import json
import os
from pathlib import Path
from subprocess import CompletedProcess, TimeoutExpired
from tempfile import TemporaryDirectory
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse

from apps.agents.models import AgentSession, AgentStep
from apps.agents.orchestrator import AgentOrchestrator
from apps.projects.models import Workspace
from apps.projects.services import FileSystemException
from apps.tools.permissions import ApprovalRequiredError, PermissionDeniedError, RiskLevel
from apps.tools.registry import registry


class CatalogTests(TestCase):
    def setUp(self):
        temp = self.enterContext(TemporaryDirectory())
        self.enterContext(patch.dict(os.environ, {"KRONCODE_DATA_DIR": temp}))
        self.root = Path(temp).resolve() / "project"
        self.root.mkdir()
        self.user = get_user_model().objects.create_user(username="developer")
        self.ws = Workspace.objects.create(name="Demo", root_path=str(self.root), user=self.user)
        self.source = self.root / "example.py"
        self.source.write_bytes(b"def example():\r\n    first = 1\r\n    return first\r\n")
        self.args = {"filepath": "example.py"}
        self.session = AgentSession.objects.create(user=self.user, workspace=self.ws, task_description="Demo")

    def invoke(self, name, args, **kwargs):
        return registry.execute_tool(name, args, workspace=self.ws, session=self.session, user=self.user, **kwargs)

    def test_schemas_and_limits(self):
        schemas = json.loads(json.dumps(registry.get_all_schemas()))
        self.assertEqual(len(schemas), len(registry._tools))
        for item in schemas:
            definition = item["function"]
            self.assertFalse(definition["parameters"]["additionalProperties"])
            self.assertIsInstance(registry.get_tool(definition["name"])["risk_level"], RiskLevel)
        for name, args in (
            ("read_file", {**self.args, "start_line": 4, "end_line": 2}),
            ("apply_patch", {**self.args, "hunks": []}),
            ("apply_patch", {**self.args, "dry_run": "false"}),
            ("create_file", {**self.args, "content": 4}),
            ("delete_file", {**self.args, "recursive": True}),
            ("glob_files", {"pattern": "*.py", "limit": 0}),
            ("search_symbols", {"query": ""}),
            ("run_linter_or_build", {**self.args, "task": "shell"}),
            ("install_dependencies", {"wheels": [], "timeout": 0}),
        ):
            with self.subTest(name=name), self.assertRaises(ValueError):
                self.invoke(name, args)

    def test_long_lines_still_redact_credentials(self):
        self.source.write_text("https://demo:private@example.invalid/" + "x" * 50000)
        result = self.invoke("read_file", self.args)
        self.assertNotIn("private", result)
        self.assertIn("[REDACTED]", result)

    def test_read_range_and_bound(self):
        self.assertEqual(self.invoke("read_file", {**self.args, "start_line": 2, "end_line": 2}), "    first = 1\r\n")
        self.source.write_text("x" * 40000)
        result = self.invoke("read_file", self.args)
        self.assertLessEqual(len(result), registry.MAX_OUTPUT)
        self.assertIn("truncado", result)

    def test_globs_ignore_secrets_and_gitignore(self):
        (self.root / ".env").write_text("private")
        (self.root / ".gitignore").write_text("omit.py\n")
        (self.root / "omit.py").touch()
        paths = self.invoke("glob_files", {"pattern": "**/*"}).splitlines()
        self.assertIn("example.py", paths)
        self.assertNotIn("omit.py", paths)
        self.assertNotIn(".env", paths)

    def test_symbols_and_outline(self):
        self.assertIn("example.py:1", self.invoke("search_symbols", {"query": "example"}))
        self.assertIn("example", self.invoke("get_file_outline", self.args))

    def test_diagnostics_are_static(self):
        self.assertIn("Sin errores", self.invoke("get_diagnostics", self.args))
        self.source.write_text("def invalid(:\n")
        self.assertIn("example.py:1:", self.invoke("get_diagnostics", self.args))
        (self.root / "test.json").write_text("{")
        self.assertIn("test.json:1:", self.invoke("get_diagnostics", {"filepath": "test.json"}))

    def test_create_is_exclusive_and_binds_proposal(self):
        args = {"filepath": "new.txt", "content": "hello\n"}
        diff, digest = self.invoke("create_file", {**args, "dry_run": True}, approved=True)
        self.assertEqual(diff, "--- /dev/null\n+++ b/new.txt\n@@ -0,0 +1 @@\n+hello\n")
        self.assertEqual(list(self.root.iterdir()), [self.source])
        with self.assertRaises(FileSystemException):
            self.invoke("create_file", {**args, "content": "other"}, approved=True, expected_digest=digest)
        self.invoke("create_file", args, approved=True, expected_digest=digest)
        target = self.root / "new.txt"
        self.assertEqual(target.read_bytes(), b"hello\n")
        with self.assertRaises(FileSystemException):
            self.invoke("create_file", args, approved=True, expected_digest=digest)
        self.assertFalse(list(self.root.glob(".kroncode-*")))

    def test_multi_hunk_is_atomic_and_preserves_indent_crlf(self):
        args = {**self.args, "hunks": [
            {"start_line": 1, "old": "first = 1", "new": "answer = 42"},
            {"start_line": 4, "old": "return first", "new": "return answer"},
        ]}
        original = self.source.read_bytes()
        diff, digest = self.invoke("apply_patch", args, preview=True)
        self.assertIn("+    answer = 42\r\n", diff)
        self.assertEqual(self.source.read_bytes(), original)
        with self.assertRaises(ApprovalRequiredError):
            self.invoke("apply_patch", args, expected_digest=digest)
        self.invoke("apply_patch", args, approved=True, expected_digest=digest)
        self.assertEqual(self.source.read_bytes(), b"def example():\r\n    answer = 42\r\n    return answer\r\n")

    def test_ambiguous_overlapping_or_distant_hunks_never_write(self):
        self.source.write_bytes(b"x\nx\ny\n")
        for lines in ([(1, "x")], [(1, "x\nx"), (2, "x\ny")], [(3, "y"), (40, "x")]):
            hunks = [{"start_line": n, "old": old, "new": "other"} for n, old in lines]
            with self.assertRaises(FileSystemException):
                self.invoke("apply_patch", {**self.args, "hunks": hunks}, preview=True)
            self.assertEqual(self.source.read_bytes(), b"x\nx\ny\n")

    def test_delete_rechecks_file_and_approval(self):
        diff, digest = self.invoke("delete_file", self.args, preview=True)
        self.assertIn("+++ /dev/null", diff)
        with self.assertRaises(ApprovalRequiredError):
            self.invoke("delete_file", self.args, expected_digest=digest)
        self.source.write_text("changed")
        with self.assertRaises(FileSystemException):
            self.invoke("delete_file", self.args, approved=True, expected_digest=digest)
        self.assertTrue(self.source.exists())
        _, digest = self.invoke("delete_file", self.args, preview=True)
        self.invoke("delete_file", self.args, approved=True, expected_digest=digest)
        self.assertFalse(self.source.exists())

    def test_binaries_and_oversize_diffs(self):
        self.source.write_bytes(b"\0binary")
        with self.assertRaises(FileSystemException):
            self.invoke("delete_file", self.args, preview=True)
        with self.assertRaises(FileSystemException):
            self.invoke("read_file", self.args)
        with self.assertRaises(FileSystemException):
            self.invoke("create_file", {"filepath": "big.txt", "content": "x" * 25000}, preview=True)
        self.assertFalse((self.root / "big.txt").exists())

    def test_protected_paths_and_read_only_sessions(self):
        for path in ("../outside", ".git/config", ".env", "id_rsa"):
            with self.assertRaises(PermissionDeniedError):
                self.invoke("create_file", {"filepath": path, "content": "x"}, preview=True)
        for mode in ("ask", "plan"):
            AgentSession.objects.filter(pk=self.session.pk).update(mode=mode)
            with self.assertRaises(PermissionDeniedError):
                self.invoke("delete_file", self.args, preview=True)
            with self.assertRaises(PermissionDeniedError):
                self.invoke("run_linter_or_build", {**self.args, "task": "build"}, approved=True)

    @patch("apps.agents.orchestrator.InferenceGateway")
    def test_agent_uses_preview_digest(self, inference):
        from apps.agents.testing import inline_runner, script
        from apps.inference.contracts import GenerationResult

        script(inference, GenerationResult(text="TERMINADO: listo", finish_reason="stop"))
        self.enterContext(inline_runner())
        step = AgentStep(session=self.session)
        AgentOrchestrator(self.session).prepare_tool_step(step, "create_file", {"filepath": "new.txt", "content": "ok"})
        step.save()
        self.session.save()
        self.assertFalse(step.is_approved)
        self.assertIn("+ok", step.tool_result)
        self.client.force_login(self.user)
        self.client.post(reverse("session_approve", args=[self.session.pk]), {"step_id": step.pk},
                         HTTP_HOST="localhost", HTTP_ORIGIN="http://localhost")
        self.assertEqual((self.root / "new.txt").read_text(), "ok")

    def fake_venv(self):
        folder = self.root / ".venv"
        python = folder / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
        python.parent.mkdir(parents=True)
        python.touch()
        (folder / "pyvenv.cfg").touch()
        return str(python)

    @patch("apps.tools.catalog.execution.run_supervised")
    def test_wheel_only_install_and_timeout(self, run):
        python = self.fake_venv()
        (self.root / "package.whl").touch()
        args = {"wheels": ["package.whl"]}
        with self.assertRaises(ApprovalRequiredError):
            self.invoke("install_dependencies", args)
        with self.assertRaises(PermissionDeniedError):
            self.invoke("install_dependencies", {"wheels": ["https://example.invalid/package.whl"]}, approved=True)
        run.assert_not_called()
        run.return_value = CompletedProcess([], 0, "ok", "")
        self.invoke("install_dependencies", args, approved=True)
        argv = run.call_args.args[0]
        self.assertEqual(argv[0], python)
        self.assertIn("--no-index", argv)
        self.assertIn("--no-deps", argv)
        self.assertIs(run.call_args.kwargs["shell"], False)
        run.side_effect = TimeoutExpired(argv, 1)
        with self.assertRaisesMessage(FileSystemException, "Timeout"):
            self.invoke("install_dependencies", args, approved=True)

    @patch("apps.tools.catalog.execution.run_supervised")
    def test_lint_and_build_argv(self, run):
        with self.assertRaises(FileSystemException):
            self.invoke("run_linter_or_build", {**self.args, "task": "lint"}, approved=True)
        python = self.fake_venv()
        run.return_value = CompletedProcess([], 0, "ok", "")
        for task, module in (("lint", "ruff"), ("build", "py_compile")):
            self.invoke("run_linter_or_build", {**self.args, "task": task, "timeout": 7}, approved=True)
            self.assertEqual(run.call_args.args[0][:4], [python, "-I", "-m", module])
            self.assertEqual(run.call_args.kwargs["timeout"], 7)
            self.assertIs(run.call_args.kwargs["shell"], False)
