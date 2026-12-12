import json
import sys
from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from django.conf import settings
from django.test import SimpleTestCase

from apps.core.hardware import CPUInfo, GPUInfo, HardwareProfile
from apps.inference import exceptions as e
from apps.inference import optimizer
from apps.inference.backends import llamacpp
from apps.inference.backends.llama_server import LlamaServerAdapter, engine_backends
from apps.inference.cancellation import CancellationToken
from apps.inference.contracts import ChatRequest
from apps.inference.optimizer import GIB, ModelShape, plan_load
from apps.models_registry.gguf_inspector import inspect_model
from apps.models_registry.tests.test_gguf_inspector import CVE_PAYLOAD, base, gguf

from .test_local_gguf_adapters import FAKE


def machine(ram, free, *gpus, cores=8):
    return HardwareProfile(
        system="Windows", system_version="11", ram_total=int(ram * GIB), ram_available=int(free * GIB), disk_free=None,
        cpu=CPUInfo(name="CPU", architecture="x86_64", physical_cores=cores, logical_cores=cores * 2, features=()),
        gpus=gpus, probes={})


def card(total, free, *backends, shared=False):
    return GPUInfo(name="Tarjeta", vendor="nvidia", backends=backends or ("cuda", "vulkan"), shared_memory=shared,
                   memory_total=int(total * GIB), memory_free=None if free is None else int(free * GIB))


def model(size, layers=32, groups=8, context=131072):
    """Modelo con cabezas de 128 valores, como Llama 3 o Qwen."""
    values = layers * groups * 128
    return ModelShape("Modelo", int(size * GIB), layers, context, values, values)


SMALL, MEDIUM, LARGE = model(1.1, 28, 2), model(4.7), model(8.4, 40)
HUGE = model(18.5, 64)

LIGHT = machine(8, 4.5, cores=4)
LAPTOP = machine(16, 10, card(8, 7, "vulkan", shared=True), cores=4)
WORKSTATION = machine(32, 20, card(8, 7.6))
APPLE = machine(64, 48, card(48, 48, "metal", shared=True))


