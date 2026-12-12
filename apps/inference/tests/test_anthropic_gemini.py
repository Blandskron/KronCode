from unittest.mock import patch

import httpx
from django.test import SimpleTestCase

from apps.accounts import vault as vault_module
from apps.accounts.vault import KeyringVaultService, VaultError, mask
from apps.inference.backends.anthropic import AnthropicMessagesAdapter
from apps.inference.backends.gemini import GeminiAdapter
from apps.inference.cancellation import CancellationToken
from apps.inference.contracts import EmbeddingRequest, ModelCapabilities, ModelPricing, StreamEnd

from .provider_contract import KEY, TOOL, Server, chat, conversation, sse, text


CAPABILITIES = ModelCapabilities(
    supports_native_tools=True, supports_structured_output=True, supports_vision=True, supports_reasoning=True)


def anthropic(*events, reason="end_turn", finished=True):
    tail = [{"type": "message_delta", "delta": {"stop_reason": reason}, "usage": {"output_tokens": 7}}]
    return sse(
        {"type": "message_start", "message": {"usage": {
            "input_tokens": 10, "cache_creation_input_tokens": 100, "cache_read_input_tokens": 1000, "output_tokens": 1}}},
        *events, *tail, *([{"type": "message_stop"}] if finished else []), done=False,
    )


def block(index, **delta):
    return {"type": "content_block_delta", "index": index, "delta": delta}


def tool_start(index, call_id):
    return {"type": "content_block_start", "index": index, "content_block": {
        "type": "tool_use", "id": call_id, "name": "read_file", "input": {}}}


def gemini(*parts, reason="STOP"):
    chunks = [{"candidates": [{"content": {"role": "model", "parts": [part]}}]} for part in parts]
    chunks.append({"candidates": [{"finishReason": reason}] if reason else [],
                   "usageMetadata": {"promptTokenCount": 20, "candidatesTokenCount": 5, "thoughtsTokenCount": 2}})
    return sse(*chunks, done=False)


def make(kind, server, **options):
    adapter = AnthropicMessagesAdapter if kind == "anthropic" else GeminiAdapter
    options.setdefault("capabilities", CAPABILITIES)
    return adapter("modelo", credential=lambda: KEY, transport=server.transport(), **options)


# Los mismos casos para ambos proveedores: respuesta, eventos esperados.
STREAMS = {
    "anthropic": {
        "text": anthropic(
            block(0, type="thinking_delta", thinking="pienso"), block(0, type="signature_delta", signature="x"),
            block(1, type="text_delta", text="Señal "), {"type": "ping"}, block(1, type="text_delta", text="ok")),
        "tools": anthropic(
            tool_start(0, "a"), block(0, type="input_json_delta", partial_json='{"path": '),
            block(0, type="input_json_delta", partial_json='"x"}'), tool_start(1, "b"), reason="tool_use"),
        "length": anthropic(tool_start(0, "a"), block(0, type="input_json_delta", partial_json='{"pa'), reason="max_tokens"),
        "refused": anthropic(reason="refusal"),
        "cut": anthropic(block(0, type="text_delta", text="a"), finished=False),
        "prompt_tokens": 1110, "completion_tokens": 7,
    },
    "gemini": {
        "text": gemini({"text": "pienso", "thought": True}, {"text": "Señal "}, {"text": "ok"}),
        "tools": gemini(
            {"functionCall": {"id": "a", "name": "read_file", "args": {"path": "x"}}, "thoughtSignature": "firma"},
            {"functionCall": {"id": "b", "name": "read_file"}}),
        "length": gemini(reason="MAX_TOKENS"),
        "refused": gemini(reason="SAFETY"),
        "cut": gemini({"text": "a"}, reason=None),
        "prompt_tokens": 20, "completion_tokens": 7,
    },
}


