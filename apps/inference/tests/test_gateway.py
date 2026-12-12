import json
import socket
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Thread
from unittest.mock import patch

import httpx
from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.test import Client, SimpleTestCase, TestCase, override_settings
from django.urls import reverse

from apps.audit.models import AuditEvent
from apps.inference import gateway as gateway_module
from apps.inference.backends.base import EventBackend, collect
from apps.inference.backends.openai_compatible import OpenAICompatibleAdapter
from apps.inference.cancellation import CancellationToken
from apps.inference.contracts import (
    ContextWindowSpec, EmbeddingRequest, HealthResult, ModelCapabilities, StreamEnd, TextDelta, ToolDefinition,
    UsageMetrics,
)
from apps.inference.exceptions import OutOfMemoryInferenceError, PrivacyPolicyViolationError
from apps.inference.gateway import InferenceGateway, LocalEngine
from apps.inference.tool_adapter import parse_reply, stream_with_tools
from apps.models_registry.models import ModelRoleAssignment, ProviderConfig
from apps.projects.models import Workspace

from .provider_contract import KEY, PNG, TOOL, Server, chat, conversation, sse, text


TOOLS = [
    ToolDefinition(name="read_file", parameters={
        "type": "object", "required": ["path"],
        "properties": {"path": {"type": "string"}, "lines": {"type": "integer"}, "raw": {"type": "boolean"}},
    }),
    ToolDefinition(name="git_status"),
]
READ = ("read_file", {"path": "a.py"})
CALL = '{"name": "read_file", "arguments": {"path": "a.py"}}'

# Salidas imperfectas habituales de modelos locales pequeños y las llamadas que contienen.
CORPUS = [
    (CALL, [READ]),
    (f"<tool_call>{CALL}</tool_call>", [READ]),
    (f"<tool_call>\n{CALL}\n</tool_call>\n", [READ]),
    (f"Voy a leer el archivo.\n<tool_call>{CALL}</tool_call>\nLuego sigo.", [READ]),
    (f"<tool_call>{CALL}", [READ]),
    (f"<tool_call>{CALL}</tool_call>\n<tool_call>{{\"name\": \"git_status\", \"arguments\": {{}}}}</tool_call>",
     [READ, ("git_status", {})]),
    (f"<tool_call>{CALL}\n<tool_call>{{\"name\": \"git_status\"}}", [READ, ("git_status", {})]),
    (f"```json\n{CALL}\n```", [READ]),
    (f"Claro, uso la herramienta:\n```json\n{CALL}\n```\n¿Te parece bien?", [READ]),
    (f"```\n{CALL}\n```", [READ]),
    (f"```tool_call\n{CALL}\n```", [READ]),
    (f"```json\n{CALL}", [READ]),
    (f"<tool_call>\n```json\n{CALL}\n```\n</tool_call>", [READ]),
    ('{"tool_name": "read_file", "tool_args": {"path": "a.py"}}', [READ]),
    ('{"name": "read_file", "parameters": {"path": "a.py"}}', [READ]),
    ('{"tool": "read_file", "args": {"path": "a.py"}}', [READ]),
    ('{"action": "read_file", "action_input": {"path": "a.py"}}', [READ]),
    ('{"name": "read_file", "path": "a.py"}', [READ]),
    ('{"read_file": {"path": "a.py"}}', [READ]),
    ('{"type": "function", "function": {"name": "read_file", "arguments": "{\\"path\\": \\"a.py\\"}"}}', [READ]),
    ('{"tool_calls": [{"function": {"name": "read_file", "arguments": {"path": "a.py"}}}]}', [READ]),
    ('[TOOL_CALLS][{"name": "read_file", "arguments": {"path": "a.py"}}]', [READ]),
    ('<|python_tag|>{"name": "read_file", "parameters": {"path": "a.py"}}', [READ]),
    ('<function=read_file>{"path": "a.py"}</function>', [READ]),
    ("<tool_call>\n<function=read_file>\n<parameter=path>\na.py\n</parameter>\n</function>\n</tool_call>", [READ]),
    ('<tool_call>{"name": "read_file", "arguments": {"path": "a.py",},}</tool_call>', [READ]),
    ("<tool_call>{'name': 'read_file', 'arguments': {'path': 'a.py', 'raw': True}}</tool_call>",
     [("read_file", {"path": "a.py", "raw": True})]),
    ('<tool_call>{name: "read_file", arguments: {path: "a.py", raw: False}}</tool_call>',
     [("read_file", {"path": "a.py", "raw": False})]),
    ('<tool_call>{"name": "read_file", "arguments": {"path": "a.py"}</tool_call>', [READ]),
    ('<tool_call>{"name": "read_file", // leer\n "arguments": {"path": "a.py", "lines": "20", "raw": "true"}}</tool_call>',
     [("read_file", {"path": "a.py", "lines": 20, "raw": True})]),
    ('<tool_call>{"name": "read_file", "arguments": {"path": "dos\nlíneas, true"}}</tool_call>',
     [("read_file", {"path": "dos\nlíneas, true"})]),
    ('La función f(x) {x} usa esto: {"name": "read_file", "arguments": {"path": "a.py"}}', [READ]),
    ('[{"name": "read_file", "arguments": {"path": "a.py"}}, {"name": "git_status", "arguments": null}]',
     [READ, ("git_status", {})]),
]


