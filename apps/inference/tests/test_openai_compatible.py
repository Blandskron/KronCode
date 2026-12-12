import socket
import threading
import time
from unittest.mock import patch

import httpx
from django.test import SimpleTestCase

from apps.inference import exceptions as e
from apps.inference import http
from apps.inference.backends.openai_compatible import PROFILES, OpenAICompatibleAdapter
from apps.inference.cancellation import CancellationToken
from apps.inference.contracts import EmbeddingRequest, ModelCapabilities, ModelPricing, StreamEnd

from .provider_contract import KEY, TOOL, Server, chat, conversation, sse, text


ALL = ModelCapabilities(supports_native_tools=True, supports_structured_output=True, supports_vision=True)


def piece(finish=None, **delta):
    return {"choices": [{"index": 0, "delta": delta, "finish_reason": finish}]}


USAGE = {"choices": [], "usage": {"prompt_tokens": 1000, "completion_tokens": 500}}


def adapter(server, profile="openai", **options):
    if profile in {"azure", "custom"}:
        options.setdefault("base_url", "https://ejemplo.test")
    return OpenAICompatibleAdapter(
        profile, "modelo", credential=lambda: KEY, capabilities=options.pop("capabilities", ALL),
        transport=server.transport(), **options,
    )


class ProviderTests(SimpleTestCase):
    def setUp(self):
        patcher = patch.object(CancellationToken, "wait", return_value=False)
        self.wait = patcher.start()
        self.addCleanup(patcher.stop)

    def test_every_profile_streams_text_and_authenticates(self):
        for profile in PROFILES:
            with self.subTest(profile):
                server = Server(sse(piece(role="assistant", content=""), piece(content="Señal \u2028"), piece(content="ok"), piece("stop"), USAGE))
                events = list(adapter(server, profile).stream_events(chat()))
                self.assertEqual(text(events), "Señal \u2028ok")
                self.assertEqual([event.type for event in events[-2:]], ["usage", "end"])
                request = server.requests[0]
                self.assertTrue(request.url.path.endswith("/chat/completions"))
                header = "api-key" if profile == "azure" else "authorization"
                self.assertIn(KEY, request.headers[header])
                self.assertNotIn(KEY, str(request.url))
        self.assertEqual(request.headers["user-agent"], "KronCode")

    def test_azure_uses_the_deployment_route(self):
        server = Server(sse(piece("stop", content="a")))
        list(adapter(server, "azure", api_version="2025-01-01").stream_events(chat()))
        self.assertEqual(
            str(server.requests[0].url),
            "https://ejemplo.test/openai/deployments/modelo/chat/completions?api-version=2025-01-01",
        )

    def test_conversation_is_translated(self):
        server = Server(sse(piece("stop", content="a")))
        schema = {"name": "Plan", "json_schema": {"type": "object"}}
        list(adapter(server).stream_events(chat(
            *conversation(), tools=[TOOL], tool_choice={"name": "read_file"}, response_schema=schema, stop_sequences=["fin"],
        )))
        body = server.body()
        self.assertEqual(body["messages"][1]["content"][1]["image_url"]["url"], "data:image/png;base64,iVBORw0KGgo=")
        self.assertEqual(body["messages"][2]["tool_calls"][0]["function"], {"name": "read_file", "arguments": '{"path": "a"}'})
        self.assertEqual(body["messages"][3], {"role": "tool", "content": "contenido", "tool_call_id": "c1"})
        self.assertEqual(body["tool_choice"]["function"]["name"], "read_file")
        self.assertEqual(body["response_format"]["json_schema"]["schema"], {"type": "object"})
        self.assertEqual((body["stop"], body["max_completion_tokens"]), (["fin"], 1024))

    def test_reasoning_from_fields_and_think_tags(self):
        cases = (
            ("deepseek", [piece(reasoning_content="pien"), piece(reasoning_content="so"), piece(content="Hola")]),
            ("openrouter", [piece(reasoning="pienso"), piece(content="Hola")]),
            ("lmstudio", [piece(content="<th"), piece(content="ink>pien"), piece(content="so</thi"), piece(content="nk>\n\nHola")]),
        )
        for profile, pieces in cases:
            with self.subTest(profile):
                events = list(adapter(Server(sse(*pieces, piece("stop"))), profile).stream_events(chat()))
                thought = "".join(event.delta for event in events if event.type == "reasoning_delta")
                self.assertEqual((thought, text(events)), ("pienso", "Hola"))

    def test_fragmented_parallel_tool_calls(self):
        def call(index, **fields):
            return piece(tool_calls=[{"index": index, **fields}])

        server = Server(sse(
            call(0, id="a", function={"name": "read_file", "arguments": ""}), call(0, function={"arguments": '{"path": '}),
            call(1, id="b", function={"name": "read_file", "arguments": '{"path": "y"}'}), call(0, function={"arguments": '"x"}'}),
            piece("tool_calls"),
        ))
        events = list(adapter(server).stream_events(chat(tools=[TOOL])))
        self.assertEqual(
            [(event.call.id, event.call.arguments) for event in events[:-1]], [("a", {"path": "x"}), ("b", {"path": "y"})])
        self.assertEqual(events[-1], StreamEnd(finish_reason="tool_calls"))

        server = Server(sse(call(0, id="a", function={"name": "read_file", "arguments": "{roto"}), piece("tool_calls")))
        self.assertEqual(list(adapter(server).stream_events(chat(tools=[TOOL])))[0].code, "invalid_tool_call")

    def test_usage_cost_and_rate_limits(self):
        response = httpx.Response(200, headers={"x-ratelimit-remaining-requests": "9"}, text=sse(piece("stop", content="a"), USAGE))
        pricing = ModelPricing(input_per_million=1, output_per_million=2)
        usage = list(adapter(Server(response), pricing=pricing).stream_events(chat()))[-2]
        self.assertEqual((usage.prompt_tokens, usage.completion_tokens, usage.estimated_cost_usd), (1000, 500, 0.002))
        self.assertEqual(usage.rate_limit.remaining_requests, 9)
        self.assertGreaterEqual(usage.ttft_ms, 0)

    def test_http_errors_are_normalized_without_the_key(self):
        cases = (
            (401, "Incorrect API key " + KEY, "authentication"), (404, "no existe", "model_not_found"),
            (402, "sin saldo", "quota_exceeded"), (400, "maximum context length is 10", "context_overflow"),
            (400, "otro", "inference_error"), (302, "", "endpoint_not_allowed"), (500, "fallo", "provider_unreachable"),
        )
        for status, message, code in cases:
            with self.subTest(status=status, message=message):
                server = Server(httpx.Response(status, json={"error": {"message": message}}))
                events = list(adapter(server).stream_events(chat()))
                self.assertEqual((events[0].code, len(server.requests)), (code, 1))
                self.assertNotIn(KEY, str(events))
        quota = httpx.Response(429, json={"error": {"message": "x", "code": "insufficient_quota"}})
        self.assertEqual(list(adapter(Server(quota)).stream_events(chat()))[0].code, "quota_exceeded")

    def test_rate_limit_waits_for_retry_after_and_gives_up(self):
        limited = httpx.Response(429, headers={"retry-after": "7"}, json={"error": {"message": "lento"}})
        server = Server(limited, sse(piece("stop", content="ok")))
        self.assertEqual(text(adapter(server).stream_events(chat())), "ok")
        self.assertEqual(self.wait.call_args.args, (7.0,))
        server = Server(*[httpx.Response(429, json={}) for _ in range(3)])
        events = list(adapter(server).stream_events(chat()))
        self.assertEqual((events[0].code, events[0].retryable, len(server.requests)), ("rate_limit", True, 3))
        server = Server(httpx.Response(429, headers={"retry-after": "3600"}, json={}))
        self.assertEqual(list(adapter(server).stream_events(chat()))[0].retry_after_seconds, 3600)

    def test_unsupported_optional_parameters_are_dropped(self):
        def rejected(message):
            return httpx.Response(400, json={"error": {"message": message}})

        server = Server(
            rejected("unknown field stream_options"), rejected("unknown field max_completion_tokens"),
            rejected("temperature does not support 0.7"), sse(piece("stop", content="ok")),
        )
        self.assertEqual(text(adapter(server).stream_events(chat())), "ok")
        body = server.body()
        self.assertFalse({"stream_options", "max_completion_tokens", "temperature"} & body.keys())
        self.assertEqual(body["max_tokens"], 1024)
        server = Server(*[rejected("max_tokens max_completion_tokens") for _ in range(9)])
        self.assertEqual(list(adapter(server).stream_events(chat()))[0].code, "inference_error")
        self.assertEqual(len(server.requests), 4)

    def test_interrupted_streams_are_errors_and_partial_text_is_kept(self):
        for body, code in (
            (sse(piece(content="a"), done=False), "provider_unreachable"),
            (sse(piece(content="a"), {"error": {"message": "caído", "code": 503}}), "provider_unreachable"),
            (sse(piece(content="a"), piece("content_filter")), "content_filtered"),
            (sse(piece(content="a")) .replace("data: [DONE]", "data: {roto"), "inference_error"),
        ):
            with self.subTest(code=code, body=body[-40:]):
                server = Server(body)
                events = list(adapter(server).stream_events(chat()))
                self.assertEqual((text(events), events[-2].code, len(server.requests)), ("a", code, 1))
        self.assertEqual(list(adapter(Server(httpx.ConnectError("x"))).stream_events(chat()))[0].code, "provider_unreachable")

    def test_cancelling_closes_the_response(self):
        server, token = Server(sse(*[piece(content="a")] * 50)), CancellationToken()
        stream = adapter(server).stream_events(chat(), token)
        next(stream)
        token.cancel()
        self.assertEqual(list(stream), [StreamEnd(finish_reason="cancelled")])

    def test_embeddings_and_models(self):
        server = Server({"data": [{"index": 1, "embedding": [0, 2]}, {"index": 0, "embedding": [3, 0]}], "usage": {"prompt_tokens": 4}})
        result = adapter(server).embed(EmbeddingRequest(texts=["a", "b"]))
        self.assertEqual((result.vectors, result.prompt_tokens), ([[1, 0], [0, 1]], 4))
        with self.assertRaises(e.InferenceError):
            adapter(Server({"data": []})).embed(EmbeddingRequest(texts=["a"]))
        self.assertEqual(adapter(Server({"data": [{"id": "m1"}]})).list_models(), ["m1"])
        self.assertEqual(adapter(Server(httpx.ConnectError("x"))).health().status, "error")

    def test_missing_key_never_opens_a_connection(self):
        server = Server()
        backend = OpenAICompatibleAdapter("openai", "m", transport=server.transport())
        self.assertEqual(list(backend.stream_events(chat()))[0].code, "authentication")
        self.assertEqual(server.requests, [])

    def test_ollama_reports_its_real_capabilities(self):
        details = {
            "capabilities": ["completion", "tools"], "parameters": "stop \"x\"\nnum_ctx                        8192",
            "model_info": {"llama.context_length": 131072},
        }
        server = Server(details)
        backend = OpenAICompatibleAdapter("ollama", "llama3", transport=server.transport())
        self.assertTrue(backend.capabilities().supports_native_tools)
        self.assertFalse(backend.capabilities().supports_vision)
        self.assertEqual(backend.capabilities().context_window.effective, 8192)
        self.assertEqual([str(request.url) for request in server.requests], ["http://127.0.0.1:11434/api/show"])


