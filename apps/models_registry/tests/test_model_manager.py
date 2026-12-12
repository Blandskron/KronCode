import hashlib
import json
import os
from collections import namedtuple
from functools import partial
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event, Thread
from unittest.mock import patch

import httpx
from django.contrib.auth import get_user_model
from django.test import Client, TestCase, override_settings
from django.urls import reverse

from apps.audit.models import AuditEvent
from apps.core.hardware import CPUInfo, HardwareProfile
from apps.core.paths import LocalPaths
from apps.inference import gateway
from apps.inference.backends.base import EventBackend
from apps.inference.backends.llama_server import LlamaServerAdapter
from apps.inference.backends.openai_compatible import build_payload
from apps.inference.contracts import ChatRequest, EmbeddingRequest, HealthResult, StreamEnd, TextDelta, UsageMetrics
from apps.inference.exceptions import ModelNotLoadedError
from apps.inference.gateway import InferenceGateway, LocalEngine
from apps.inference.tests.provider_contract import KEY, Server
from apps.inference.tests.test_local_gguf_adapters import FAKE
from apps.models_registry import benchmark, manager
from apps.models_registry.hf_client import HubClient, HubError
from apps.models_registry.manager import HubUnavailable, ModelManagerError
from apps.models_registry.models import LocalModel, ModelRoleAssignment, ProviderConfig
from apps.runtime.downloader import DownloadManager

from .test_gguf_inspector import CVE_PAYLOAD, base, gguf


GIB = 2**30
MACHINE = HardwareProfile(
    system="Windows", system_version="11", ram_total=32 * GIB, ram_available=20 * GIB, disk_free=None,
    cpu=CPUInfo(name="CPU", architecture="x86_64", physical_cores=8, logical_cores=16, features=()), gpus=(), probes={})
COMMIT = "a" * 40
PROJECTOR = [("general.architecture", 8, "clip")]


def shard(number, total=2):
    return gguf([*base(), ("split.no", 2, number - 1), ("split.count", 2, total), ("split.tensors.count", 5, total)])


class ManagerCase(TestCase):
    def setUp(self):
        temporary = TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name).resolve()
        paths = LocalPaths(self.root / "data", self.root / "logs")
        self.models, self.external = paths.models, self.root / "LM Studio" / "models"
        self.external.mkdir(parents=True)
        self.models.mkdir(parents=True)
        override = override_settings(
            LOCAL_PATHS=paths, INFERENCE_BACKEND="llama_server", LLM_MODEL_PATH=str(self.models / "model.gguf"))
        override.enable()
        self.addCleanup(override.disable)
        self.engine = LocalEngine()
        for target, name, value in (
            (gateway, "engine", self.engine), (manager.hardware, "profile", lambda refresh=False: MACHINE),
            (manager, "_backends", frozenset), (manager.vault, "get", lambda ref: None),
        ):
            patcher = patch.object(target, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)
        self.user = get_user_model().objects.create_user(username="persona")
        self.other = get_user_model().objects.create_user(username="otra")

    def write(self, folder, name="modelo.gguf", data=None):
        path = folder / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(gguf(base()) if data is None else data)
        return path

    def managed(self, name="modelo.gguf"):
        self.write(self.models, name)
        manager.scan()
        return LocalModel.objects.get(file_path=str(self.models / name))

    def linked(self, name="modelo.gguf"):
        return manager.link(self.user, self.write(self.external, name))[0][0]

    def fails(self, message, operation, *arguments, **options):
        with self.assertRaisesRegex(ModelManagerError, message):
            operation(*arguments, **options)


