import json
import os
from unittest.mock import patch
from pathlib import Path
from tempfile import TemporaryDirectory

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse

from apps.chat.models import ChatThread

from apps.projects.context_engine import assemble_context, remove_workspace_index, suggest_mentions
from apps.projects.models import Workspace


class ContextAssemblerTests(TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.enterContext(patch.dict(os.environ, {"KRONCODE_DATA_DIR": tmp.name}))
        self.root = Path(tmp.name) / "repo"
        self.root.mkdir()
        self.user = get_user_model().objects.create_user(username="reader")
        self.ws = Workspace.objects.create(user=self.user, root_path=str(self.root), name="Demo")
        self.addCleanup(remove_workspace_index, self.ws)
        (self.root / "demo.py").write_text("def greet():\n    return 123\n")
        (self.root / ".env").write_text("TOKEN=private_fixture")
        (self.root / "big.txt").write_text("start\n" + "abcdefghij\n" * 15000 + "finish")

    def test_oversized_query_is_rejected_before_retrieval(self):
        from apps.inference.exceptions import ContextOverflowError

        with self.assertRaises(ContextOverflowError):
            assemble_context(self.ws, "x" * 12000, effective_n_ctx=2048)

    def test_windows(self):
        for window in (2048, 4096, 32768):
            with self.subTest(window=window):
                result = assemble_context(self.ws, "@big.txt", effective_n_ctx=window)
                self.assertLessEqual(result.total_prompt_tokens + result.reserved_output_tokens, window)
                self.assertIn("start", result.context_text)
                self.assertIn("finish", result.context_text)
                self.assertTrue(result.included_items[0].truncated)

    def test_remote(self):
        result = assemble_context(self.ws, "@.env", destination_is_local=False,
                                  approved_sensitive_paths=[".env"])
        self.assertNotIn("private_fixture", result.context_text)
        self.assertTrue(result.excluded_items or result.pending_sensitive_confirmations)

    def test_symbol(self):
        result = assemble_context(self.ws, "@greet")
        self.assertIn("def greet", result.context_text)
        self.assertTrue(suggest_mentions(self.ws, "greet"))

    def test_explicit_unlock_is_per_request(self):
        pending = assemble_context(self.ws, "@.env", destination_is_local=True)
        self.assertTrue(pending.pending_sensitive_confirmations)
        approved = assemble_context(self.ws, "@.env", destination_is_local=True,
                                    approved_sensitive_paths=[".env"])
        self.assertIn("private_fixture", approved.context_text)
        self.assertNotIn("private_fixture", json.dumps(approved.to_inspector_dict()))
        blocked = assemble_context(self.ws, "@.env", destination_is_local=True)
        self.assertNotIn("private_fixture", blocked.context_text)

    def test_preview_and_chat_room(self):
        thread = ChatThread.objects.create(user=self.user, workspace=self.ws)
        self.client.force_login(self.user)
        headers = {"HTTP_HOST": "localhost", "HTTP_ORIGIN": "http://localhost"}
        room = self.client.get(reverse("chat_room", args=[thread.pk]), **headers)
        self.assertContains(room, 'id="chat-context"')
        url = reverse("chat_context_preview", args=[thread.pk])
        response = self.client.post(url, {"query": "@demo.py @.env"}, content_type="application/json", **headers)
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.json()["pending_sensitive_confirmations"])
        self.assertNotContains(response, "private_fixture")
        self.client.force_login(get_user_model().objects.create_user(username="other"))
        self.assertEqual(self.client.post(url, {}, content_type="application/json", **headers).status_code, 404)

    def test_stream_uses_workspace_and_excludes_unapproved_secrets(self):
        from uuid import uuid4
        from apps.chat.services import stream_reply
        from apps.inference.backends.mock import MockBackend
        from apps.inference.gateway import Route

        thread = ChatThread.objects.create(user=self.user, workspace=self.ws)
        thread.messages.create(role="user", content="Revisa @demo.py y @.env")
        backend = MockBackend()
        requests = []

        def capture(request, role, token, *, prepare):
            requests.append(prepare(backend, request))
            yield from ()

        with patch("apps.chat.services.InferenceGateway") as gateway:
            gateway.return_value.user = self.user
            gateway.return_value.workspace = self.ws
            gateway.return_value.route.return_value = Route("chat", "mock", "mock", "Local", True)
            gateway.return_value.stream_events.side_effect = capture
            frames = list(stream_reply(thread, uuid4(), {}))
            gateway.assert_called_once_with(self.user, self.ws)
        self.assertIn("def greet", requests[0].messages[0].text)
        self.assertNotIn("private_fixture", requests[0].messages[0].text)
        self.assertTrue(any(frame.get("context", {}).get("pending_sensitive_confirmations") for frame in frames))

    def test_agent_preview_matches_first_step_selection(self):
        from apps.inference.contracts import GenerationResult

        self.client.force_login(self.user)
        headers = {"HTTP_HOST": "localhost", "HTTP_ORIGIN": "http://localhost"}
        data = {"role": "agent", "query": "Revisa @selección",
                "selection": {"path": "demo.py", "text": "print(765)", "start_line": 3, "end_line": 3}}
        preview = self.client.post(reverse("fs_context_preview", args=[self.ws.pk]),
                                   data, content_type="application/json", **headers)
        self.assertEqual(preview.status_code, 200)
        self.assertEqual(preview.json()["included_items"][0]["kind"], "selection")
        from apps.agents.testing import events_for, inline_runner

        with inline_runner(), patch("apps.inference.gateway.InferenceGateway.stream_events") as chat:
            chat.side_effect = lambda *a, **k: iter(events_for(
                GenerationResult(text="TERMINADO: Revisado", finish_reason="stop")))
            response = self.client.post(reverse("session_create"), {
                "workspace_id": self.ws.pk, "task_description": data["query"], "context": json.dumps(data)
            }, **headers)
            self.assertEqual(response.status_code, 302)
            self.assertIn("print(765)", chat.call_args.args[0].messages[0].text)

    def test_string_is_not_remote_consent(self):
        self.client.force_login(self.user)
        thread = ChatThread.objects.create(user=self.user, workspace=self.ws)
        response = self.client.post(reverse("chat_stream", args=[thread.pk]), {
            "message": "@.env", "approved_sensitive_paths": [".env"], "allow_remote_sensitive_override": "false"
        }, content_type="application/json", HTTP_HOST="localhost", HTTP_ORIGIN="http://localhost")
        self.assertEqual(response.status_code, 400)
        self.assertFalse(thread.messages.exists())