class ParserTests(SimpleTestCase):
    def test_corpus_of_imperfect_replies(self):
        self.assertGreaterEqual(len(CORPUS), 30)
        for reply, expected in CORPUS:
            with self.subTest(reply=reply):
                parsed = parse_reply(reply, TOOLS)
                self.assertEqual(parsed.error, "")
                self.assertEqual([(call.name, call.arguments) for call in parsed.calls], expected)
                self.assertNotIn("tool_call", parsed.text)

    def test_explanations_are_kept_and_other_json_is_not_a_call(self):
        parsed = parse_reply(f"Antes.\n<tool_call>{CALL}</tool_call>\nDespués.", TOOLS)
        self.assertEqual(parsed.text.split(), ["Antes.", "Después."])
        for reply in (
            "Hola.", "", "Usa {x} e {y}.", '```json\n{"name": "kroncode", "version": "1"}\n```',
            '{"resultado": 3}', '```python\nd = {"name": "otra"}\n```', "x" * (256 * 1024 + 1),
        ):
            with self.subTest(reply=reply[:30]):
                parsed = parse_reply(reply, TOOLS)
                self.assertEqual((parsed.calls, parsed.error, parsed.text), ([], "", reply))

    def test_errors_explain_what_to_correct(self):
        for body, hint in (
            ('{"name": "borrar", "arguments": {}}', "no existe"),
            ('{"name": "read_file", "arguments": {}}', "path"),
            ('{"name": "read_file", "arguments": {"path": "a", "lines": "muchas"}}', "integer"),
            ('{"name": "read_file", "arguments": {"path": "sin cerrar', "JSON"),
            ('{"arguments": {}}', "nombre"),
            ("", "JSON"),
        ):
            with self.subTest(body=body):
                parsed = parse_reply(f"<tool_call>{CALL}</tool_call><tool_call>{body}</tool_call>", TOOLS)
                self.assertEqual(parsed.calls, [])
                self.assertIn(hint, parsed.error)


class Scripted(EventBackend):
    """Modelo que responde en orden con los textos de `replies`."""

    def __init__(self, *replies, **capabilities):
        self.replies, self.requests = list(replies), []
        self._capabilities = ModelCapabilities(**capabilities)

    def capabilities(self):
        return self._capabilities

    def health(self):
        return HealthResult(status="ok")

    def _events(self, request, token):
        self.requests.append(request)
        reply = self.replies.pop(0)
        if isinstance(reply, Exception):
            raise reply
        yield TextDelta(delta=reply)
        yield UsageMetrics(prompt_tokens=10, completion_tokens=2)
        yield StreamEnd(finish_reason="stop")