class CatalogTests(ManagerCase):
    def test_scan_registers_the_real_metadata_of_the_managed_folder(self):
        path = self.write(self.models, "qwen/repo/modelo.gguf")
        self.write(self.models, "qwen/repo/mmproj.gguf", gguf(PROJECTOR))
        self.write(self.models, "roto.gguf", b"nada")
        errors = manager.scan()
        model = LocalModel.objects.get()
        self.assertEqual(
            (model.name, model.file_path, model.file_size, model.architecture, model.parameters, model.quantization,
             model.license, model.context_length, model.status, model.is_external),
            ("Modelo de prueba", str(path), path.stat().st_size, "qwen2", "1.5B", "Q4_K_M", "apache-2.0", 32768, "ok",
             False))
        self.assertEqual(model.capabilities, {"tools": True, "vision": False, "embeddings": False})
        self.assertEqual([error["file"] for error in errors], ["roto.gguf"])

    def test_scan_keeps_the_settings_and_drops_only_missing_files(self):
        model = self.managed()
        manager.set_load_options(self.user, model, n_ctx=4096)
        manager.scan()
        self.assertEqual(LocalModel.objects.get().load_options, {"n_ctx": 4096})
        # Un archivo que de momento no se puede leer no pierde sus ajustes.
        Path(model.file_path).write_bytes(b"a medias")
        self.assertEqual(len(manager.scan()), 1)
        self.assertEqual(LocalModel.objects.get().load_options, {"n_ctx": 4096})
        Path(model.file_path).unlink()
        self.assertEqual(manager.scan(), [])
        self.assertFalse(LocalModel.objects.exists())

    def test_a_split_model_is_one_entry_and_reports_missing_parts(self):
        self.write(self.external, "g-00001-of-00002.gguf", shard(1))
        (model,), errors = manager.link(self.user, self.external)
        self.assertEqual((model.status, model.file_count, errors), ("incomplete", 1, []))
        self.fails("faltan partes", manager.load, self.user, model)
        second = self.write(self.external, "g-00002-of-00002.gguf", shard(2))
        (model,), _ = manager.link(self.user, second)
        self.assertEqual((model.status, model.file_count, Path(model.file_path).name),
                         ("ok", 2, "g-00001-of-00002.gguf"))
        self.assertEqual(LocalModel.objects.count(), 1)

    def test_an_external_folder_is_linked_without_copying_and_only_for_its_owner(self):
        self.write(self.external, "a/uno.gguf")
        self.write(self.external, "b/dos.gguf", gguf(base(CVE_PAYLOAD)))
        self.write(self.external, ".oculta/tres.gguf")
        models, errors = manager.link(self.user, str(self.external))
        self.assertEqual([(Path(model.file_path).name, model.status) for model in models],
                         [("uno.gguf", "ok"), ("dos.gguf", "unsafe_template")])
        self.assertEqual((errors, list(self.models.iterdir())), ([], []))
        self.assertTrue(all(model.is_external for model in models))
        manager.scan()
        self.assertEqual(len(manager.catalog(self.user)), 2)
        self.assertEqual(manager.catalog(self.other), [])
        for operation in (manager.load, manager.remove, manager.measure, manager.set_load_options):
            self.fails("no existe", operation, self.other, models[0])
        self.fails("no existe", manager.assign, self.other, "chat", models[0])
        # La misma carpeta puede enlazarla otra cuenta.
        self.assertEqual(len(manager.link(self.other, self.external)[0]), 2)

    def test_invalid_external_paths_are_rejected(self):
        inside = self.write(self.models, "propio.gguf")
        empty = self.root / "vacia"
        empty.mkdir()
        for path, message in (
            ("modelo.gguf", "ruta completa"), (self.root / "no-existe" / "m.gguf", "No se puede usar"),
            (inside, "KronCode"), (self.models, "KronCode"), (self.root, "KronCode"), (empty, "No hay modelos"),
            (self.write(self.external, "notas.txt", b"x"), "extensión"),
            (self.write(self.external, "falso.gguf", b"x"), "."),
            (self.write(self.external, "vision.gguf", gguf(PROJECTOR)), "proyector"),
            (Path.home() / ".ssh" / "m.gguf", "No se puede usar"),
        ):
            with self.subTest(path=str(path)):
                self.fails(message, manager.link, self.user, path)
        self.assertFalse(LocalModel.objects.exists())

    def test_catalog_describes_each_model_for_this_machine(self):
        model = self.managed()
        manager.set_load_options(self.user, model, n_ctx=8192)
        manager.assign(self.user, "fast", model)
        (entry,) = manager.catalog(self.user)
        self.assertEqual((entry["plan"]["rating"], entry["plan"]["n_ctx"], entry["plan"]["blocked"]),
                         ("cpu", 8192, False))
        self.assertEqual((entry["roles"], entry["is_loaded"], entry["is_available"]), (["fast"], False, True))
        self.assertEqual(manager.catalog(self.other)[0]["roles"], [])
        # La ruta completa puede contener el nombre de la persona.
        self.assertNotIn(str(self.root), json.dumps(entry, default=str))
        Path(model.file_path).unlink()
        self.assertFalse(manager.catalog(self.user)[0]["is_available"])


