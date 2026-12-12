import base64
import threading
from unittest.mock import patch

from django.test import SimpleTestCase
from pydantic import BaseModel, ValidationError

from apps.inference import contracts as c
from apps.inference import exceptions as e
from apps.inference.backends.llamacpp import LlamaCppBackend
from apps.inference.backends.mock import DeterministicMockAdapter, MockBackend
from apps.inference.cancellation import CancellationRegistry, CancellationToken


PNG = base64.b64encode(b"\x89PNG\r\n\x1a\nresto").decode()
USER = {"role": "user", "content": "hola mundo"}
TOOL = {"name": "read_file", "parameters": {"type": "object", "properties": {"path": {"type": "string"}}}}


def chat(**fields):
    return c.ChatRequest(**{"messages": [USER], **fields})


def adapter(script=None, **fields):
    backend = DeterministicMockAdapter(script, **fields)
    backend.load("mock")
    return backend


class ContractTests(SimpleTestCase):
    def test_stream_events_round_trip_through_json(self):
        call = c.ToolCall(id="1", name="read_file", arguments={"path": "a.py"})
        for event in (
            c.TextDelta(delta="ñ"), c.ReasoningDelta(delta="pienso"), c.ToolCallEvent(call=call),
            c.UsageMetrics(prompt_tokens=3, rate_limit=c.RateLimitStatus(remaining_requests=1)),
            c.StreamError(code="rate_limit", message="espera", retryable=True, retry_after_seconds=2),
            c.StreamEnd(finish_reason="tool_calls"),
        ):
            with self.subTest(event=event.type):
                self.assertEqual(c.STREAM_EVENT.validate_json(event.model_dump_json()), event)
        with self.assertRaises(ValidationError):
            c.STREAM_EVENT.validate_python({"type": "otro"})

    def test_contracts_are_immutable_and_reject_unknown_fields(self):
        with self.assertRaises(ValidationError):
            c.TextDelta(delta="a").delta = "b"
        with self.assertRaises(ValidationError):
            chat(inventado=1)

    def test_multimodal_turn_exposes_text_and_images(self):
        turn = c.ChatTurn(role="user", content=[
            {"type": "text", "text": "mira"}, {"type": "image", "media_type": "image/png", "data": PNG},
        ])
        self.assertEqual(turn.text, "mira")
        self.assertEqual(len(turn.images), 1)
        self.assertNotIn(PNG, repr(turn))

    def test_invalid_images_are_rejected_without_echoing_their_content(self):
        for media_type, data in (
            ("image/png", "no es base64"), ("image/jpeg", PNG), ("image/svg+xml", PNG),
            ("image/png", "A" * (4 * c.MAX_IMAGE_BYTES)),
        ):
            with self.subTest(media_type=media_type, length=len(data)):
                with self.assertRaises(ValidationError) as caught:
                    c.ImagePart(media_type=media_type, data=data)
                self.assertNotIn(f"input_value='{data[:12]}", str(caught.exception))
        image = {"type": "image", "media_type": "image/png", "data": PNG}
        with patch.object(c, "MAX_REQUEST_IMAGE_BYTES", 20), self.assertRaises(ValidationError):
            chat(messages=[{"role": "user", "content": [image, image]}])

    def test_inconsistent_tool_requests_are_rejected(self):
        invalid = (
            {"tool_choice": "required"}, {"tools": [TOOL], "tool_choice": {"name": "otra"}}, {"tools": [TOOL, TOOL]},
            {"tools": [{"name": "con espacio"}]}, {"tools": [{"name": "x", "parameters": {"type": "array"}}]},
            {"messages": [{"role": "tool", "content": "resultado"}]},
            {"messages": [{**USER, "tool_calls": [{"id": "1", "name": "x"}]}]},
        )
        for fields in invalid:
            with self.subTest(fields=fields), self.assertRaises(ValidationError):
                chat(**fields)

    def test_response_schema_comes_from_a_pydantic_model(self):
        class Plan(BaseModel):
            steps: list[str]

        schema = c.ResponseSchema.from_model(Plan)
        self.assertEqual((schema.name, schema.json_schema["required"]), ("Plan", ["steps"]))

    def test_embeddings_are_normalized_and_consistent(self):
        result = c.EmbeddingResult.normalized([[3, 4], [0, 2]])
        self.assertEqual((result.vectors, result.dimension), ([[0.6, 0.8], [0, 1]], 2))
        for vectors in ([[1, 2], [1]], [[0, 0]], [[float("nan")]], []):
            with self.subTest(vectors=vectors), self.assertRaises(ValueError):
                c.EmbeddingResult.normalized(vectors)

    def test_context_window_and_cost(self):
        self.assertEqual(c.ContextWindowSpec(trained=8192, loaded=2048).effective, 2048)
        self.assertEqual(c.ContextWindowSpec(trained=2048, loaded=8192).effective, 2048)
        self.assertEqual(c.ModelPricing(input_per_million=2, output_per_million=10).estimate(1_000_000, 500_000), 7)