class EndpointTests(SimpleTestCase):
    def test_forbidden_addresses(self):
        for url in (
            "ftp://host", "https://", "https://usuario:clave@host", "https://host/v1?key=1", "http://169.254.169.254/latest",
            "https://169.254.169.254", "http://[fe80::1]/", "http://0.0.0.0", "http://8.8.8.8", "http://[::ffff:169.254.169.254]/",
            "http://100.100.100.200", "https://host:puerto",
        ):
            with self.subTest(url), self.assertRaises(e.EndpointNotAllowedError):
                http.parse_endpoint(url)
        for url in ("http://127.0.0.1:1234/v1", "http://192.168.1.5:8000", "https://8.8.8.8", "http://[::1]:80/v1", "https://api.test/v1"):
            self.assertEqual(http.parse_endpoint(url + "/"), url)
        self.assertTrue(http.is_loopback_url("http://localhost:1/v1"))
        for url in ("http://localhost.atacante.test", "http://192.168.1.5", "https://127.0.0.1.atacante.test"):
            self.assertFalse(http.is_loopback_url(url))

    def test_resolved_address_is_checked_before_sending_anything(self):
        for url, peer in (
            ("https://rebinding.test", "169.254.169.254"), ("http://publico.test", "8.8.8.8"), ("http://localhost:1", "192.168.1.5"),
        ):
            with self.subTest(url):
                stream = type("Stream", (), {
                    "closed": False, "close": lambda self: setattr(self, "closed", True),
                    "get_extra_info": lambda self, name, peer=peer: (peer, 1),
                })()
                with self.assertRaises(e.EndpointNotAllowedError):
                    http._Connection(url, None).trace("connection.connect_tcp.complete", {"return_value": stream})
                self.assertTrue(stream.closed)


class AbortTests(SimpleTestCase):
    def test_cancelling_wakes_a_request_to_a_silent_server(self):
        """El servidor acepta la petición y no responde ni cierra: cancelar no puede depender de él."""
        for head in (b"", b"HTTP/1.1 200 OK\r\nContent-Length: 9\r\n\r\nabc"):
            with self.subTest(head), socket.create_server(("127.0.0.1", 0)) as listener:
                accepted = []

                def serve():
                    connection, _ = listener.accept()
                    accepted.append(connection)
                    connection.recv(4096)
                    connection.sendall(head)

                threading.Thread(target=serve, daemon=True).start()
                token, cancelled = CancellationToken(), []

                def cancel():
                    time.sleep(0.5)
                    cancelled.append(time.monotonic())
                    token.cancel()

                threading.Thread(target=cancel, daemon=True).start()
                url = f"http://127.0.0.1:{listener.getsockname()[1]}/"
                with self.assertRaises(e.InferenceError):
                    with http.open_response("GET", url, token=token, timeout=20) as response:
                        list(response.iter_raw())
                self.assertTrue(cancelled)
                self.assertLess(time.monotonic() - cancelled[0], 5)
                accepted[0].close()
