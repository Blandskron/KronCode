"""Matriz de permisos y contratos de ejecución de KC-07-T01."""

import os
from itertools import product
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import Mock, patch

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse

from apps.agents.models import AgentPlan, AgentSession, AgentStep
from apps.agents.orchestrator import AgentOrchestrator
from apps.audit.models import AuditEvent
from apps.projects.models import Workspace
from apps.runtime.sandbox import SandboxLevel
from apps.tools.builtins import ToolArgs
from apps.tools.permissions import (
    ApprovalRequiredError, Isolation, OperationMode, PermissionDecision, PermissionDeniedError,
    PermissionEngine, PermissionPolicy, RiskLevel,
)
from apps.tools.registry import registry


class PermissionTests(TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.user = get_user_model().objects.create_user(username="owner")
        self.ws = Workspace.objects.create(user=self.user, root_path=str(self.root), name="demo")
        self.session = AgentSession.objects.create(user=self.user, workspace=self.ws, task_description="demo")
        self.file = self.root / "demo.txt"
        self.file.write_text("original")
        self.client.force_login(self.user)

    def invoke(self, name, args, **options):
        return registry.execute_tool(name, args, user=self.user, workspace=self.ws, session=self.session, **options)

    def policy(self, **values):
        Workspace.objects.filter(pk=self.ws.pk).update(permission_policy=values)

    def mode(self, mode):
        AgentSession.objects.filter(pk=self.session.pk).update(mode=mode)

    def test_mode_risk_and_path_matrix(self):
        allow, ask, deny = PermissionDecision
        matrix = {
            OperationMode.ASK: (allow, deny, deny, deny, deny, deny),
            OperationMode.PLAN: (allow, allow, deny, deny, deny, deny),
            OperationMode.AGENT: (allow, allow, ask, ask, ask, deny),
            OperationMode.AUTONOMOUS: (allow, allow, allow, allow, deny, deny),
        }
        names = ("read_file", "write_plan", "replace_file_content", "run_tests", "git_commit", "unknown")
        paths = ("demo.txt", "../outside", ".env", ".git/config", ".GIT/hooks/pre-commit", "id_rsa")
        for mode, (idx, risk), path in product(OperationMode, enumerate(RiskLevel), paths):
            with self.subTest(mode=mode, risk=risk, path=path):
                valid = path == "demo.txt"
                expected = matrix[mode][idx] if valid else deny
                result = PermissionEngine.evaluate(
                    mode=mode, name=names[idx], policy=PermissionPolicy(), risk=risk,
                    paths=[] if risk == RiskLevel.R1 and valid else [path],
                    workspace=self.ws, isolation=Isolation(True, SandboxLevel.FULL),
                )
                self.assertEqual(result, expected)

    def test_read_only_modes_never_execute_even_after_approval(self):
        calls = {
            "replace_file_content": {"filepath": "demo.txt", "target_content": "original", "replacement_content": "x"},
            "run_command": {"executable": "python", "args": ["--version"]},
            "run_tests": {}, "git_create_branch": {"name": "topic"}, "git_stage": {"files": ["demo.txt"]},
            "git_commit": {"files": ["demo.txt"], "message": "update"},
        }
        for mode in ("ask", "plan"):
            self.mode(mode)
            for name, args in calls.items():
                with self.subTest(mode=mode, tool=name), patch.dict(registry.get_tool(name), func=Mock()):
                    with self.assertRaises(PermissionDeniedError):
                        self.invoke(name, args, approved=True)
                    registry.get_tool(name)["func"].assert_not_called()
            with self.assertRaises(PermissionDeniedError):
                self.invoke("replace_file_content", calls["replace_file_content"], preview=True)
        self.assertEqual(self.file.read_text(), "original")
        self.assertEqual(AuditEvent.objects.filter(action="permission", description__startswith="DENIED").count(), 14)

    def test_plan_is_session_scoped_and_never_written_in_workspace(self):
        data = {"objective": "Revisar", "steps": ["Analizar", "Presentar"]}
        self.mode("ask")
        with self.assertRaises(PermissionDeniedError):
            self.invoke("write_plan", data, approved=True)
        self.mode("plan")
        self.invoke("write_plan", data)
        self.assertEqual(AgentPlan.objects.get(session=self.session).steps, data["steps"])
        self.assertEqual(list(self.root.iterdir()), [self.file])

    def test_shell_and_destructive_git_blocked(self):
        with patch("apps.tools.catalog.execution.run_supervised") as run:
            for exe, args in (("cmd.exe", ["/c"]), ("powershell", ["-c"]), ("sh", ["-c"]),
                              ("git", ["push", "--force"]), ("git", ["reset", "--hard"])):
                with self.assertRaises(PermissionDeniedError):
                    self.invoke("run_command", {"executable": exe, "args": args}, approved=True)
            run.assert_not_called()

    def test_untrusted_metadata_and_unknown_tools(self):
        with patch.dict(registry._tools):
            callback = Mock()
            registry.register("unclassified", callback, ToolArgs, "")
            registry.register("network", callback, ToolArgs, "", risk_level=RiskLevel.R0, network=True)
            for name in ("unclassified", "network", "unknown-secret-name"):
                with self.assertRaises(PermissionDeniedError):
                    self.invoke(name, {}, approved=True)
            callback.assert_not_called()
        self.assertFalse(AuditEvent.objects.filter(description__contains="unknown-secret-name").exists())

    def test_autonomous_requires_verified_isolation_and_exact_argv(self):
        self.mode("autonomous")
        self.policy(autonomous_commands=[["python", "--version"]])
        args = {"executable": "python", "args": ["--version"]}
        with self.assertRaises(PermissionDeniedError):
            self.invoke("run_command", args, approved=True)
        for worktree, level, executable in product((True, False), SandboxLevel, ("python", "git")):
            result = PermissionEngine.evaluate(
                name="run_command", risk=RiskLevel.R4, mode="autonomous", workspace=self.ws,
                argv=(executable, "--version"), policy=PermissionPolicy(autonomous_commands=[["python", "--version"]]),
                isolation=Isolation(worktree, level),
            )
            if not worktree:
                expected = PermissionDecision.DENY
            elif executable == "python" and level != SandboxLevel.UNAVAILABLE:
                expected = PermissionDecision.ALLOW
            else:
                expected = PermissionDecision.DENY if level == SandboxLevel.FULL else PermissionDecision.REQUIRE_APPROVAL
            self.assertEqual(result, expected, (worktree, level, executable))
        self.policy(sandbox=True)
        self.mode("agent")
        with self.assertRaises(PermissionDeniedError):
            self.invoke("read_file", {"filepath": "demo.txt"})

    def test_approval_rechecks_policy(self):
        step = AgentStep(session=self.session)
        AgentOrchestrator(self.session).prepare_tool_step(step, "run_command", {"executable": "git", "args": ["--version"]})
        self.session.save()
        step.save()
        self.assertFalse(step.is_approved)
        self.policy(denied_tools=["run_command"])
        from apps.agents.testing import inline_runner, script
        from apps.inference.contracts import GenerationResult

        with inline_runner(), patch("apps.agents.orchestrator.InferenceGateway") as inference, \
                patch("apps.tools.catalog.execution.run_supervised") as run:
            script(inference, GenerationResult(text="TERMINADO: listo", finish_reason="stop"))
            response = self.client.post(reverse("session_approve", args=[self.session.pk]), {"step_id": step.pk},
                                        HTTP_HOST="localhost", HTTP_ORIGIN="http://localhost")
            self.assertEqual(response.status_code, 302)
            run.assert_not_called()
        events = AuditEvent.objects.filter(action="permission").order_by("pk")
        self.assertEqual([event.description.split()[0] for event in events], ["APPROVAL_REQUESTED", "DENIED"])

    def test_granular_policy_and_audit(self):
        self.policy(require_approval=["read_file"], approved_test_runners=["run_tests"])
        args = {"filepath": "demo.txt"}
        with self.assertRaises(ApprovalRequiredError):
            self.invoke("read_file", args)
        self.assertEqual(self.invoke("read_file", args, approved=True), "original")
        with patch.dict(registry.get_tool("run_tests"), func=Mock(return_value="ok")):
            self.assertEqual(self.invoke("run_tests", {}), "ok")
        events = AuditEvent.objects.filter(action="permission")
        self.assertEqual(events.filter(description__startswith="ALLOWED").count(), 2)
        self.assertFalse(events.filter(description__contains="demo.txt").exists())

    def test_resolved_link_cannot_escape_scope_or_target_git_config(self):
        with TemporaryDirectory() as other:
            for target in (Path(other) / "outside", self.root / ".git" / "config"):
                target.parent.mkdir(exist_ok=True)
                target.write_text("private")
                link = self.root / target.name
                if os.name == "nt":
                    from _winapi import CreateJunction

                    CreateJunction(str(target.parent), str(link))
                else:
                    link.symlink_to(target.parent, target_is_directory=True)
                with self.assertRaises(PermissionDeniedError):
                    self.invoke("read_file", {"filepath": f"{link.name}/{target.name}"}, approved=True)

    def test_session_creation_rejects_unknown_or_unisolated_modes(self):
        for mode in ("invalid", "autonomous"):
            response = self.client.post(reverse("session_create"), {
                "workspace_id": self.ws.pk, "task_description": "demo", "mode": mode,
            }, HTTP_HOST="localhost", HTTP_ORIGIN="http://localhost")
            self.assertEqual(response.status_code, 400)
        self.assertEqual(AgentSession.objects.count(), 1)

    def test_validated_arguments_cannot_change_the_mode(self):
        self.mode("ask")
        with self.assertRaises(ValueError):
            self.invoke("run_tests", {"mode": "agent", "approved": True})
        self.assertTrue(AuditEvent.objects.filter(action="permission", description__startswith="DENIED").exists())

    def test_session_must_match_persisted_workspace(self):
        ws = Workspace.objects.create(user=self.user, root_path=str(self.root), name="other")
        AgentSession.objects.filter(pk=self.session.pk).update(workspace=ws)
        with self.assertRaises(PermissionDeniedError):
            self.invoke("read_file", {"filepath": "demo.txt"})