class ErrorTests(SimpleTestCase):
    def test_provider_messages_never_expose_credentials(self):
        secret = "0123456789abcdef0123456789abcdef"
        for text in (
            f"Authorization: Basic {secret}", f"{{'api-key': '{secret}'}}", f"x-api-key={secret}\nfin",
            f"GET https://host/v1?key={secret}&alt=sse", f'"x-goog-api-key": "{secret}"',
            f"Authorization: Bearer {secret}",
        ):
            with self.subTest(text=text):
                self.assertNotIn(secret, str(e.ProviderUnreachableError(text)))
        self.assertNotIn(secret, str(e.AuthenticationProviderError(f"clave {secret} errónea", secrets=[secret])))
        self.assertLessEqual(len(str(e.InferenceError("x" * 9000))), 500)

    def test_retry_delay_only_applies_to_transient_errors(self):
        limited = e.RateLimitProviderError(retry_after_seconds=5)
        self.assertEqual(e.retry_delay(limited, 0, rng=lambda: 1), 5)
        self.assertEqual(e.retry_delay(limited, 3, rng=lambda: 1), 8)
        self.assertEqual(e.retry_delay(e.ProviderUnreachableError(), 1, rng=lambda: 0), 1)
        self.assertIsNone(e.retry_delay(e.RateLimitProviderError(retry_after_seconds=3600), 0))
        self.assertIsNone(e.retry_delay(e.AuthenticationProviderError(), 0))
        self.assertIsNone(e.retry_delay(ValueError(), 0))


class CancellationTests(SimpleTestCase):
    def test_callbacks_run_once_even_if_one_fails_or_threads_compete(self):
        token, calls, results = CancellationToken(), [], []
        token.on_cancel(lambda: 1 / 0)
        token.on_cancel(lambda: calls.append("activo"))
        token.on_cancel(lambda: calls.append("retirado"))()
        threads = [threading.Thread(target=lambda: results.append(token.cancel())) for _ in range(8)]
        with self.assertLogs("apps.inference.cancellation", "WARNING"):
            for thread in threads:
                thread.start()
            for thread in threads:
                thread.join()
        self.assertEqual((results.count(True), calls), (1, ["activo"]))
        token.on_cancel(lambda: calls.append("tardío"))
        self.assertEqual(calls, ["activo", "tardío"])

    def test_registry_only_knows_requests_in_progress(self):
        registry = CancellationRegistry()
        with registry.track("a") as token:
            with self.assertRaises(ValueError), registry.track("a"):
                pass
            self.assertTrue(registry.cancel("a"))
            self.assertTrue(token.cancelled)
            self.assertFalse(registry.cancel("a"))
        self.assertFalse(registry.cancel("a"))