class RemoveTests(ManagerCase):
    def test_an_external_model_is_only_unlinked_by_default(self):
        model = self.linked()
        manager.remove(self.user, model)
        self.assertTrue((self.external / "modelo.gguf").is_file())
        self.assertFalse(LocalModel.objects.exists())

    def test_deleting_external_files_needs_the_name_of_the_file(self):
        self.write(self.external, "g-00002-of-00002.gguf", shard(2))
        neighbour = self.write(self.external, "otro.gguf")
        (model,), _ = manager.link(self.user, self.write(self.external, "g-00001-of-00002.gguf", shard(1)))
        for confirmation in ("", "sí", "G-00001-OF-00002.gguf"):
            self.fails("escribe su nombre", manager.remove, self.user, model, delete_files=True,
                       confirmation=confirmation)
        self.assertEqual(len(list(self.external.iterdir())), 3)
        manager.remove(self.user, model, delete_files=True, confirmation="g-00001-of-00002.gguf")
        self.assertEqual(list(self.external.iterdir()), [neighbour])
        self.assertIn("(2)", AuditEvent.objects.get().description)

    def test_a_managed_model_is_deleted_only_on_request_and_if_nobody_uses_it(self):
        model = self.managed()
        self.fails("borra sus archivos", manager.remove, self.user, model)
        manager.assign(self.user, "agent", model)
        self.fails("asignado a", manager.remove, self.user, model, delete_files=True)
        self.fails("Otra cuenta", manager.remove, self.other, model, delete_files=True)
        self.assertTrue(Path(model.file_path).is_file())
        ModelRoleAssignment.objects.all().delete()
        manager.remove(self.user, model, delete_files=True)
        self.assertFalse(Path(model.file_path).exists())
        self.assertFalse(LocalModel.objects.exists())

    def test_a_record_pointing_outside_the_managed_folder_never_deletes_files(self):
        path = self.write(self.external)
        model = LocalModel.objects.create(name="x", file_path=str(path))
        self.fails("No se pueden borrar", manager.remove, self.user, model, delete_files=True)
        self.assertTrue(path.is_file())

    def test_links_are_never_deleted(self):
        target = self.write(self.external, "real.gguf")
        link = self.external / "enlace.gguf"
        try:
            os.symlink(target, link)
        except OSError:
            self.skipTest("El sistema no permite crear enlaces simbólicos.")
        model = LocalModel.objects.create(user=self.user, name="x", file_path=str(link))
        self.fails("no enlaces", manager.remove, self.user, model, delete_files=True, confirmation=link.name)
        self.assertTrue(target.is_file() and link.is_symlink())


