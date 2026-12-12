import asyncio
import hashlib
import json
import os
import threading
import time
from collections import namedtuple
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.db import OperationalError
from django.test import AsyncRequestFactory, Client, TestCase, TransactionTestCase, override_settings

from apps.core.paths import LocalPaths
from apps.models_registry.tests.test_gguf_inspector import CVE_PAYLOAD, base, gguf
from apps.runtime import downloader, views
from apps.runtime.downloader import DownloadError, DownloadManager, check_url, resolve_target
from apps.runtime.models import DownloadTask


Usage = namedtuple("Usage", "total used free")
MODEL = gguf(base(), body=3 * 2**20)
HEADERS = {"host": "localhost", "origin": "http://localhost"}


class _Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, *_args):
        pass

    def do_GET(self):
        owner = self.server.owner
        requested = self.headers.get("Range")
        owner.requests.append((self.path, requested, self.headers.get("Authorization"),
                               self.headers.get("Accept-Encoding")))
        if self.path in owner.redirects:
            self.send_response(302)
            self.send_header("Location", owner.redirects[self.path])
            self.send_header("Content-Length", "0")
            self.end_headers()
            return
        if owner.error:
            self.send_response(owner.error)
            self.send_header("Content-Length", "0")
            self.end_headers()
            return
        data, start = owner.content, 0
        if requested and owner.ranges:
            start = int(requested.removeprefix("bytes=").removesuffix("-"))
            self.send_response(206)
            self.send_header("Content-Range", f"bytes {start + owner.shift}-{len(data) - 1}/{len(data)}")
        else:
            self.send_response(200)
        body = data[start:]
        if owner.length:
            self.send_header("Content-Length", str(len(body)))
        else:
            self.close_connection = True
        self.end_headers()
        limit = owner.cut if owner.cut is not None else len(body)
        for position in range(0, min(limit, len(body)), 65536):
            try:
                self.wfile.write(body[position:min(position + 65536, limit)])
            except OSError:
                return
            if owner.on_block:
                owner.on_block(start + position)
        if owner.cut is not None:
            self.wfile.flush()
            self.connection.close()
            self.close_connection = True


class _Server(ThreadingHTTPServer):
    daemon_threads = True

    def handle_error(self, request, client_address):
        pass  # Cortar conexiones es parte de las pruebas.


class DownloadMixin:
    def setUp(self):
        super().setUp()
        temporary = TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        paths = LocalPaths(Path(temporary.name).resolve() / "data", Path(temporary.name).resolve() / "logs")
        override = override_settings(LOCAL_PATHS=paths)
        override.enable()
        self.addCleanup(override.disable)
        self.models = paths.models
        self.content, self.requests, self.redirects = MODEL, [], {}
        self.ranges, self.length, self.shift = True, True, 0
        self.cut = self.error = self.on_block = None
        self.server = _Server(("127.0.0.1", 0), _Handler)
        self.server.owner = self
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)
        self.origin = f"http://127.0.0.1:{self.server.server_port}"
        self.user = get_user_model().objects.create_user(username="owner")
        self.manager = DownloadManager(threaded=False)

    def start(self, name="qwen/modelo.gguf", manager=None, **options):
        options = {"url": self.origin + "/modelo", "sha256": hashlib.sha256(MODEL).hexdigest(), **options}
        return (manager or self.manager).create(self.user, file_name=name, **options)

    def assertTask(self, task, status, error=""):
        task.refresh_from_db()
        self.assertEqual(task.status, status, task.error_message)
        self.assertIn(error, task.error_message)

    @property
    def target(self):
        return self.models / "qwen" / "modelo.gguf"

    @property
    def part(self):
        return self.models / "qwen" / "modelo.gguf.part"