class StreamContractTests(SimpleTestCase):
    def test_every_stream_has_a_single_final_event(self):
        delta = c.TextDelta(delta="a")
        cases = {
            "normal": (adapter(), chat(), "stop", None),
            "sin cierre propio": (adapter([delta]), chat(), "stop", None),
            "eventos tras el cierre": (adapter([c.StreamEnd(finish_reason="length"), delta]), chat(), "length", None),
            "herramienta": (adapter(), chat(tools=[TOOL], tool_choice="required"), "tool_calls", None),
            "sin cargar": (DeterministicMockAdapter(), chat(), "error", "model_not_loaded"),
            "429": (adapter([delta, e.RateLimitProviderError(retry_after_seconds=2)]), chat(), "error", "rate_limit"),
            "sin herramientas": (
                adapter(capabilities=c.ModelCapabilities()), chat(tools=[TOOL]), "error", "unsupported_capability"),
        }
        for name, (backend, request, reason, code) in cases.items():
            with self.subTest(name):
                events = list(backend.stream_events(request))
                self.assertEqual([x for x in events if x.type == "end"], [c.StreamEnd(finish_reason=reason)])
                self.assertEqual(events[-1].type, "end")
                self.assertEqual([x.code for x in events if x.type == "error"], [code] if code else [])

    def test_output_is_deterministic_and_reports_usage(self):
        events = list(adapter().stream_events(chat()))
        self.assertEqual(events, list(adapter().stream_events(chat())))
        self.assertEqual(events[-2], c.UsageMetrics(prompt_tokens=2, completion_tokens=5))

    def test_cancellation_stops_the_stream_and_closes_the_adapter(self):
        token, closed = CancellationToken(), []

        class Endless(DeterministicMockAdapter):
            def _events(self, request, token):
                try:
                    while True:
                        yield c.ReasoningDelta(delta=".")
                finally:
                    closed.append(True)

        stream = Endless().stream_events(chat(), token)
        self.assertEqual(next(stream).type, "reasoning_delta")
        token.cancel()
        self.assertEqual(list(stream), [c.StreamEnd(finish_reason="cancelled")])
        abandoned = Endless().stream_events(chat())
        next(abandoned)
        abandoned.close()
        self.assertEqual(closed, [True, True])

    def test_network_error_after_cancelling_is_a_cancellation(self):
        token = CancellationToken()

        class Aborted(DeterministicMockAdapter):
            def _events(self, request, token):
                token.cancel()
                raise ConnectionError
                yield

        self.assertEqual(list(Aborted().stream_events(chat(), token)), [c.StreamEnd(finish_reason="cancelled")])

    def test_unexpected_errors_do_not_leak_their_message(self):
        with self.assertLogs("apps.inference.backends.base", "ERROR") as logs:
            events = list(adapter([RuntimeError("clave-privada")]).stream_events(chat()))
        self.assertEqual(events[0].code, "inference_error")
        self.assertNotIn("clave-privada", str(events) + str(logs.output))

    def test_text_only_backends_work_through_the_typed_stream(self):
        backend = MockBackend()
        backend.load_delay = backend.chat_delay = 0
        self.assertEqual(list(backend.stream_events(chat()))[0].code, "model_not_loaded")
        backend.load("mock")
        events = list(backend.stream_events(chat()))
        self.assertEqual("".join(x.delta for x in events[:-1]).strip(), backend.chat(chat()).text)

    def test_embeddings(self):
        request = c.EmbeddingRequest(texts=["uno", "dos", "uno"])
        result = adapter().embed(request)
        self.assertEqual(result.vectors[0], result.vectors[2])
        self.assertNotEqual(result.vectors[0], result.vectors[1])
        with self.assertRaises(e.UnsupportedCapabilityError):
            MockBackend().embed(request)

    def test_llamacpp_receives_plain_messages_and_rejects_tools(self):
        backend = LlamaCppBackend()
        self.assertEqual(backend._messages(chat()), [USER])
        with self.assertRaises(e.UnsupportedCapabilityError):
            backend._messages(chat(tools=[TOOL]))
