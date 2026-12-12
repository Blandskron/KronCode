import json
from pathlib import Path
from unittest.mock import patch

import httpx
from django.test import Client
from django.urls import reverse

from apps.accounts.vault import VaultError
from apps.core.hardware import GPUInfo
from apps.inference import gateway
from apps.inference.tests.provider_contract import KEY, Server
from apps.models_registry import manager
from apps.models_registry.forms import RoleForm
from apps.models_registry.hf_client import HubClient
from apps.models_registry.models import LocalModel, ModelRoleAssignment, ProviderConfig
from apps.runtime.models import DownloadTask

from .test_model_manager import GIB, MACHINE, ManagerCase, repository, sibling


class ViewCase(ManagerCase):
    def setUp(self):
        super().setUp()
        self.client = self.sign_in(self.user)
        # Llavero en memoria: las pruebas nunca tocan el del sistema.
        self.keys = {}

        def store(secret, ref=None):
            ref = ref or f"ref-{len(self.keys)}"
            self.keys[ref] = secret
            return ref

        for name, value in (("store", store), ("get", self.keys.get), ("delete", lambda ref: self.keys.pop(ref, None))):
            patcher = patch.object(manager.vault, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)

    def sign_in(self, user, **options):
        client = Client(headers={"host": "localhost", "origin": "http://localhost"}, **options)
        client.force_login(user)
        return client

    def post(self, name, data=None, *arguments, client=None):
        return (client or self.client).post(reverse(name, args=arguments), data or {}, follow=True)

    def provider(self, user=None, kind="openai", **fields):
        provider = ProviderConfig(user=user or self.user, kind=kind, **{"name": "Mi OpenAI", **fields})
        return manager.save_provider(provider, KEY if kind == "openai" else "")


class AccessTests(ViewCase):
    def test_every_page_needs_a_session_and_every_action_a_post(self):
        model, provider = self.managed(), self.provider()
        pages = [("model_list",), ("model_explore",), ("model_roles",), ("model_providers",), ("model_provider_new",),
                 ("model_detail", model.pk), ("model_provider", provider.pk)]
        actions = [("model_scan",), ("model_link",), ("model_release",), ("model_load", model.pk),
                   ("model_measure", model.pk), ("model_remove", model.pk), ("model_download",), ("model_hub_key",),
                   ("model_provider_check", provider.pk), ("model_provider_forget_key", provider.pk),
                   ("model_provider_remove", provider.pk)]
        strict = self.sign_in(self.user, enforce_csrf_checks=True)
        for name, *arguments in pages + actions:
            url = reverse(name, args=arguments)
            with self.subTest(name=name):
                self.assertEqual(Client(headers={"host": "localhost"}).get(url).status_code, 302)
                self.assertEqual(self.client.get(url).status_code, 200 if (name, *arguments) in pages else 405)
        for name, *arguments in [*actions, *pages[2:3], *pages[4:]]:
            with self.subTest(csrf=name):
                self.assertEqual(strict.post(reverse(name, args=arguments)).status_code, 403)

    def test_another_account_cannot_see_or_use_anything(self):
        model, provider = self.linked(), self.provider()
        task = DownloadTask.objects.create(
            user=self.user, url="https://huggingface.co/a", file_name="privado.gguf", sha256="a" * 64, status="paused")
        stranger = self.sign_in(self.other)
        for name, *arguments in (
            ("model_detail", model.pk), ("model_load", model.pk), ("model_measure", model.pk), ("model_remove", model.pk),
            ("model_provider", provider.pk), ("model_provider_check", provider.pk),
            ("model_provider_forget_key", provider.pk), ("model_provider_remove", provider.pk),
            ("model_download_action", task.pk, "cancel"),
        ):
            with self.subTest(name=name):
                self.assertEqual(stranger.post(reverse(name, args=arguments)).status_code, 404)
        for name in ("model_list", "model_explore", "model_roles", "model_providers"):
            content = stranger.get(reverse(name)).content.decode()
            for secret in (model.name, provider.name, "privado.gguf"):
                self.assertNotIn(secret, content)
        self.assertEqual(self.keys, {provider.keyring_ref: KEY})

    def test_the_name_of_a_model_loaded_by_another_account_is_not_shown(self):
        model = self.linked("secreto.gguf")
        with patch.object(gateway.LocalEngine, "loaded_path", model.file_path):
            self.assertContains(self.client.get(reverse("model_list")), "En memoria")
            response = self.sign_in(self.other).get(reverse("model_list"))
        self.assertContains(response, "De otra cuenta")
        self.assertNotContains(response, "secreto")