class LoadTests(ManagerCase):
    """Con un proceso real que imita a llama-server."""

    def setUp(self):
        super().setUp()
        patcher = patch.object(
            gateway.registry, "get_backend", return_value=type("Fake", (LlamaServerAdapter,), {
                "__init__": lambda backend: LlamaServerAdapter.__init__(backend, command=FAKE, load_timeout=30)}))
        patcher.start()
        self.addCleanup(patcher.stop)
        self.addCleanup(self.engine.unload)

    def arguments(self, folder):
        return json.loads((folder / "argumentos.json").read_text(encoding="utf-8"))

    def loaded(self):
        return [entry["file_name"] for entry in manager.catalog(self.user) if entry["is_loaded"]]

    def test_hot_swap_replaces_the_loaded_model_and_frees_memory(self):
        first, second = self.managed("a.gguf"), self.linked("b.gguf")
        manager.load(self.user, first)
        pid = self.engine._backend._supervisor.status("llama-server").pid
        self.assertEqual(self.loaded(), ["a.gguf"])
        manager.load(self.user, second)
        self.assertEqual(self.loaded(), ["b.gguf"])
        self.assertNotEqual(self.engine._backend._supervisor.status("llama-server").pid, pid)
        manager.release()
        self.assertEqual((self.loaded(), self.engine.loaded_path), ([], None))

    def test_the_gateway_uses_the_assigned_model_with_its_saved_options(self):
        model = self.linked()
        manager.set_load_options(self.user, model, n_ctx=1024, n_gpu_layers=0)
        manager.assign(self.user, "chat", model)
        request = ChatRequest(messages=[{"role": "user", "content": "hola"}])
        self.assertEqual(InferenceGateway(self.user).chat(request).text, "Hola")
        arguments = self.arguments(self.external)
        self.assertEqual(arguments[arguments.index("--ctx-size") + 1], "1024")
        self.assertNotIn("--embeddings", arguments)
        # Cambiar los ajustes se aplica en la siguiente petición, sin reiniciar KronCode.
        manager.set_load_options(self.user, model, n_ctx=2048)
        self.assertEqual(InferenceGateway(self.user).chat(request).text, "Hola")
        arguments = self.arguments(self.external)
        self.assertEqual(arguments[arguments.index("--ctx-size") + 1], "2048")
        manager.assign(self.user, "embeddings", model)
        self.assertEqual(InferenceGateway(self.user).embed(EmbeddingRequest(texts=["a"])).dimension, 2)
        self.assertIn("--embeddings", self.arguments(self.external))

    def test_a_busy_model_is_not_released_or_deleted(self):
        model = self.managed()
        manager.load(self.user, model)
        entered, leave = Event(), Event()

        def use():
            with self.engine.lease("llama_server", model.file_path):
                entered.set()
                leave.wait(20)

        thread = Thread(target=use)
        thread.start()
        self.addCleanup(thread.join, 20)
        self.addCleanup(leave.set)
        self.assertTrue(entered.wait(20))
        with patch.object(manager, "BUSY_TIMEOUT", 0.05):
            self.fails("está respondiendo", manager.release)
            self.fails("está respondiendo", manager.remove, self.user, model, delete_files=True)
        self.assertTrue(Path(model.file_path).is_file())
        leave.set()
        thread.join(20)
        manager.remove(self.user, model, delete_files=True)
        self.assertIsNone(self.engine.loaded_path)

    def test_a_failed_load_explains_why(self):
        self.fails("memoria", manager.load, self.user, self.managed("oom.gguf"))
        model = self.managed("borrado.gguf")
        Path(model.file_path).unlink()
        self.fails("ya no está", manager.load, self.user, model)

    def test_the_measurement_is_stored(self):
        model = self.managed()
        result = manager.measure(self.user, model)
        self.assertEqual((result["tokens_per_second"], result["seed"], result["engine"]), (42.5, 42, "llama_server"))
        self.assertGreaterEqual(result["ttft_ms"], 0)
        model.refresh_from_db()
        self.assertEqual(model.last_benchmark, result)


class AssignmentTests(ManagerCase):
    def test_each_role_has_its_own_model(self):
        chat, fast = self.managed("chat.gguf"), self.linked("fast.gguf")
        manager.assign(self.user, "chat", chat)
        manager.assign(self.user, "fast", fast)
        router = InferenceGateway(self.user)
        self.assertEqual([router.route(role).model for role in ("chat", "fast")], [chat.file_path, fast.file_path])
        self.assertEqual(ProviderConfig.objects.filter(user=self.user).count(), 1)
        with self.assertRaises(ValueError):
            manager.assign(self.user, "inventada", chat)

    def test_assigning_does_not_reuse_a_disabled_provider_or_its_name(self):
        ProviderConfig.objects.create(user=self.user, kind="llama_server", name="llama-server", is_enabled=False)
        name = ProviderConfig.Kind.LLAMA_SERVER.label
        ProviderConfig.objects.update(name=name)
        self.assertEqual(manager.assign(self.user, "chat", self.managed()).provider.name, f"{name} 2")

    def test_load_options_are_validated(self):
        model = self.managed()
        for options in ({"n_ctx": 10}, {"n_ctx": 2**21}, {"n_ctx": "4096"}, {"n_ctx": True}, {"n_gpu_layers": -1}):
            with self.subTest(options=options):
                self.fails("debe estar entre", manager.set_load_options, self.user, model, **options)
        manager.set_load_options(self.user, model, n_gpu_layers=0)
        self.assertEqual(LocalModel.objects.get().load_options, {"n_gpu_layers": 0})
        manager.set_load_options(self.user, model)
        self.assertEqual(LocalModel.objects.get().load_options, {})

    def test_the_chat_selector_offers_the_catalog_without_paths(self):
        client = Client(headers={"host": "localhost", "origin": "http://localhost"})
        client.force_login(self.user)
        mine, url = self.linked("mio.gguf"), reverse("chat_models")
        foreign = manager.link(self.other, self.write(self.external, "ajeno.gguf"))[0][0]

        def choose(model):
            return client.post(url, {"source": "catalog", "model": model}, content_type="application/json")

        with patch("apps.models_registry.selection._served_models", return_value=[]):
            listed = client.get(url)
            self.assertEqual([(item["source"], item["model"], item["label"]) for item in listed.json()["models"]],
                             [("default", "", "model"), ("catalog", str(mine.pk), "mio")])
            self.assertEqual(choose(str(mine.pk)).json()["current"]["model"], "mio")
            # El modelo en uso no se repite.
            self.assertEqual(len(client.get(url).json()["models"]), 2)
        self.assertNotIn(str(self.external), listed.content.decode())
        for model in (str(foreign.pk), "999", "x", "-1"):
            self.assertEqual(choose(model).status_code, 400)
        self.assertEqual(ModelRoleAssignment.objects.get().model, mine.file_path)