class SharedContractTests(SimpleTestCase):
    def setUp(self):
        patcher = patch.object(CancellationToken, "wait", return_value=False)
        self.wait = patcher.start()
        self.addCleanup(patcher.stop)

    def both(self):
        for kind, streams in STREAMS.items():
            with self.subTest(kind):
                yield kind, streams

    def test_text_reasoning_and_usage(self):
        for kind, streams in self.both():
            server = Server(streams["text"])
            pricing = ModelPricing(input_per_million=1, output_per_million=1)
            events = list(make(kind, server, pricing=pricing).stream_events(chat()))
            self.assertEqual(text(events), "Señal ok")
            self.assertEqual([event.delta for event in events if event.type == "reasoning_delta"], ["pienso"])
            usage = events[-2]
            self.assertEqual(
                (usage.prompt_tokens, usage.completion_tokens), (streams["prompt_tokens"], streams["completion_tokens"]))
            self.assertGreater(usage.estimated_cost_usd, 0)
            self.assertEqual(events[-1], StreamEnd(finish_reason="stop"))
            self.assertNotIn(KEY, str(server.requests[0].url))
            self.assertEqual(server.requests[0].headers["x-api-key" if kind == "anthropic" else "x-goog-api-key"], KEY)

    def test_parallel_tool_calls(self):
        for kind, streams in self.both():
            events = list(make(kind, Server(streams["tools"])).stream_events(chat(tools=[TOOL])))
            calls = [event.call for event in events if event.type == "tool_call"]
            self.assertEqual([(call.id, call.arguments) for call in calls], [("a", {"path": "x"}), ("b", {})])
            self.assertEqual(events[-1], StreamEnd(finish_reason="tool_calls"))
        self.assertEqual(calls[0].signature, "firma")

    def test_truncated_refused_and_interrupted_responses(self):
        for kind, streams in self.both():
            events = list(make(kind, Server(streams["length"])).stream_events(chat(tools=[TOOL])))
            self.assertEqual(([e.type for e in events], events[-1].finish_reason), (["usage", "end"], "length"))
            self.assertEqual(list(make(kind, Server(streams["refused"])).stream_events(chat()))[-2].code, "content_filtered")
            events = list(make(kind, Server(streams["cut"])).stream_events(chat()))
            self.assertEqual((text(events), events[-2].code), ("a", "provider_unreachable"))

    def test_http_errors_retries_and_missing_key(self):
        for kind, streams in self.both():
            for status, code in ((401, "authentication"), (404, "model_not_found"), (413, "inference_error")):
                server = Server(httpx.Response(status, json={"error": {"message": "fallo " + KEY}}))
                events = list(make(kind, server).stream_events(chat()))
                self.assertEqual(events[0].code, code)
                self.assertNotIn(KEY, str(events))
            limited = httpx.Response(429, headers={"retry-after": "3"}, json={"error": {"message": "lento"}})
            self.assertEqual(text(make(kind, Server(limited, streams["text"])).stream_events(chat())), "Señal ok")
            self.assertEqual(self.wait.call_args.args, (3.0,))
            server = Server()
            backend = type(make(kind, server))("m", capabilities=CAPABILITIES, transport=server.transport())
            self.assertEqual(list(backend.stream_events(chat()))[0].code, "authentication")
            self.assertEqual(server.requests, [])

    def test_cancellation(self):
        for kind, streams in self.both():
            token = CancellationToken()
            stream = make(kind, Server(streams["text"])).stream_events(chat(), token)
            next(stream)
            token.cancel()
            self.assertEqual(list(stream), [StreamEnd(finish_reason="cancelled")])


class AnthropicTests(SimpleTestCase):
    def test_request_translation(self):
        server = Server(STREAMS["anthropic"]["text"])
        messages = conversation() + [{"role": "user", "content": "sigue"}]
        list(make("anthropic", server).stream_events(chat(
            *messages, tools=[TOOL], response_schema={"name": "P", "json_schema": {"type": "object"}})))
        body = server.body()
        self.assertEqual(body["system"], "Sé breve")
        self.assertEqual([message["role"] for message in body["messages"]], ["user", "assistant", "user"])
        self.assertEqual(body["messages"][0]["content"][1]["source"]["media_type"], "image/png")
        self.assertEqual(body["messages"][1]["content"], [
            {"type": "tool_use", "id": "c1", "name": "read_file", "input": {"path": "a"}}])
        self.assertEqual([part["type"] for part in body["messages"][2]["content"]], ["tool_result", "text"])
        self.assertEqual(body["thinking"], {"type": "adaptive", "display": "summarized"})
        self.assertEqual(body["output_config"]["format"]["schema"], {"type": "object"})
        self.assertNotIn("temperature", body)
        self.assertEqual(server.requests[0].headers["anthropic-version"], "2026-10-21")

    def test_forced_tool_becomes_an_instruction_if_the_model_rejects_it(self):
        rejected = httpx.Response(400, json={"error": {"type": "invalid_request_error", "message": "no"}})
        server = Server(rejected, STREAMS["anthropic"]["tools"])
        events = list(make("anthropic", server).stream_events(chat(tools=[TOOL], tool_choice="required")))
        self.assertEqual(events[-1].finish_reason, "tool_calls")
        self.assertEqual(server.body(0)["tool_choice"], {"type": "any"})
        self.assertEqual(server.body()["tool_choice"], {"type": "auto"})
        self.assertIn("llamando a", server.body()["system"])
        self.assertEqual(len(list(make("anthropic", Server(rejected)).stream_events(chat()))), 2)

    def test_stream_errors_and_capabilities(self):
        overloaded = sse({"type": "error", "error": {"type": "overloaded_error", "message": "x"}}, done=False)
        with patch.object(CancellationToken, "wait"):
            server = Server(overloaded, overloaded, overloaded)
            self.assertEqual(list(make("anthropic", server).stream_events(chat()))[0].code, "provider_unreachable")
        self.assertEqual(len(server.requests), 3)
        backend = make("anthropic", Server({"max_input_tokens": 1000, "capabilities": {
            "image_input": {"supported": True}, "thinking": {"types": {"adaptive": {"supported": False}}}}}), capabilities=None)
        capabilities = backend.capabilities()
        self.assertTrue(capabilities.supports_vision)
        self.assertFalse(capabilities.supports_reasoning or capabilities.supports_structured_output)
        self.assertEqual(capabilities.context_window.effective, 1000)

    def test_token_count(self):
        server = Server({"input_tokens": 42})
        self.assertEqual(make("anthropic", server).count_request_tokens(chat()), 42)
        self.assertFalse({"stream", "max_tokens"} & server.body().keys())