class ModelPagesTests(ViewCase):
    def test_the_first_visit_finds_the_models_of_the_folder(self):
        self.assertContains(self.client.get(reverse("model_list")), "Todavía no hay modelos")
        path = self.write(self.models)
        response = self.client.get(reverse("model_list"))
        for text in ("Modelo de prueba", "Q4_K_M", "apache-2.0", "Sólo procesador"):
            self.assertContains(response, text)
        # La ruta completa puede contener el nombre de la persona.
        self.assertNotContains(response, str(path.parent))

    def test_the_hardware_panel_shows_each_memory(self):
        gpus = (GPUInfo(name="RTX", vendor="nvidia", backends=("cuda",), memory_total=8 * GIB, memory_free=6 * GIB),
                GPUInfo(name="Sin datos", vendor="amd", backends=("vulkan",), memory_total=4 * GIB))
        with patch.object(manager.hardware, "profile", lambda refresh=False: MACHINE.model_copy(update={"gpus": gpus})):
            response = self.client.get(reverse("model_list"))
        self.assertEqual([(row["key"], row["percent"]) for row in response.context["memory"]],
                         [("ram", 38), ("gpu-0", 25), ("gpu-1", 0)])
        self.assertContains(response, "data-hardware-meter", count=2)

    def test_a_model_is_linked_or_the_error_stays_in_the_dialog(self):
        response = self.post("model_link", {"path": "relativa.gguf"})
        self.assertContains(response, "data-reopen-dialog")
        self.assertContains(response, 'id="id_path_error"')
        response = self.post("model_link", {"path": str(self.write(self.external))})
        self.assertContains(response, "Modelos enlazados: 1.")
        self.assertTrue(LocalModel.objects.get(user=self.user).is_external)

    def test_load_options_are_saved_and_checked(self):
        model = self.managed()
        response = self.post("model_detail", {"n_ctx": "4096", "n_gpu_layers": ""}, model.pk)
        self.assertContains(response, "Ajustes guardados")
        self.assertContains(response, 'value="4096"')
        self.assertEqual(LocalModel.objects.get().load_options, {"n_ctx": 4096})
        self.assertContains(self.post("model_detail", {"n_ctx": "1"}, model.pk), 'id="id_n_ctx_error"')
        self.assertEqual(LocalModel.objects.get().load_options, {"n_ctx": 4096})

    def test_a_model_that_does_not_fit_is_announced(self):
        model = self.managed()
        LocalModel.objects.update(file_size=90 * GIB)
        self.assertContains(self.client.get(reverse("model_list")), "Supera la memoria libre")
        self.assertContains(self.client.get(reverse("model_detail", args=[model.pk])), "KronCode no lo cargará")

    def test_load_and_measure_report_the_result(self):
        model = self.managed()
        with patch.object(manager, "load", return_value="Queda poca memoria."):
            response = self.post("model_load", {}, model.pk)
        self.assertEqual([item.level_tag for item in response.context["messages"]], ["warning", "success"])
        with patch.object(manager, "load", side_effect=manager.ModelManagerError("No cabe.")):
            self.assertContains(self.post("model_load", {}, model.pk), "No cabe.")
        result = {"tokens_per_second": 42.5, "ttft_ms": 120.0, "n_ctx": 4096, "measured_at": "2026-12-12T10:00:00+00:00"}
        LocalModel.objects.update(last_benchmark=result)
        self.assertContains(self.client.get(reverse("model_detail", args=[model.pk])), "42,5 tokens por segundo")

    def test_files_are_only_deleted_when_asked(self):
        model = self.linked()
        url = reverse("model_detail", args=[model.pk])
        wrong = self.client.post(reverse("model_remove", args=[model.pk]), {"delete_files": "true", "confirmation": "no"})
        self.assertRedirects(wrong, url)
        self.assertTrue(Path(model.file_path).is_file())
        self.post("model_remove", {}, model.pk)
        self.assertTrue(Path(model.file_path).is_file())
        self.assertFalse(LocalModel.objects.exists())
        model = self.linked()
        self.post("model_remove", {"delete_files": "true", "confirmation": Path(model.file_path).name}, model.pk)
        self.assertFalse(Path(model.file_path).exists())