class _Scripted(EventBackend):
    def __init__(self, events):
        super().__init__()
        self.scripted, self.requests = events, []

    def load(self, *_, **__):
        pass

    unload = load

    def health(self):
        return HealthResult(status="ok")

    def _events(self, request, token):
        self.requests.append(request)
        yield from self.scripted


class BenchmarkTests(TestCase):
    def test_the_request_is_always_the_same(self):
        backend = _Scripted([TextDelta(delta="a"), UsageMetrics(prompt_tokens=30, completion_tokens=128),
                             StreamEnd(finish_reason="length")])
        result = benchmark.run(backend)
        _, request = backend.requests
        self.assertEqual((request.seed, request.max_tokens, request.temperature), (42, 128, 0))
        self.assertEqual((result["prompt_tokens"], result["completion_tokens"]), (30, 128))
        benchmark.run(backend)
        self.assertEqual(backend.requests[3], request)
        self.assertEqual(build_payload(request, "m")["seed"], 42)
        self.assertNotIn("seed", build_payload(request.model_copy(update={"seed": None}), "m"))

    def test_a_silent_model_is_an_error(self):
        with self.assertRaisesRegex(benchmark.BenchmarkError, "ninguna respuesta"):
            benchmark.run(_Scripted([StreamEnd(finish_reason="stop")]))


def sibling(path, content=b"", size=None):
    return {"rfilename": path, "lfs": {"sha256": hashlib.sha256(content).hexdigest(), "size": size or len(content)}}


def repository(*files, **extra):
    return {"id": "Qwen/Repo-GGUF", "sha": COMMIT, "gated": False, "downloads": 10, "likes": 2,
            "tags": ["gguf", "license:mit"], "cardData": {"license": "apache-2.0"},
            "gguf": {"architecture": "qwen2", "context_length": 32768}, "siblings": list(files), **extra}