class ToolStrategyTests(SimpleTestCase):
    def run_tools(self, backend, request):
        return collect(stream_with_tools(backend, request, CancellationToken()))

    def test_text_level_describes_tools_and_rewrites_the_history(self):
        backend = Scripted(f"Leo.\n<tool_call>{CALL}</tool_call>")
        result = self.run_tools(backend, chat(*conversation(images=False), tools=[TOOL]))
        self.assertEqual((result.text, result.finish_reason), ("Leo.", "tool_calls"))
        self.assertEqual(result.tool_calls[0].arguments, {"path": "a.py"})
        sent = backend.requests[0]
        self.assertEqual(sent.tools, [])
        self.assertIn('"read_file"', sent.messages[0].text)
        self.assertEqual([turn.role for turn in sent.messages], ["system", "user", "assistant", "user"])
        self.assertIn("<tool_call>", sent.messages[2].text)
        self.assertIn("<tool_result>", sent.messages[3].text)

    def test_repairs_at_most_twice_and_adds_the_usage(self):
        bad = '<tool_call>{"name": "read_file", "arguments": {"path": 3}}</tool_call>'
        backend = Scripted(bad, f"<tool_call>{CALL}</tool_call>")
        result = self.run_tools(backend, chat(tools=[TOOL]))
        self.assertEqual((result.finish_reason, result.prompt_tokens), ("tool_calls", 20))
        self.assertIn("string", backend.requests[1].messages[-1].text)

        backend = Scripted(bad, bad, bad, bad)
        events = list(stream_with_tools(backend, chat(tools=[TOOL]), CancellationToken()))
        self.assertEqual(len(backend.requests), 3)
        self.assertEqual([event.type for event in events], ["usage", "error", "end"])
        self.assertEqual(events[1].code, "invalid_tool_call")

    def test_forced_tool_is_required_and_failures_are_not_repaired(self):
        backend = Scripted("No quiero.", f"<tool_call>{CALL}</tool_call>")
        result = self.run_tools(backend, chat(tools=[TOOL], tool_choice="required"))
        self.assertEqual((len(backend.requests), result.finish_reason), (2, "tool_calls"))
        backend = Scripted(OutOfMemoryInferenceError())
        self.assertEqual(self.run_tools(backend, chat(tools=[TOOL])).finish_reason, "error")
        self.assertEqual(len(backend.requests), 1)

    def test_grammar_level_accepts_a_call_or_an_answer(self):
        backend = Scripted(CALL, '{"answer": "Listo"}', supports_structured_output=True)
        self.assertEqual(self.run_tools(backend, chat(tools=[TOOL])).tool_calls[0].name, "read_file")
        options = backend.requests[0].response_schema.json_schema["anyOf"]
        self.assertEqual([list(option["properties"]) for option in options], [["name", "arguments"], ["answer"]])
        result = self.run_tools(backend, chat(tools=[TOOL]))
        self.assertEqual((result.text, result.tool_calls, result.finish_reason), ("Listo", [], "stop"))

    def test_native_level_and_plain_chat_are_untouched(self):
        for request in (chat(tools=[TOOL]), chat()):
            backend = Scripted("hola", supports_native_tools=bool(request.tools))
            self.assertEqual(self.run_tools(backend, request).text, "hola")
            self.assertIs(backend.requests[0], request)