class ExploreTests(ViewCase):
    def explore(self, server, **query):
        with patch.object(manager, "HubClient", lambda token="", transport=None: HubClient(token, server.transport())):
            return self.client.get(reverse("model_explore"), query)

    def test_nothing_is_requested_until_the_person_searches(self):
        server = Server()
        self.assertContains(self.explore(server), "sólo se conecta a Hugging Face cuando buscas")
        self.assertEqual(server.requests, [])

    def test_results_lead_to_the_versions_of_a_repository(self):
        response = self.explore(Server([{"id": "Qwen/A-GGUF", "downloads": 9, "tags": [], "gated": "manual"}]), q="a&b")
        self.assertContains(response, "?q=a%26b&amp;repo=Qwen%2FA-GGUF")
        self.assertContains(response, "Requiere aceptar licencia")
        response = self.explore(Server(repository(
            sibling("m-Q4_K_M.gguf", size=4 * GIB), sibling("m-q8_0.gguf", size=90 * GIB),
            sibling("m-fp16-00001-of-00002.gguf", size=5))), repo="Qwen/Repo-GGUF")
        for text in ("Q4_K_M", "Sólo procesador", "Supera la memoria libre", "Faltan partes", "Descargar de todos modos"):
            self.assertContains(response, text)

    def test_without_connection_it_offers_the_local_files(self):
        response = self.explore(Server(httpx.ConnectError("x")), q="qwen")
        self.assertContains(response, "Sin conexión con Hugging Face")
        self.assertContains(response, 'data-dialog-open="link-model-dialog"')
        self.assertContains(self.explore(Server(), repo="../etc"), "no es válido")

    def test_downloads_are_started_and_controlled(self):
        with patch.object(manager, "download") as download:
            self.assertContains(self.post("model_download", {"repo": "a/b", "variant": "v"}), "Descarga iniciada")
        download.assert_called_once_with(self.user, "a/b", "v")
        with patch.object(manager, "download", side_effect=manager.ModelManagerError("Falta espacio.")):
            failed = self.client.post(reverse("model_download"), {"repo": "a/b", "variant": "v"})
        self.assertEqual(failed.url, reverse("model_explore") + "?repo=a%2Fb")
        task = DownloadTask.objects.create(
            user=self.user, url="https://huggingface.co/a", file_name="a/m.gguf", sha256="a" * 64, status="paused",
            total_bytes=2 * GIB, downloaded_bytes=GIB)
        response = self.client.get(reverse("model_explore"))
        self.assertContains(response, f'max="{2 * GIB}" value="{GIB}"')
        self.assertContains(response, 'data-download-action="pause" data-busy hidden')
        self.post("model_download_action", {}, task.pk, "cancel")
        task.refresh_from_db()
        self.assertEqual(task.status, "cancelled")
        self.assertNotContains(self.client.get(reverse("model_explore")), "a/m.gguf")


class RoleTests(ViewCase):
    def save(self, role, **values):
        return self.post("model_roles", {"role": role, **{f"{role}-{name}": value for name, value in values.items()}})

    def test_each_task_gets_a_catalog_model_a_provider_or_the_default(self):
        model, provider = self.managed(), self.provider()
        self.save("fast", source=f"catalog:{model.pk}")
        self.save("chat", source=f"remote:{provider.pk}", model=" gpt ", input_price="1.5", output_price="6")
        assigned = {item.role: item for item in ModelRoleAssignment.objects.all()}
        self.assertEqual((assigned["fast"].model, assigned["chat"].provider, assigned["chat"].model,
                          assigned["chat"].output_price), (model.file_path, provider, "gpt", 6))
        response = self.client.get(reverse("model_roles"))
        self.assertContains(response, "Remoto</span>", count=1)
        self.assertEqual([task["form"].initial["source"] for task in response.context["tasks"]],
                         [f"remote:{provider.pk}", "default", f"catalog:{model.pk}", "default"])
        self.save("chat", source="default")
        self.assertEqual([item.role for item in ModelRoleAssignment.objects.all()], ["fast"])

    def test_invalid_choices_change_nothing(self):
        mine, foreign = self.provider(), self.provider(user=self.other, name="Ajeno")
        hidden = manager.link(self.other, self.write(self.external, "ajeno.gguf"))[0][0]
        for values in ({"source": f"remote:{mine.pk}"}, {"source": f"remote:{foreign.pk}", "model": "m"},
                       {"source": f"catalog:{hidden.pk}"}, {"source": "otro"},
                       {"source": f"remote:{mine.pk}", "model": "m", "input_price": "1"}):
            with self.subTest(values=values):
                self.assertContains(self.save("chat", **values), "field__error")
        self.save("inventada", source="default")
        self.assertFalse(ModelRoleAssignment.objects.exists())
        self.fails("no existe", manager.assign_served, self.user, "chat", foreign, "m")

    def test_an_unavailable_assignment_is_kept_until_it_is_changed(self):
        provider = self.provider()
        manager.assign_served(self.user, "chat", provider, "gpt")
        provider.is_enabled = False
        manager.save_provider(provider)
        form = RoleForm("chat", [], [], ModelRoleAssignment.objects.get())
        self.assertEqual(form.initial["source"], "current")
        self.save("chat", source="current")
        self.assertEqual(ModelRoleAssignment.objects.get().model, "gpt")
        self.fails("desactivado", manager.assign_served, self.user, "fast", provider, "gpt")