class HubTests(ManagerCase):
    def test_search_lists_repositories_and_ignores_invalid_ones(self):
        server = Server(httpx.Response(200, json=[
            {"id": "Qwen/A-GGUF", "downloads": 9, "likes": 1, "tags": ["gguf", "license:mit"], "gated": "manual"},
            {"id": "../../etc"}, {"id": None}, "x"]))
        (found,) = manager.search_hub(self.user, " qwen coder&limit=9 ", transport=server.transport())
        self.assertEqual((found.id, found.downloads, found.license, found.gated), ("Qwen/A-GGUF", 9, "mit", True))
        request = server.requests[0]
        self.assertEqual((request.url.host, request.url.params["search"], request.url.params["filter"]),
                         ("huggingface.co", "qwen coder&limit=9", "gguf"))
        self.assertNotIn("authorization", request.headers)

    def test_files_are_grouped_by_quantization(self):
        server = Server(repository(
            sibling("m-q8_0-00002-of-00002.gguf", size=5), sibling("m-q8_0-00001-of-00002.gguf", size=5),
            sibling("m-Q4_K_M-00001-of-00002.gguf", size=2), sibling("m-Q4_K_M-00002-of-00002.gguf", size=2),
            sibling("m-Q4_K_M.gguf", size=4), sibling("UD/m-UD-IQ2_XXS.gguf", size=2),
            sibling("m-fp16-00001-of-00003.gguf", size=50), sibling("mmproj-m-f16.gguf", size=1),
            {"rfilename": "README.md", "size": 3}, {"rfilename": "sin-hash.gguf", "size": 3}, None,
            {"rfilename": "mal.gguf", "lfs": {"sha256": "zz", "size": 3}}))
        model, plans = manager.hub_model(self.user, "Qwen/Repo-GGUF", transport=server.transport())
        self.assertEqual(
            [(variant.name, variant.quantization, variant.size, len(variant.files), variant.complete)
             for variant in model.variants],
            [("UD/m-UD-IQ2_XXS", "UD-IQ2_XXS", 2, 1, True), ("m-Q4_K_M", "Q4_K_M", 4, 1, True),
             ("m-q8_0", "Q8_0", 10, 2, True), ("m-fp16", "FP16", 50, 1, False)])
        self.assertEqual((model.repository.license, model.context_length), ("apache-2.0", 32768))
        self.assertEqual(model.variants[2].files[0].url,
                         f"https://huggingface.co/Qwen/Repo-GGUF/resolve/{COMMIT}/m-q8_0-00001-of-00002.gguf")
        self.assertEqual(plans["m-Q4_K_M"]["rating"], "cpu")

    def test_errors_are_explained_and_the_token_never_leaks(self):
        for response, kind, message in (
            (httpx.Response(401, json={"error": "Invalid username or password."}), ModelManagerError, "no existe"),
            (httpx.Response(429), ModelManagerError, "limitó"), (httpx.ConnectError("x"), HubUnavailable, "importar"),
            (httpx.Response(200, json=[]), ModelManagerError, "."), (repository(sha="main"), ModelManagerError, "leer"),
            (httpx.Response(400, json={"error": f"mal {KEY}"}), ModelManagerError, "."),
            (httpx.Response(302, headers={"location": "https://otro.example"}), ModelManagerError, "."),
        ):
            server = Server(response)
            with self.subTest(message=message), patch.object(manager.vault, "get", return_value=KEY):
                with self.assertRaisesRegex(kind, message) as caught:
                    manager.hub_model(self.user, "Qwen/Repo-GGUF", transport=server.transport())
                self.assertNotIn(KEY, str(caught.exception))
                self.assertEqual(server.requests[0].headers["authorization"], f"Bearer {KEY}")
        for name in ("", "repo", "a/../b", "a/b/c", "a/b?x=1", "á/b", "a..b/c"):
            with self.subTest(name=name), self.assertRaisesRegex(HubError, "no es válido"):
                HubClient(transport=Server().transport()).model(name)

    def test_the_token_is_stored_in_the_keyring_per_account(self):
        stored = {}
        with patch.object(manager.vault, "store", lambda secret, ref: stored.update({ref: secret})), \
                patch.object(manager.vault, "delete", lambda ref: stored.pop(ref, None)):
            manager.set_hub_token(self.user, "hf_12345678")
            self.assertEqual(stored, {f"huggingface-{self.user.pk}": "hf_12345678"})
            manager.set_hub_token(self.user, " ")
            self.assertEqual(stored, {})
        with patch.object(manager.vault, "store", side_effect=ValueError("La clave no tiene un formato válido.")):
            self.fails("formato", manager.set_hub_token, self.user, "x")


