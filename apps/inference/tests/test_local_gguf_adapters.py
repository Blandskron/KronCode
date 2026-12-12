import sys
import threading
import time
from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import patch

import psutil
from django.conf import settings
from django.test import SimpleTestCase

from apps.inference import exceptions as e
from apps.inference.backends import llama_server, llamacpp
from apps.inference.backends.llama_server import LlamaServerAdapter
from apps.inference.cancellation import CancellationToken
from apps.inference.contracts import ChatRequest, EmbeddingRequest, StreamEnd, TextDelta
from apps.models_registry.tests.test_gguf_inspector import base, gguf


FAKE = [getattr(sys, "_base_executable", sys.executable), str(Path(__file__).with_name("fake_llama_server.py"))]


def ask(text="hola"):
    return ChatRequest(messages=[{"role": "user", "content": text}])


class LlamaServerTests(SimpleTestCase):
    def setUp(self):
        directory = TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name).resolve()
        override = self.settings(LOCAL_PATHS=replace(settings.LOCAL_PATHS, data=self.root, logs=self.root))
        override.enable()
        self.addCleanup(override.disable)
        self.backend = LlamaServerAdapter(command=FAKE, load_timeout=30)
        self.addCleanup(self.backend.unload)

    def model(self, name="modelo.gguf"):
        path = self.root / name
        path.write_bytes(gguf(base()))
        return str(path)

    def events(self):
        return (self.root / "eventos.txt").read_text(encoding="utf-8").split()

    def wait_event(self, name):
        deadline = time.monotonic() + 5
        while name not in self.events() and time.monotonic() < deadline:
            time.sleep(0.02)
        self.assertIn(name, self.events())

    def pid(self):
        return self.backend._supervisor.status("llama-server").pid

    def test_one_load_serves_consecutive_turns_and_unload_ends_the_process(self):
        path = self.model()
        for _ in range(3):
            self.backend.load(path)
            result = self.backend.chat(ask())
            self.assertEqual((result.text, result.prompt_tokens, result.completion_tokens), ("Hola", 5, 2))
        self.assertEqual((self.events(), self.backend.load_count), (["cargado"], 1))
        self.assertEqual(self.backend.count_tokens("uno dos tres"), 3)
        self.assertEqual(self.backend.embed(EmbeddingRequest(texts=["a", "b"])).dimension, 2)
        capabilities = self.backend.capabilities()
        self.assertTrue(capabilities.supports_native_tools)
        self.assertEqual(capabilities.context_window.effective, 2048)
        health = self.backend.health()
        self.assertEqual((health.status, health.model_name), ("ok", "modelo"))
        self.assertGreater(health.memory_usage_mb, 0)
        pid = self.pid()
        self.backend.unload()
        self.assertFalse(psutil.pid_exists(pid))
        self.assertEqual(self.backend.health().status, "error")

    def test_cancellation_reaches_the_server_while_streaming_and_during_prefill(self):
        self.backend.load(self.model())
        token = CancellationToken()
        stream = self.backend.stream_events(ask("infinito"), token)
        self.assertEqual(next(stream), TextDelta(delta="Hola"))
        token.cancel()
        self.assertEqual(list(stream), [StreamEnd(finish_reason="cancelled")])
        self.wait_event("cancelado")
        (self.root / "eventos.txt").write_text("", encoding="utf-8")

        token = CancellationToken()
        cancelled_at = []
        timer = threading.Timer(0.5, lambda: (cancelled_at.append(time.monotonic()), token.cancel()))
        timer.start()
        self.assertEqual(list(self.backend.stream_events(ask("prefill"), token)), [StreamEnd(finish_reason="cancelled")])
        self.assertLess(time.monotonic() - cancelled_at[0], 0.5)
        self.wait_event("cancelado")

    def test_crash_is_recoverable_and_the_next_request_reloads(self):
        self.backend.load(self.model())
        events = list(self.backend.stream_events(ask("morir")))
        self.assertEqual((events[-2].code, events[-2].retryable), ("provider_unreachable", True))
        deadline = time.monotonic() + 5
        while self.backend._running() and time.monotonic() < deadline:
            time.sleep(0.02)
        self.assertEqual(self.backend.chat(ask()).text, "Hola")
        self.assertEqual(self.backend.load_count, 2)

    def test_load_failures_are_explained_and_leave_no_process(self):
        with self.assertRaises(e.OutOfMemoryInferenceError):
            self.backend.load(self.model("oom.gguf"))
        self.assertIsNone(self.backend._supervisor)
        for path in ("relativo.gguf", str(self.root / "falta.gguf"), __file__):
            with self.subTest(path=path), self.assertRaises(e.ModelNotLoadedError):
                self.backend.load(path)

    def test_executable_is_never_taken_from_the_working_directory(self):
        name = llama_server._EXECUTABLE
        (self.root / name).write_bytes(b"")
        (self.root / name).chmod(0o755)
        with patch.dict("os.environ", {"PATH": ".", "KRONCODE_LLAMA_SERVER": ""}), patch("os.getcwd", return_value=str(self.root)):
            self.assertIsNone(llama_server.find_llama_server())
        with patch.dict("os.environ", {"PATH": str(self.root), "KRONCODE_LLAMA_SERVER": ""}):
            self.assertEqual(llama_server.find_llama_server(), self.root / name)