class GatewayTests(TestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_user(username="persona")
        self.engine = LocalEngine()
        for target, value in (("engine", self.engine), ("_clients", {})):
            patcher = patch.object(gateway_module, target, value)
            patcher.start()
            self.addCleanup(patcher.stop)
        # Ninguna prueba puede abrir una conexión real.
        patcher = patch.object(socket.socket, "connect", side_effect=AssertionError("conexión no permitida"))
        self.connect = patcher.start()
        self.addCleanup(patcher.stop)

    def provider(self, kind="openai", user=None, **fields):
        return ProviderConfig.objects.create(user=user or self.user, name=fields.pop("name", kind), kind=kind, **fields)

    def assign(self, role, provider, model="modelo", **fields):
        return ModelRoleAssignment.objects.create(
            user=provider.user, role=role, provider=provider, model=model, **fields)

    def workspace(self, **fields):
        temporary = TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        return Workspace.objects.create(
            user=self.user, name="w", root_path=str(Path(temporary.name).resolve()), **fields)

    def serve(self, *responses):
        """Conectar los clientes remotos con respuestas preparadas."""
        server = Server(*responses)
        build = gateway_module.build_client

        def build_with_transport(*arguments):
            client = build(*arguments)
            client.transport, client.credential = server.transport(), lambda: KEY
            return client

        patcher = patch.object(gateway_module, "build_client", side_effect=build_with_transport)
        patcher.start()
        self.addCleanup(patcher.stop)
        return server

    def local(self, backend):
        """Usar `backend` como motor local."""
        patcher = patch.object(gateway_module, "registry")
        registry = patcher.start()
        self.addCleanup(patcher.stop)
        registry.get_backend.return_value = type("Local", (), {"__new__": lambda cls: backend})
        return registry

    def test_routes_each_role_to_its_own_model(self):
        self.assign("chat", self.provider("anthropic"), "claude")
        self.assign("agent", self.provider("ollama"), "qwen")
        self.assign("fast", self.provider("llama_server"), "C:/modelos/mini.gguf")
        other = get_user_model().objects.create_user(username="otra")
        gateway = InferenceGateway(self.user)
        self.assertEqual(
            [(route.kind, route.model_name, route.is_local) for route in map(gateway.route, ("chat", "agent", "fast"))],
            [("anthropic", "claude", False), ("ollama", "qwen", True), ("llama_server", "mini", True)],
        )
        with override_settings(INFERENCE_BACKEND="mock", LLM_MODEL_PATH="/m/base.gguf"):
            # Una tarea sin asignar usa el modelo local, no el de otra tarea ni el de otra persona.
            self.assertEqual(gateway.route("embeddings").kind, "mock")
            self.assertEqual(InferenceGateway(other).route("chat").model_name, "base")
        with self.assertRaises(ValueError):
            gateway.route("inventada")

    def test_remote_call_is_audited_without_content(self):
        self.assign("chat", self.provider(), "gpt", input_price=1, output_price=2)
        server = self.serve(
            sse({"choices": [{"delta": {"content": "hola"}, "finish_reason": "stop"}]},
                {"choices": [], "usage": {"prompt_tokens": 1_000_000, "completion_tokens": 0}}),
            sse({"choices": [{"delta": {"content": "otra"}, "finish_reason": "stop"}]}),
        )
        gateway = InferenceGateway(self.user)
        events = list(gateway.stream_events(chat({"role": "user", "content": "secreto"})))
        self.assertEqual(text(events), "hola")
        self.assertEqual(events[-2].estimated_cost_usd, 1)
        event = AuditEvent.objects.get(action="inference")
        self.assertEqual(event.user, self.user)
        self.assertIn("openai, modelo gpt, tarea chat", event.description)
        self.assertNotIn("secreto", event.description)
        self.assertEqual(gateway.chat(chat()).text, "otra")
        self.assertEqual(len(server.requests), 2)

    def test_local_only_workspace_blocks_remote_models_before_any_connection(self):
        server = self.serve()
        ollama = self.provider("ollama")
        cases = (
            (self.provider(), "gpt"), (self.provider("custom", base_url="http://192.168.1.5:8000/v1"), "lan"),
            (ollama, "gpt-oss:120b-cloud"),
        )
        workspace = self.workspace()
        self.assertTrue(workspace.local_only)
        gateway = InferenceGateway(self.user, workspace)
        for provider, model in cases:
            with self.subTest(model=model):
                ModelRoleAssignment.objects.filter(role="agent").delete()
                self.assign("agent", provider, model)
                result = gateway.chat(chat(), "agent")
                self.assertEqual((result.finish_reason, result.error_message),
                                 ("error", PrivacyPolicyViolationError.default_message))
                self.assertIn("bloqueado", AuditEvent.objects.latest("pk").description)
        self.assign("embeddings", ProviderConfig.objects.get(kind="openai"), "e")
        with self.assertRaises(PrivacyPolicyViolationError):
            gateway.embed(EmbeddingRequest(texts=["a"]))
        self.assertEqual(server.requests, [])
        self.connect.assert_not_called()

    def test_local_failure_never_reaches_a_remote_provider(self):
        server = self.serve()
        for role in ("agent", "fast", "embeddings"):
            self.assign(role, ProviderConfig.objects.first() or self.provider())
        with override_settings(INFERENCE_BACKEND="llama_server", LLM_MODEL_PATH="/no/existe.gguf"):
            self.assertIn("GGUF", InferenceGateway(self.user).chat(chat()).error_message)
        self.local(Scripted(OutOfMemoryInferenceError()))
        result = InferenceGateway(self.user).chat(chat())
        self.assertEqual(result.error_message, OutOfMemoryInferenceError.default_message)
        self.assertEqual(server.requests, [])
        self.connect.assert_not_called()
        self.assertFalse(AuditEvent.objects.filter(action="inference").exists())

    def test_images_are_rejected_by_a_model_without_vision(self):
        backend = Scripted("no")
        self.local(backend)
        image = {"role": "user", "content": [{"type": "image", "media_type": "image/png", "data": PNG}]}
        events = list(InferenceGateway(self.user).stream_events(chat(image, tools=[TOOL])))
        self.assertEqual(events[0].code, "unsupported_capability")
        self.assertEqual(backend.requests, [])

    def test_local_model_is_reused_and_lent_to_one_request_at_a_time(self):
        created = []

        class Engine(Scripted):
            def __init__(self):
                super().__init__("uno", "dos", "tres")
                created.append(self)

        with patch.object(gateway_module, "registry") as registry:
            registry.get_backend.return_value = Engine
            gateway = InferenceGateway(self.user)
            stream = gateway.stream_events(chat())
            self.assertEqual(next(stream).delta, "uno")
            waiting = CancellationToken()
            results = []
            thread = Thread(target=lambda: self._wait(waiting, results))
            thread.start()
            waiting.cancel()
            thread.join(5)
            self.assertEqual(results, ["cancelled"])
            stream.close()
            self.assertEqual(gateway.chat(chat()).text, "dos")
        self.assertEqual(len(created), 1)

    def _wait(self, token, results):
        from apps.inference.exceptions import InferenceCancelledError

        try:
            with self.engine.lease("mock", "", token):
                results.append("prestado")
        except InferenceCancelledError:
            results.append("cancelled")

    def test_prepare_receives_the_loaded_model(self):
        backend = Scripted("ok", context_window=ContextWindowSpec(trained=100))
        self.local(backend)
        seen = []

        def prepare(model, request):
            seen.append(model.capabilities().context_window.effective)
            return request.model_copy(update={"max_tokens": 5})

        list(InferenceGateway(self.user).stream_events(chat(), prepare=prepare))
        self.assertEqual((seen, backend.requests[0].max_tokens), ([100], 5))

    def test_health_and_disabled_providers(self):
        gateway = InferenceGateway(self.user)
        self.assertEqual(gateway.health().error_message, "Ningún modelo cargado")
        provider = self.provider("gemini")
        self.assign("chat", provider, "gemini-x")
        self.assertEqual(gateway.health().model_name, "gemini-x")
        self.connect.assert_not_called()
        ProviderConfig.objects.update(is_enabled=False)
        self.assertEqual(gateway.health().status, "error")
        self.assertIn("desactivado", gateway.chat(chat()).error_message)

    def test_credential_is_read_from_the_keyring_on_each_request(self):
        provider = self.provider(keyring_ref="ref")
        client = gateway_module.build_client(provider, "gpt")
        self.assertIsInstance(client, OpenAICompatibleAdapter)
        with patch.object(gateway_module.vault, "get", side_effect=["una", gateway_module.VaultError("Sin llavero.")]) as get:
            self.assertEqual(client.credential(), "una")
            events = list(client.stream_events(chat()))
        get.assert_called_with("ref")
        self.assertEqual((events[0].code, events[0].message), ("authentication", "Sin llavero."))

    def test_model_validation(self):
        with self.assertRaises(ValidationError):
            ProviderConfig(user=self.user, name="x", kind="custom").full_clean()
        with self.assertRaises(ValidationError):
            ProviderConfig(user=self.user, name="x", kind="openai", base_url="http://169.254.169.254").full_clean()
        other = get_user_model().objects.create_user(username="otra")
        with self.assertRaises(ValidationError):
            ModelRoleAssignment(user=self.user, role="chat", provider=self.provider(user=other), model="m").full_clean()

    def test_only_the_owner_changes_the_privacy_of_a_workspace(self):
        workspace = self.workspace()
        client = Client(headers={"host": "localhost", "origin": "http://localhost"})
        url = reverse("project_privacy", args=[workspace.pk])
        client.force_login(get_user_model().objects.create_user(username="otra"))
        self.assertEqual(client.post(url, {"local_only": "false"}).status_code, 404)
        client.force_login(self.user)
        self.assertEqual(client.get(url).status_code, 405)
        client.post(url, {"local_only": "false"})
        workspace.refresh_from_db()
        self.assertFalse(workspace.local_only)
        self.assertContains(client.get(reverse("project_list")), "Admite modelos remotos")
        client.post(url)
        workspace.refresh_from_db()
        self.assertTrue(workspace.local_only)