class DownloadTests(DownloadMixin, TestCase):
    def test_complete_download_is_verified_and_activated(self):
        task = self.start()
        self.assertTask(task, "completed")
        self.assertEqual(self.target.read_bytes(), MODEL)
        self.assertFalse(self.part.exists())
        self.assertEqual((task.downloaded_bytes, task.total_bytes), (len(MODEL), len(MODEL)))
        self.assertIsNotNone(task.completed_at)
        self.assertEqual(self.requests, [("/modelo", None, None, "identity")])

    def test_cut_connection_pauses_and_resumes_with_range(self):
        self.cut = 2**20
        task = self.start()
        self.assertTask(task, "paused", "Se perdió la conexión")
        self.assertFalse(self.target.exists())
        saved = self.part.stat().st_size
        self.assertTrue(0 < saved <= 2**20)
        self.assertEqual(task.downloaded_bytes, saved)
        self.cut = None
        # Otro gestor equivale a haber reiniciado KronCode.
        DownloadManager(threaded=False).resume(task)
        self.assertTask(task, "completed")
        self.assertEqual(self.requests[1][1], f"bytes={saved}-")
        self.assertEqual(hashlib.sha256(self.target.read_bytes()).hexdigest(), task.sha256)

    def test_server_that_ignores_range_restarts_from_zero(self):
        self.cut = 2**20
        task = self.start()
        self.cut, self.ranges = None, False
        self.manager.resume(task)
        self.assertTask(task, "completed")
        self.assertEqual(self.target.read_bytes(), MODEL)

    def test_wrong_range_is_not_appended(self):
        self.cut = 2**20
        task = self.start()
        saved = self.part.read_bytes()
        self.cut, self.shift = None, 1
        self.manager.resume(task)
        self.assertTask(task, "failed", "tramo distinto")
        self.assertEqual(self.part.read_bytes(), saved)

    def test_altered_partial_file_is_detected(self):
        self.cut = 2**20
        task = self.start()
        with self.part.open("r+b") as stream:
            stream.write(b"XXXX")
        self.cut = None
        self.manager.resume(task)
        self.assertTask(task, "failed", "no coincide con su SHA-256")
        self.assertFalse(self.part.exists() or self.target.exists())

    def test_wrong_hash_removes_the_file(self):
        task = self.start(sha256="0" * 64)
        self.assertTask(task, "failed", "no coincide con su SHA-256")
        self.assertEqual(task.downloaded_bytes, 0)
        self.assertFalse(self.part.exists() or self.target.exists())

    def test_not_enough_space(self):
        with patch.object(downloader.shutil, "disk_usage", return_value=Usage(0, 0, len(MODEL))):
            task = self.start()
        self.assertTask(task, "failed", "No hay espacio suficiente: faltan 0.5 GB")
        self.assertFalse(self.part.exists())
        self.manager.resume(task)
        self.assertTask(task, "completed")

    def test_disk_full_while_writing_keeps_the_progress(self):
        with patch.object(downloader.os, "fsync", side_effect=OSError(downloader.errno.ENOSPC, "lleno")):
            task = self.start()
        self.assertTask(task, "failed", "El disco se llenó")
        self.manager.resume(task)
        self.assertTask(task, "completed")
        self.assertEqual(len(self.requests), 1)

    def test_unsafe_model_is_never_activated(self):
        self.content = gguf(base(CVE_PAYLOAD))
        task = self.start(sha256=hashlib.sha256(self.content).hexdigest())
        self.assertTask(task, "failed", "plantilla de chat del modelo no es segura")
        self.assertFalse(self.target.exists())
        self.content = b"no es un modelo"
        task = self.start("otro.gguf", sha256=hashlib.sha256(self.content).hexdigest())
        self.assertTask(task, "failed", "formato GGUF")

    def test_size_must_be_known_and_stable(self):
        self.length = False
        self.assertTask(self.start("a.gguf"), "failed", "no informa el tamaño")
        self.length = True
        self.assertTask(self.start("b.gguf", total_bytes=5), "failed", "cambió de tamaño")

    def test_http_errors_are_explained(self):
        for code, status, text in (
            (401, "failed", "aceptar su licencia"), (404, "failed", "no encontró"), (503, "paused", "Reanuda"),
        ):
            self.error = code
            with self.subTest(code):
                self.assertTask(self.start(f"error-{code}.gguf"), status, text)

    def test_locked_database_does_not_lose_the_download(self):
        real, failures = downloader.DownloadTask.objects.filter, []

        def locked(*args, **kwargs):
            query = real(*args, **kwargs)
            update = query.update

            def fail_once(**values):
                # Cada escritura distinta falla una vez, como con la base ocupada.
                if tuple(sorted(values)) not in failures:
                    failures.append(tuple(sorted(values)))
                    raise OperationalError("database is locked")
                return update(**values)

            query.update = fail_once
            return query

        with (patch.object(downloader.DownloadTask.objects, "filter", locked),
              patch.object(downloader, "SAVE_INTERVAL", 0)):
            task = self.start()
        self.assertTask(task, "completed")
        self.assertGreater(len(failures), 3)

    def test_slot_is_released_when_the_state_cannot_be_saved(self):
        with (patch.object(downloader, "DATABASE_ATTEMPTS", 1),
              patch.object(self.manager, "_download", side_effect=OperationalError("database is locked"))):
            with self.assertRaises(OperationalError):
                self.start()
        self.assertEqual(self.manager._jobs, {})
        task = DownloadTask.objects.get()
        self.assertTask(task, "paused")
        self.manager.resume(task)
        self.assertTask(task, "completed")

    def test_cancel_removes_the_partial_file(self):
        self.cut = 2**20
        task = self.start()
        self.manager.cancel(task)
        self.assertTask(task, "cancelled")
        self.assertFalse(self.part.exists())
        for operation in (self.manager.pause, self.manager.resume):
            with self.assertRaises(DownloadError):
                operation(task)
        self.cut = None
        done = self.start()
        with self.assertRaisesRegex(DownloadError, "ya terminó"):
            self.manager.cancel(done)
        self.assertTrue(self.target.exists())

    def test_interrupted_downloads_are_paused_after_a_restart(self):
        task = DownloadTask.objects.create(
            user=self.user, url=self.origin + "/modelo", file_name="qwen/modelo.gguf",
            sha256=hashlib.sha256(MODEL).hexdigest(), status="downloading", downloaded_bytes=10)
        self.part.parent.mkdir(parents=True)
        self.part.write_bytes(MODEL[:5000])
        manager = DownloadManager(threaded=False)
        self.assertEqual(manager.snapshot(self.user)[0]["status"], "paused")
        self.assertTask(task, "paused", "se cerró durante la descarga")
        manager.resume(task)
        self.assertTask(task, "completed")
        self.assertEqual(self.requests[0][1], "bytes=5000-")

    def test_destination_stays_inside_the_models_folder(self):
        for name in ("../x.gguf", "/x.gguf", "C:/x.gguf", "a/../../x.gguf", "a\\x.gguf", "x.exe", "x.gguf:ads.gguf",
                     ".oculto.gguf", "con.gguf", "a./x.gguf", "a /x.gguf", "x\n.gguf", "", "//host/x.gguf"):
            with self.subTest(name), self.assertRaises(DownloadError):
                resolve_target(name)
        self.assertEqual(self.requests, [])

    def test_linked_folder_is_rejected(self):
        outside = self.models.parent / "fuera"
        outside.mkdir(parents=True)
        self.models.mkdir()
        if os.name == "nt":
            import _winapi

            _winapi.CreateJunction(str(outside), str(self.models / "enlace"))
        else:
            (self.models / "enlace").symlink_to(outside, target_is_directory=True)
        with self.assertRaises(DownloadError):
            resolve_target("enlace/x.gguf")

    def test_partial_file_must_be_a_regular_file(self):
        self.models.joinpath("x.gguf.part").mkdir(parents=True)
        self.assertTask(self.start("x.gguf"), "failed", "no es un archivo normal")
        self.assertEqual(self.requests, [])

    def test_existing_or_duplicated_destination(self):
        self.cut = 10
        self.start()
        for name in ("qwen/modelo.gguf", "QWEN/Modelo.gguf"):
            with self.assertRaisesRegex(DownloadError, "ya se está descargando"):
                self.start(name)
        self.models.joinpath("previo.gguf").write_bytes(b"x")
        with self.assertRaisesRegex(DownloadError, "Ya existe"):
            self.start("previo.gguf")
        with self.assertRaisesRegex(DownloadError, "SHA-256"):
            self.start("sin-hash.gguf", sha256="")

    def test_urls(self):
        for url in ("http://huggingface.co/x", "ftp://x/y", "https://u:p@x/y", "https://", "file:///etc/passwd", "https://[x"):
            with self.subTest(url), self.assertRaises(DownloadError):
                check_url(url)
        with self.assertRaisesRegex(DownloadError, "este equipo"):
            check_url("http://127.0.0.1/x", origin="https://huggingface.co/x")

    def test_token_is_not_sent_to_the_redirected_host(self):
        self.redirects = {"/modelo": f"http://localhost:{self.server.server_port}/cdn"}
        with patch.object(downloader.vault, "get", return_value="hf_secreto_de_prueba"):
            task = self.start(credential_ref="ref")
            self.assertTask(task, "completed")
            self.assertEqual([(path, key) for path, _, key, _ in self.requests],
                             [("/modelo", "Bearer hf_secreto_de_prueba"), ("/cdn", None)])
            foreign = self.start("b.gguf", url="https://example.com/x", credential_ref="ref")
            self.assertTask(foreign, "failed", "sólo se puede usar con Hugging Face")
        with patch.object(downloader.vault, "get", return_value=None):
            self.assertTask(self.start("c.gguf", credential_ref="ref"), "failed", "No se encontró la clave")

    def test_redirect_loop_and_forbidden_redirect(self):
        self.redirects = {"/modelo": "/modelo"}
        self.assertTask(self.start("a.gguf"), "failed", "demasiadas veces")
        self.redirects = {"/modelo": "http://example.com/x"}
        self.assertTask(self.start("b.gguf"), "failed", "HTTPS")