class FakeLlama:
    ctx = object()
    active = 0
    overlapped = False

    def __init__(self, **options):
        self.n_tokens = 10
        self.was_reset = False

    def reset(self):
        self.was_reset = True

    def create_chat_completion(self, stream=False, **_options):
        def chunks():
            FakeLlama.active += 1
            FakeLlama.overlapped |= FakeLlama.active > 1
            try:
                for piece in ("<think>", "idea", "</think>", "Hola", " mundo"):
                    time.sleep(0.005)
                    yield {"choices": [{"delta": {"content": piece}}]}
                yield {"choices": [{"delta": {}, "finish_reason": "length"}]}
            finally:
                FakeLlama.active -= 1
        return chunks()


class LlamaCppTests(SimpleTestCase):
    def setUp(self):
        for name, value in (("HAS_LLAMA_CPP", True), ("Llama", FakeLlama)):
            patcher = patch.object(llamacpp, name, value, create=True)
            patcher.start()
            self.addCleanup(patcher.stop)
        self.backend = llamacpp.LlamaCppBackend()
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.model = Path(directory.name) / "modelo.gguf"
        self.model.write_bytes(gguf(base()))

    def test_model_is_loaded_once_and_turns_do_not_overlap(self):
        results = []

        def turn():
            self.backend.load(str(self.model))
            results.append(list(self.backend.stream_events(ask())))

        threads = [threading.Thread(target=turn) for _ in range(4)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()
        self.assertEqual((self.backend.load_count, FakeLlama.overlapped, len(results)), (1, False, 4))
        kinds = [event.type for event in results[0]]
        self.assertEqual(kinds, ["reasoning_delta", "text_delta", "text_delta", "usage", "end"])
        self.assertEqual(results[0][-1].finish_reason, "length")
        self.assertEqual((results[0][-2].prompt_tokens, results[0][-2].completion_tokens), (5, 5))

    def test_abort_callback_follows_the_token_and_is_removed(self):
        installed = []
        module = SimpleNamespace(
            ggml_abort_callback=lambda function: function,
            llama_set_abort_callback=lambda context, callback, data: installed.append(callback),
        )
        self.backend.load(str(self.model))
        token = CancellationToken()
        with patch.dict(sys.modules, {"llama_cpp": module}):
            stream = self.backend.stream_events(ask(), token)
            next(stream)
            self.assertFalse(installed[0](None))
            token.cancel()
            self.assertTrue(installed[0](None))
            self.assertEqual(list(stream), [StreamEnd(finish_reason="cancelled")])
        self.assertEqual(installed[1:], [0])
        self.assertTrue(self.backend.llm.was_reset)
        self.assertFalse(self.backend._lock.locked())