class DownloadTests(ManagerCase):
    """La descarga real se sustituye por una que entrega el archivo en el acto."""

    def setUp(self):
        super().setUp()
        self.files = {"g-Q4_K_M-00001-of-00002.gguf": shard(1), "g-Q4_K_M-00002-of-00002.gguf": shard(2)}
        self.downloads = DownloadManager(threaded=False)
        self.fetched = []
        patcher = patch.object(manager, "downloads", self.downloads)
        patcher.start()
        self.addCleanup(patcher.stop)

        def fetch(_manager, task, *_):
            from apps.runtime import downloader

            name = Path(task.file_name).name
            self.fetched.append((name, task.url, task.total_bytes))
            target = self.write(self.models, task.file_name, self.files[name])
            downloader._register(task, target)
            downloader._save(task, status="completed")

        patcher = patch.object(DownloadManager, "_launch", fetch)
        patcher.start()
        self.addCleanup(patcher.stop)

    def start(self, variant="g-Q4_K_M", **extra):
        listed = [sibling(name, content) for name, content in self.files.items()]
        return manager.download(
            self.user, "Qwen/Repo-GGUF", variant, transport=Server(repository(*listed, **extra)).transport())

    def test_a_split_model_is_downloaded_whole_and_registered(self):
        self.assertEqual(len(self.start()), 2)
        model = LocalModel.objects.get()
        self.assertEqual((model.status, model.source, model.file_count, model.is_external),
                         ("ok", "Qwen/Repo-GGUF", 2, False))
        self.assertEqual(model.file_hashes, {
            name: hashlib.sha256(content).hexdigest() for name, content in self.files.items()})
        self.assertIn(COMMIT, self.fetched[0][1])
        self.fails("ya está descargado", self.start)
        # Si se pierde una parte, sólo se vuelve a descargar esa.
        (self.models / "Qwen/Repo-GGUF/g-Q4_K_M-00002-of-00002.gguf").unlink()
        self.fetched.clear()
        self.start()
        self.assertEqual([name for name, *_ in self.fetched], ["g-Q4_K_M-00002-of-00002.gguf"])
        self.assertEqual(LocalModel.objects.get().status, "ok")

    def test_parts_can_finish_in_any_order(self):
        from apps.models_registry.manager import register_download

        for name in reversed(self.files):
            register_download(self.write(self.models, name, self.files[name]), sha256=name)
        model = LocalModel.objects.get()
        self.assertEqual((model.status, Path(model.file_path).name, len(model.file_hashes)),
                         ("ok", "g-Q4_K_M-00001-of-00002.gguf", 2))

    def test_downloads_that_cannot_work_are_not_started(self):
        usage = namedtuple("Usage", "total used free")
        self.fails("no tiene esa versión", self.start, "otra")
        self.fails("licencia", partial(self.start, gated="manual"))
        with patch.object(manager.shutil, "disk_usage", return_value=usage(10, 9, 1)):
            self.fails("espacio", self.start)
        self.files.popitem()
        self.fails("faltan partes", self.start)
        self.assertEqual(self.fetched, [])


class ProviderCheckTests(ManagerCase):
    def check(self, kind, *responses, key=KEY, **fields):
        server = Server(*responses)
        provider = ProviderConfig(user=self.user, kind=kind, name=kind, **fields)
        build = gateway.build_client

        def build_with_transport(*arguments):
            client = build(*arguments)
            client.transport, client.credential = server.transport(), lambda: key
            return client

        with patch.object(gateway, "build_client", build_with_transport):
            return manager.check_provider(provider), server

    def test_a_valid_key_lists_the_models(self):
        for kind, body in (
            ("openai", {"data": [{"id": "m"}]}), ("anthropic", {"data": [{"id": "m"}]}),
            ("gemini", {"models": [{"name": "models/m"}]}), ("ollama", {"data": [{"id": "m"}]}),
        ):
            with self.subTest(kind=kind):
                result, server = self.check(kind, body)
                self.assertEqual((result["ok"], result["models"]), (True, ["m"]))
                # Comprobar no envía contenido ni consume tokens.
                self.assertEqual([request.method for request in server.requests], ["GET"])

    def test_failures_are_explained_without_the_key(self):
        for response, message in (
            (httpx.Response(401, json={"error": {"message": f"Incorrect API key provided: {KEY}"}}), "."),
            (httpx.ConnectError("x"), "."),
        ):
            result, _ = self.check("openai", response)
            self.assertFalse(result["ok"])
            self.assertRegex(result["message"], message)
            self.assertNotIn(KEY, result["message"])
        result, server = self.check("openai", key=None)
        self.assertEqual((result["ok"], server.requests), (False, []))

    def test_openrouter_checks_the_key_because_its_model_list_is_public(self):
        result, server = self.check("openrouter", {"data": {}}, {"data": [{"id": "m"}]})
        self.assertTrue(result["ok"])
        self.assertEqual([request.url.path for request in server.requests], ["/api/v1/key", "/api/v1/models"])
        self.assertFalse(self.check("openrouter", httpx.Response(401))[0]["ok"])

    def test_azure_is_not_declared_valid(self):
        result, server = self.check("azure", base_url="https://x.openai.azure.com")
        self.assertIsNone(result["ok"])
        self.assertEqual(server.requests, [])

    def test_local_engines_report_if_they_are_installed(self):
        for found, expected in ((None, False), (Path("llama-server"), True)):
            with patch.object(manager, "find_llama_server", return_value=found):
                self.assertIs(self.check("llama_server")[0]["ok"], expected)


class EngineTests(TestCase):
    def test_an_empty_engine_has_no_loaded_model(self):
        engine = LocalEngine()
        self.assertIsNone(engine.loaded_path)
        self.assertTrue(engine.unload(timeout=0))
        with self.assertRaises(ModelNotLoadedError), engine.lease("llama_server", "no-existe.gguf"):
            pass
