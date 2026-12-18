import json
from datetime import timedelta
from pathlib import Path
from subprocess import CompletedProcess
from tempfile import TemporaryDirectory
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.test import Client, TestCase
from django.urls import reverse

from apps.inference.contracts import GenerationResult, ToolCall

DONE = GenerationResult(text="TERMINADO: listo", finish_reason="stop")
from apps.projects.models import Workspace
from apps.audit.models import AuditEvent
from apps.agents.models import AgentSession, AgentStep
from apps.agents.orchestrator import AgentOrchestrator
from apps.agents.testing import inline_runner, script


def reply(call):
    data = json.loads(call)
    return GenerationResult(text="", finish_reason="tool_calls", tool_calls=[
        ToolCall(id="c1", name=data["tool_name"], arguments=data["tool_args"])])


class ToolApprovalTests(TestCase):
    def setUp(self):
        self.client = Client(headers={"host": "localhost", "origin": "http://localhost"})
        temporary = TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name).resolve()
        self.user = get_user_model().objects.create_user(username="owner")
        self.workspace = Workspace.objects.create(user=self.user, name="Workspace", root_path=str(self.root))
        self.session = AgentSession.objects.create(
            user=self.user, workspace=self.workspace, task_description="Revisa el proyecto",
        )
        self.client.force_login(self.user)

    def test_sessions_use_recent_first_order_and_model_labels(self):
        recent = AgentSession.objects.create(
            user=self.user, workspace=self.workspace, task_description="Tarea reciente", status="completed",
        )
        # El reloj de Windows avanza a saltos: dos altas seguidas pueden compartir marca de tiempo.
        AgentSession.objects.filter(pk=self.session.pk).update(
            created_at=recent.created_at - timedelta(minutes=1)
        )
        self.assertEqual(list(AgentSession.objects.all()), [recent, self.session])
        self.assertEqual(recent.get_status_display(), "Completada")

    @patch("apps.agents.orchestrator.InferenceGateway")
    @patch("apps.tools.catalog.execution.run_supervised")
    def test_orchestrator_queues_subprocess_and_discards_workspace_id(self, run, inference):
        script(inference, reply(
            '{"tool_name":"run_command","tool_args":{"workspace_id":999,"executable":"python","args":["--version"]}}'
        ))
        AgentOrchestrator(self.session).run_step()
        self.session.refresh_from_db()
        step = self.session.steps.get()
        self.assertEqual(self.session.status, "waiting_approval")
        self.assertFalse(step.is_approved)
        self.assertNotIn("workspace_id", step.tool_args)
        run.assert_not_called()
        self.assertFalse(AuditEvent.objects.filter(user=self.user, action="agent_action").exists())

    @patch("apps.agents.orchestrator.InferenceGateway")
    @patch("apps.tools.catalog.execution.run_supervised")
    def test_only_the_selected_pending_step_is_approved_once(self, run, inference):
        script(inference, DONE)
        self.enterContext(inline_runner())
        run.return_value = CompletedProcess([], 0, "Python", "")
        self.session.status = "waiting_approval"
        self.session.save(update_fields=["status"])
        step = AgentStep.objects.create(
            session=self.session, tool_name="run_command", status=AgentStep.Status.PROPOSED,
            tool_args={"executable": "python", "args": ["--version"]}, is_approved=False,
        )
        url = reverse("session_approve", args=[self.session.pk])
        self.client.post(url, {"action": "advance"})
        run.assert_not_called()
        self.client.post(url, {"step_id": step.pk})
        self.session.refresh_from_db()
        self.assertEqual(self.session.status, "completed")
        step.refresh_from_db()
        self.assertTrue(step.is_approved)
        self.assertIn("Python", step.tool_result)
        self.assertEqual(run.call_args.kwargs["cwd"], self.root)
        event = AuditEvent.objects.get(user=self.user, action="agent_action")
        self.assertIn("run_command", event.description)

        second = AgentStep.objects.create(
            session=self.session, tool_name="git_status", tool_args={}, is_approved=False,
            status=AgentStep.Status.PROPOSED,
        )
        self.session.status = "waiting_approval"
        self.session.save(update_fields=["status"])
        self.client.post(url, {"step_id": step.pk})
        second.refresh_from_db()
        self.assertFalse(second.is_approved)
        run.assert_called_once()

    @patch("apps.tools.registry.ToolRegistry.execute_tool")
    def test_approval_denies_workspace_owned_by_another_user(self, execute_tool):
        other = get_user_model().objects.create_user(username="other")
        Workspace.objects.filter(pk=self.workspace.pk).update(user=other)
        response = self.client.post(reverse("session_approve", args=[self.session.pk]), {"step_id": 1})
        self.assertEqual(response.status_code, 404)
        execute_tool.assert_not_called()

    @patch("apps.agents.orchestrator.InferenceGateway")
    def test_edit_approval_applies_preview_through_the_normal_flow(self, inference):
        self.enterContext(inline_runner())
        path = self.root / "source.txt"
        path.write_text("original", encoding="utf-8")
        script(inference, reply(
            '{"tool_name":"replace_file_content","tool_args":{"filepath":"source.txt",'
            '"target_content":"original","replacement_content":"changed","dry_run":false}}'
        ), DONE)
        AgentOrchestrator(self.session).run_step()
        step = self.session.steps.get()
        self.assertIn("+changed", step.tool_result)
        self.assertEqual(path.read_text(encoding="utf-8"), "original")
        response = self.client.post(reverse("session_approve", args=[self.session.pk]), {"step_id": step.pk})
        self.assertEqual(response.status_code, 302)
        self.assertEqual(path.read_text(encoding="utf-8"), "changed")
        events = AuditEvent.objects.filter(user=self.user, action="agent_action").order_by("pk")
        self.assertEqual([event.description for event in events], [
            "Vista previa finalizada: replace_file_content",
            "Ejecución finalizada: replace_file_content",
        ])

    @patch("apps.agents.orchestrator.InferenceGateway")
    def test_read_result_is_redacted_in_sqlite_and_audited(self, inference):
        token = "hf_" + ("Z" * 32)
        path = self.root / "source.txt"
        path.write_text(token, encoding="utf-8")
        script(inference, reply('{"tool_name":"read_file","tool_args":{"filepath":"source.txt"}}'))
        AgentOrchestrator(self.session).run_step()
        step = self.session.steps.get()
        self.assertEqual(step.tool_result, "[REDACTED_HF_TOKEN]")
        event = AuditEvent.objects.get(user=self.user, action="agent_action")
        self.assertIn("read_file", event.description)
        self.assertNotIn(token, event.description)
        self.assertNotIn("source.txt", event.description)

    @patch("apps.agents.orchestrator.InferenceGateway")
    def test_pending_edit_never_stores_detected_secrets_in_arguments_or_thought(self, inference):
        token = "sk-proj-" + ("Q" * 32)
        script(inference, reply(json.dumps({
            "tool_name": "replace_file_content",
            "tool_args": {"filepath": "source.txt", "target_content": "original", "replacement_content": token},
        })))
        AgentOrchestrator(self.session).run_step()
        step = self.session.steps.get()
        self.assertIn("información sensible", step.tool_result)
        self.assertIsNone(step.thought)
        self.assertIsNone(step.tool_args)
        self.assertTrue(step.is_approved)
        self.assertFalse(AuditEvent.objects.filter(user=self.user, action="agent_action").exists())

    @patch("apps.agents.orchestrator.InferenceGateway")
    def test_tool_failure_leaves_an_audit_event(self, inference):
        script(inference, reply('{"tool_name":"read_file","tool_args":{"filepath":"missing.txt"}}'))
        AgentOrchestrator(self.session).run_step()
        step = self.session.steps.get()
        self.assertIn("Error", step.tool_result)
        self.assertEqual(
            AuditEvent.objects.get(user=self.user, action="agent_action").description,
            "Ejecución interrumpida: read_file",
        )