class ProviderTests(ViewCase):
    def save(self, provider=None, **values):
        data = {"kind": "openai", "name": "Mi OpenAI", "is_enabled": "on", **values}
        return self.post("model_provider" if provider else "model_provider_new", data, *([provider.pk] if provider else []))

    def test_the_key_goes_to_the_keyring_and_is_never_shown_again(self):
        response = self.save(api_key=KEY)
        provider = ProviderConfig.objects.get()
        self.assertEqual(self.keys, {provider.keyring_ref: KEY})
        self.assertNotIn(KEY, json.dumps(list(ProviderConfig.objects.values()), default=str))
        for content in (response, self.client.get(reverse("model_provider", args=[provider.pk])),
                        self.save(provider, name="", api_key=KEY)):
            self.assertNotContains(content, KEY)
            self.assertContains(content, provider.key_hint)

    def test_replacing_editing_and_deleting_the_key(self):
        provider = self.provider()
        first = provider.keyring_ref
        self.save(provider, name="Otro nombre")
        self.assertEqual(self.keys, {first: KEY})
        self.save(provider, api_key="clave-nueva-123456")
        self.assertEqual(list(self.keys.values()), ["clave-nueva-123456"])
        with patch.object(manager.vault, "store", side_effect=VaultError("El llavero no responde.")):
            self.assertContains(self.save(provider, api_key="clave-perdida-12"), "El llavero no responde.")
        self.assertEqual(list(self.keys.values()), ["clave-nueva-123456"])
        self.post("model_provider_forget_key", {}, provider.pk)
        provider.refresh_from_db()
        self.assertEqual((self.keys, provider.keyring_ref, provider.key_hint), ({}, "", ""))

    def test_a_saved_key_is_never_sent_to_another_server(self):
        provider = self.provider()
        for values in ({"base_url": "https://otro.example/v1"}, {"kind": "groq"}):
            with self.subTest(values=values):
                self.assertContains(self.save(provider, **values), "escribe la clave de nuevo")
                provider.refresh_from_db()
                self.assertEqual((provider.kind, provider.base_url), ("openai", ""))
        self.save(provider, base_url="https://otro.example/v1", api_key="clave-del-otro-12")
        self.assertEqual(list(self.keys.values()), ["clave-del-otro-12"])

    def test_invalid_providers_are_rejected(self):
        self.provider()
        for values, message in (
            ({}, "Ya tienes un proveedor"), ({"name": "x", "kind": "azure"}, "necesita una dirección"),
            ({"name": "x", "kind": "llamacpp"}, "field__error"),
            ({"name": "x", "kind": "custom", "base_url": "http://169.254.169.254/"}, "field__error"),
        ):
            with self.subTest(values=values):
                self.assertContains(self.save(**values), message)
        self.assertEqual(ProviderConfig.objects.count(), 1)

    def test_removing_a_provider_frees_its_key_and_tasks(self):
        provider = self.provider()
        manager.assign_served(self.user, "chat", provider, "gpt")
        self.assertContains(self.client.get(reverse("model_provider", args=[provider.pk])), "Lo usan estas tareas: Chat")
        self.post("model_provider_remove", {}, provider.pk)
        self.assertEqual((self.keys, ProviderConfig.objects.count(), ModelRoleAssignment.objects.count()), ({}, 0, 0))

    def test_the_connection_check_works_with_and_without_javascript(self):
        provider = self.provider()
        url = reverse("model_provider_check", args=[provider.pk])
        result = {"ok": False, "message": "La clave no es válida.", "models": [], "elapsed_ms": 1}
        with patch.object(manager, "check_provider", return_value=result):
            self.assertEqual(self.client.post(url, headers={"accept": "application/json"}).json(), result)
            self.assertContains(self.client.post(url, headers={"accept": "text/html"}, follow=True), "La clave no es válida.")

    def test_local_and_remote_providers_are_told_apart(self):
        self.provider()
        self.provider(kind="ollama", name="Ollama")
        self.provider(kind="custom", name="Servidor", base_url="https://modelos.example/v1")
        page = self.client.get(reverse("model_providers"))
        self.assertEqual({entry["item"].name: entry["is_local"] for entry in page.context["providers"]},
                         {"Mi OpenAI": False, "Ollama": True, "Servidor": False})

    def test_the_hugging_face_key_is_masked_and_can_be_deleted(self):
        response = self.post("model_hub_key", {"token": KEY})
        self.assertNotContains(response, KEY)
        self.assertContains(response, "En el llavero")
        self.assertEqual(self.keys, {f"huggingface-{self.user.pk}": KEY})
        self.assertContains(self.post("model_hub_key", {"token": ""}), "field__error")
        self.post("model_hub_key", {"action": "forget"})
        self.assertEqual(self.keys, {})