class ThreadedDownloadTests(DownloadMixin, TransactionTestCase):
    """Descargas en segundo plano, control HTTP y progreso por SSE."""

    def setUp(self):
        super().setUp()
        self.manager = DownloadManager()
        replaced = patch.object(views, "downloads", self.manager)
        replaced.start()
        self.addCleanup(replaced.stop)
        self.release = threading.Event()
        self.reached = threading.Event()
        self.addCleanup(self.release.set)
        self.on_block = self.hold
        self.client = Client(headers=HEADERS)
        self.client.force_login(self.user)

    def hold(self, position):
        if position >= 2**20:
            self.reached.set()
            self.release.wait(30)

    def wait_finished(self, task):
        deadline = time.monotonic() + 30
        while task.pk in self.manager._jobs and time.monotonic() < deadline:
            time.sleep(0.02)

    def action(self, task, action, client=None):
        return (client or self.client).post(f"/runtime/downloads/{task.pk}/{action}/")

    def test_pause_resume_and_cancel_over_http(self):
        task = self.start(manager=self.manager)
        self.assertTrue(self.reached.wait(10))
        started = time.monotonic()
        response = self.action(task, "pause")
        self.assertEqual((response.status_code, response.json()["status"]), (200, "paused"))
        self.assertLess(time.monotonic() - started, 2)
        self.assertEqual(self.action(task, "pause").status_code, 409)
        self.on_block = None
        self.assertEqual(self.action(task, "resume").status_code, 200)
        self.wait_finished(task)
        self.assertTask(task, "completed")
        self.assertEqual(self.action(task, "cancel").status_code, 409)

        self.on_block = self.hold
        self.reached.clear()
        second = self.start("b.gguf", manager=self.manager)
        self.assertTrue(self.reached.wait(10))
        self.assertEqual(self.action(second, "cancel").json()["status"], "cancelled")
        self.assertFalse((self.models / "b.gguf.part").exists())

    def test_downloads_are_private_to_their_owner(self):
        task = self.start(manager=self.manager)
        other = Client(headers=HEADERS)
        self.assertEqual(other.get("/runtime/downloads/").status_code, 302)
        other.force_login(get_user_model().objects.create_user(username="otra"))
        self.assertEqual(other.get("/runtime/downloads/").json(), {"downloads": []})
        self.assertEqual(self.action(task, "cancel", other).status_code, 404)
        self.assertEqual(self.client.get(f"/runtime/downloads/{task.pk}/cancel/").status_code, 405)
        self.release.set()
        self.wait_finished(task)
        self.assertTask(task, "completed")

    def test_events_report_progress_until_the_end(self):
        task = self.start(manager=self.manager)
        self.assertTrue(self.reached.wait(10))

        async def collect():
            request = AsyncRequestFactory().get("/runtime/downloads/events/")
            request.user = self.user
            response = views.download_events(request)
            self.assertEqual(response["Content-Type"], "text/event-stream")
            frames = []
            async for frame in response.streaming_content:
                frames.append(frame.decode())
                self.release.set()
            return frames

        with patch.object(views, "EVENT_INTERVAL", 0.05):
            frames = asyncio.run(collect())
        first = json.loads(frames[0].split("data: ")[1])["downloads"][0]
        last = json.loads(frames[-2].split("data: ")[1])["downloads"][0]
        self.assertEqual((first["status"], first["total_bytes"]), ("downloading", len(MODEL)))
        self.assertTrue(0 < first["downloaded_bytes"] < len(MODEL))
        self.assertEqual((last["status"], last["downloaded_bytes"]), ("completed", len(MODEL)))
        self.assertEqual(frames[-1], "event: done\ndata: {}\n\n")
        self.wait_finished(task)

    def test_only_two_run_at_once(self):
        tasks = [self.start(f"{index}.gguf", manager=self.manager) for index in range(3)]
        deadline = time.monotonic() + 20
        while len(self.requests) < downloader.MAX_PARALLEL and time.monotonic() < deadline:
            time.sleep(0.02)
        time.sleep(0.5)  # Margen para que una tercera descarga empezase por error.
        self.assertEqual(len(self.requests), downloader.MAX_PARALLEL)
        self.assertEqual(sorted(item["status"] for item in self.manager.snapshot(self.user)),
                         ["downloading", "downloading", "queued"])
        # Los hilos no arrancan necesariamente en el orden en que se crearon.
        waiting = DownloadTask.objects.get(status="queued")
        self.manager.cancel(waiting)
        self.assertTask(waiting, "cancelled")
        self.release.set()
        for task in (task for task in tasks if task != waiting):
            self.wait_finished(task)
            self.assertTask(task, "completed")


class ProgressTests(TestCase):
    def test_speed_needs_recent_samples(self):
        job = downloader._Job(1)
        with patch.object(downloader.time, "monotonic") as clock:
            clock.return_value = 100.0
            self.assertTrue(job.advance(0))
            self.assertIsNone(job.speed())
            clock.return_value = 102.0
            self.assertTrue(job.advance(4000))
            self.assertEqual(job.speed(), 2000)
            clock.return_value = 110.0
            self.assertIsNone(job.speed())