class GeminiTests(SimpleTestCase):
    def test_request_translation(self):
        server = Server(STREAMS["gemini"]["text"])
        messages = conversation()
        messages[2]["tool_calls"][0]["signature"] = "firma"
        list(make("gemini", server).stream_events(chat(*messages, tools=[TOOL], tool_choice={"name": "read_file"})))
        body = server.body()
        self.assertEqual(body["systemInstruction"]["parts"], [{"text": "Sé breve"}])
        self.assertEqual([content["role"] for content in body["contents"]], ["user", "model", "user"])
        self.assertEqual(body["contents"][1]["parts"][0]["thoughtSignature"], "firma")
        self.assertEqual(body["contents"][2]["parts"][0]["functionResponse"]["name"], "read_file")
        self.assertEqual(body["toolConfig"]["functionCallingConfig"], {"mode": "ANY", "allowedFunctionNames": ["read_file"]})
        self.assertEqual(str(server.requests[0].url).split("/models/")[1], "modelo:streamGenerateContent?alt=sse")

    def test_blocked_prompt_embeddings_capabilities_and_count(self):
        server = Server(sse({"promptFeedback": {"blockReason": "SAFETY"}}, done=False))
        self.assertEqual(list(make("gemini", server).stream_events(chat()))[0].code, "content_filtered")
        invalid = httpx.Response(400, json={"error": {"message": "API key not valid. Please pass a valid API key."}})
        self.assertEqual(list(make("gemini", Server(invalid)).stream_events(chat()))[0].code, "authentication")
        server = Server({"embeddings": [{"values": [3, 4]}]})
        self.assertEqual(make("gemini", server).embed(EmbeddingRequest(texts=["a"])).vectors, [[0.6, 0.8]])
        capabilities = make("gemini", Server({
            "inputTokenLimit": 99, "supportedGenerationMethods": ["generateContent"], "thinking": True}), capabilities=None).capabilities()
        self.assertTrue(capabilities.supports_native_tools and capabilities.supports_reasoning)
        self.assertEqual(capabilities.context_window.effective, 99)
        self.assertEqual(make("gemini", Server({"totalTokens": 8})).count_request_tokens(chat()), 8)


class MemoryKeyring:
    def __init__(self):
        self.items = {}

    def set_password(self, service, account, value):
        self.items[service, account] = value

    def get_password(self, service, account):
        return self.items.get((service, account))

    def delete_password(self, service, account):
        del self.items[service, account]


class VaultTests(SimpleTestCase):
    def test_store_rotate_read_and_delete(self):
        backend = MemoryKeyring()
        vault = KeyringVaultService(backend)
        ref = vault.store(f"  {KEY}\n")
        self.assertEqual(vault.get(ref), KEY)
        self.assertNotIn(KEY, ref + mask(KEY))
        self.assertEqual(vault.store("otra-clave-larga", ref), ref)
        self.assertEqual((vault.get(ref), len(backend.items)), ("otra-clave-larga", 1))
        vault.delete(ref)
        vault.delete(ref)
        self.assertIsNone(vault.get(ref))
        self.assertIsNone(vault.get(""))
        self.assertTrue(all(service == vault_module.SERVICE for service, _ in backend.items))

    def test_invalid_keys_and_unavailable_keyring_never_fall_back_to_plain_text(self):
        for value in ("corta", "con espacio dentro", "salto\r\nX-Cabecera: 1", "ñandú-ñandú", "x" * 2000):
            with self.subTest(value=value[:12]), self.assertRaises(ValueError):
                KeyringVaultService(MemoryKeyring()).store(value)
        broken = MemoryKeyring()
        broken.set_password = lambda *arguments: (_ for _ in ()).throw(RuntimeError(KEY))
        with self.assertRaises(VaultError) as caught:
            KeyringVaultService(broken).store(KEY)
        self.assertNotIn(KEY, str(caught.exception))
        self.assertTrue(caught.exception.__suppress_context__)