class CacheSizeTests(SimpleTestCase):
    def test_known_models(self):
        # Llama 3 8B: 32 capas × 8 grupos × 128 valores × 2 matrices × 2 bytes = 128 KiB por token.
        self.assertEqual(MEDIUM.cache_size(8192), GIB)
        # Qwen2.5 1.5B: 112 MiB con 4.096 tokens.
        self.assertEqual(SMALL.cache_size(4096), 112 * 2**20)
        self.assertEqual(MEDIUM.cache_size(8192, "q8_0"), GIB // 2 + GIB // 2 * 34 // 64)

    def test_shape_comes_from_the_header(self):
        with TemporaryDirectory() as folder:
            path = Path(folder) / "m.gguf"

            def shape(**extra):
                path.write_bytes(gguf(base(**extra)))
                return ModelShape.from_model(inspect_model(path))

            # 28 capas, 1536 valores en 12 cabezas y 2 grupos.
            self.assertEqual((shape().cache_keys, shape().layers, shape().context_length), (28 * 2 * 128, 28, 32768))
            wide = shape(qwen2__attention__key_length=(4, 256))
            self.assertEqual((wide.cache_keys, wide.cache_values), (28 * 2 * 256, 28 * 2 * 128))
            # Grupos distintos en cada capa: se supone el máximo, que es una por cabeza.
            path.write_bytes(gguf([
                (key, 9, (4, [2] * 28)) if key.endswith("head_count_kv") else (key, kind, value)
                for key, kind, value in base()]))
            self.assertEqual(ModelShape.from_model(inspect_model(path)).cache_keys, 28 * 12 * 128)

    def test_unknown_metadata_is_estimated_generously(self):
        unknown = ModelShape("X", MEDIUM.weights)
        self.assertGreaterEqual(unknown.cache_size(8192), MEDIUM.cache_size(8192))
        self.assertEqual(plan_load(unknown, WORKSTATION).rating, "optimal")


class PlanTests(SimpleTestCase):
    def test_reference_computers(self):
        for name, profile, shape, rating, context in (
            ("ligero", LIGHT, SMALL, "cpu", 4096), ("ligero", LIGHT, MEDIUM, "risk", 4096),
            ("portátil", LAPTOP, MEDIUM, "cpu", 8192), ("portátil", LAPTOP, HUGE, "risk", 4096),
            ("estación", WORKSTATION, MEDIUM, "optimal", 8192), ("estación", WORKSTATION, LARGE, "hybrid", 8192),
            ("apple", APPLE, HUGE, "optimal", 32768),
        ):
            with self.subTest(name, size=shape.weights / GIB):
                plan = plan_load(shape, profile)
                self.assertEqual((plan.rating, plan.n_ctx), (rating, context))
        self.assertTrue(plan_load(MEDIUM, LIGHT).blocked)
        self.assertTrue(plan_load(HUGE, LAPTOP).blocked)

    def test_acceptance_cases(self):
        size = 4.7e9 / GIB
        self.assertEqual(plan_load(model(size), machine(16, 10, card(8, 7.5))).n_gpu_layers, 33)
        partial = plan_load(model(size), machine(16, 10, card(4, 3.6)))
        self.assertEqual(partial.rating, "hybrid")
        self.assertTrue(0 < partial.n_gpu_layers < 33)
        blocked = plan_load(model(24e9 / GIB), machine(8, 5))
        self.assertEqual((blocked.rating, blocked.blocked, blocked.n_gpu_layers), ("risk", True, 0))

    def test_plans_never_exceed_the_safe_memory(self):
        profiles = [machine(ram, ram * share, *cards)
                    for ram in (8, 16, 32, 64) for share in (0.2, 0.5, 0.9)
                    for cards in ((), (card(4, 3),), (card(8, 1),), (card(24, None),), (card(8, 7), card(12, 11)))]
        for profile in profiles:
            for shape in (SMALL, MEDIUM, LARGE, HUGE, model(40, 80), ModelShape("X", 5 * GIB)):
                plan = plan_load(shape, profile)
                total = shape.weights + shape.cache_size(plan.n_ctx, plan.cache_type)
                layers = (shape.layers or 32) + 1
                on_gpu = total * plan.n_gpu_layers // layers
                free = sum((gpu.memory_free or gpu.memory_total // 2) for gpu in profile.gpus)
                with self.subTest(plan=plan, free=free):
                    self.assertTrue(0 <= plan.n_gpu_layers <= layers)
                    self.assertLessEqual(on_gpu, free * 0.88)
                    if plan.rating != "risk":
                        self.assertLessEqual(total - on_gpu, profile.ram_available * 0.75)
                        self.assertFalse(plan.blocked)
                    elif not plan.blocked:
                        self.assertLessEqual(total - on_gpu, profile.ram_available)

    def test_tight_memory_warns_without_blocking(self):
        plan = plan_load(MEDIUM, machine(16, 6))
        self.assertEqual((plan.rating, plan.blocked, plan.n_ctx), ("risk", False, 4096))
        self.assertIn("casi toda la memoria", plan.notice)

    def test_cache_is_compressed_only_when_needed(self):
        self.assertEqual(plan_load(MEDIUM, WORKSTATION).cache_type, "f16")
        # 4,7 + 0,5 de caché no caben en la memoria segura; comprimida, sí.
        safe = MEDIUM.weights + MEDIUM.cache_size(4096, "q8_0") + 2**20 + optimizer.COMPUTE_BUFFER
        plan = plan_load(MEDIUM, machine(32, 20, card(8, safe / 0.88 / GIB)))
        self.assertEqual((plan.rating, plan.cache_type, plan.n_ctx), ("optimal", "q8_0", 4096))

    def test_context_does_not_exceed_the_trained_one(self):
        for trained, expected in ((2048, 2048), (6000, 4096), (None, 32768)):
            self.assertEqual(plan_load(replace(SMALL, context_length=trained), WORKSTATION).n_ctx, expected)

    def test_gpu_is_used_only_if_the_engine_supports_it(self):
        self.assertEqual(plan_load(MEDIUM, WORKSTATION, frozenset({"vulkan"})).rating, "optimal")
        for backends in (frozenset(), frozenset({"metal"})):
            self.assertEqual(plan_load(MEDIUM, WORKSTATION, backends).n_gpu_layers, 0)

    def test_manual_settings(self):
        plan = plan_load(MEDIUM, WORKSTATION, n_ctx=2048, n_gpu_layers=10)
        self.assertEqual((plan.n_ctx, plan.n_gpu_layers, plan.rating), (2048, 10, "hybrid"))
        self.assertEqual(plan_load(MEDIUM, WORKSTATION, n_gpu_layers=0).rating, "cpu")
        # Una gráfica integrada por Vulkan sólo se usa si se pide.
        self.assertEqual(plan_load(SMALL, LAPTOP).n_gpu_layers, 0)
        self.assertEqual(plan_load(SMALL, LAPTOP, n_gpu_layers=99).n_gpu_layers, 29)
        self.assertEqual(plan_load(MEDIUM, WORKSTATION, n_ctx=131072).rating, "hybrid")
        self.assertEqual(plan_load(LARGE, WORKSTATION, n_gpu_layers=99).rating, "risk")
        self.assertIn("ninguna gráfica", plan_load(SMALL, LIGHT, n_gpu_layers=20).notice)
        self.assertTrue(plan_load(HUGE, LAPTOP, n_ctx=512, n_gpu_layers=99).blocked)

    def test_threads_leave_one_core_free(self):
        self.assertEqual(plan_load(SMALL, LAPTOP).n_threads, 3)
        self.assertEqual(plan_load(SMALL, machine(16, 10, cores=1)).n_threads, 1)


class LoadCase(SimpleTestCase):
    profile = WORKSTATION

    def setUp(self):
        directory = TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name).resolve()
        override = self.settings(LOCAL_PATHS=replace(settings.LOCAL_PATHS, data=self.root, logs=self.root))
        override.enable()
        self.addCleanup(override.disable)
        patcher = patch.object(optimizer.hardware, "profile", lambda refresh=False: self.profile)
        patcher.start()
        self.addCleanup(patcher.stop)

    def model(self, name="modelo.gguf", data=None):
        path = self.root / name
        path.write_bytes(data or gguf(base()))
        return str(path)


class LlamaServerFallbackTests(LoadCase):
    def setUp(self):
        super().setUp()
        self.backend = LlamaServerAdapter(command=[*FAKE, "--fake-devices", "Vulkan0,CUDA0"], load_timeout=30)
        self.addCleanup(self.backend.unload)

    def arguments(self):
        values = json.loads((self.root / "argumentos.json").read_text(encoding="utf-8"))
        return {name: value for name, value in zip(values, values[1:]) if name.startswith("--")}

    def events(self):
        return (self.root / "eventos.txt").read_text(encoding="utf-8").split()

    def test_plan_reaches_the_server(self):
        self.backend.load(self.model())
        arguments = self.arguments()
        self.assertEqual(
            [arguments[name] for name in ("--ctx-size", "--n-gpu-layers", "--threads", "--batch-size")],
            ["32768", "29", "7", "512"])
        self.assertNotIn("--device", arguments)
        self.assertEqual((self.backend.plan.rating, self.backend.take_notice()), ("optimal", ""))

    def test_gpu_failure_is_retried_on_the_cpu_and_reported_once(self):
        with self.assertLogs(optimizer.logger, "WARNING"):
            self.backend.load(self.model("gpu-rota.gguf"))
        self.assertEqual(self.events(), ["gráfica", "cargado"])
        arguments = self.arguments()
        self.assertEqual((arguments["--n-gpu-layers"], arguments["--device"]), ("0", "none"))
        self.assertEqual(self.backend.load_count, 1)
        self.assertEqual(self.backend.chat(ChatRequest(messages=[{"role": "user", "content": "hola"}])).text, "Hola")
        self.assertIn("La gráfica falló", self.backend.take_notice())
        self.assertEqual(self.backend.take_notice(), "")
        self.assertIn("ggml_vulkan", self.backend.log_path.read_text(encoding="utf-8"))

    def test_cpu_retry_is_also_protected(self):
        self.profile = machine(32, 0.4, card(8, 7.6))
        with self.assertRaises(e.OutOfMemoryInferenceError):
            self.backend.load(self.model())
        self.assertFalse((self.root / "eventos.txt").exists())

    def test_cancelling_does_not_start_the_cpu_retry(self):
        token = CancellationToken()
        token.cancel()
        with self.assertRaises(e.InferenceCancelledError):
            self.backend.load(self.model(), token=token)
        self.assertIsNone(self.backend._supervisor)

    def test_unsafe_and_incomplete_models_never_reach_the_engine(self):
        for name, data, message in (
            ("plantilla.gguf", gguf(base(CVE_PAYLOAD)), "no es segura"), ("roto.gguf", b"GGUF", "dañado"),
            ("m-00001-of-00002.gguf", gguf([*base(), ("split.no", 2, 0), ("split.count", 2, 2)]), "faltan partes"),
        ):
            with self.subTest(name), self.assertRaisesRegex(e.ModelNotLoadedError, message):
                self.backend.load(self.model(name, data))
        self.assertFalse((self.root / "eventos.txt").exists())

    def test_devices_are_reported_by_the_engine(self):
        self.assertEqual(engine_backends([*FAKE, "--fake-devices", "Vulkan0,CUDA1,MTL0,Otro0"]),
                         {"vulkan", "cuda", "metal"})
        self.assertEqual(engine_backends(FAKE), frozenset())
        # Un ejecutable que no conoce la opción sólo usa el procesador.
        self.assertEqual(engine_backends([sys.executable, "-c", "raise SystemExit(1)"]), frozenset())


class LlamaCppFallbackTests(LoadCase):
    def load(self, fails=lambda options: False, **options):
        calls = []

        def llama(**values):
            calls.append(values)
            if fails(values):
                raise ValueError("Failed to create llama_context")
            return object()

        backend = llamacpp.LlamaCppBackend()
        with patch.object(llamacpp, "HAS_LLAMA_CPP", True), patch.object(llamacpp, "Llama", llama, create=True), \
                patch.object(backend, "_engine_backends", return_value=None):
            try:
                backend.load(self.model(), **options)
            finally:
                self.calls = calls
        return backend

    def test_gpu_failure_is_retried_on_the_cpu(self):
        with self.assertLogs(optimizer.logger, "WARNING"):
            backend = self.load(lambda options: options["n_gpu_layers"])
        self.assertEqual([call["n_gpu_layers"] for call in self.calls], [29, 0])
        self.assertIn("La gráfica falló", backend.take_notice())
        window = backend.capabilities().context_window
        self.assertEqual((window.trained, window.loaded), (32768, 8192))

    def test_cpu_failure_is_not_repeated(self):
        with self.assertRaises(ValueError):
            self.load(lambda options: True, n_gpu_layers=0)
        self.assertEqual(len(self.calls), 1)

    def test_blocked_model_is_not_loaded(self):
        self.profile = machine(8, 0.3)
        with self.assertRaisesRegex(e.OutOfMemoryInferenceError, "necesita unos .* GB de memoria y hay 0,3 GB"):
            self.load()
        self.assertEqual(self.calls, [])
