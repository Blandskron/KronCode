"""Pruebas unitarias, de integración y benchmarks del índice SQLite `FTS5` y `watchdog` (`KC-06-T02`)."""

from contextlib import closing
import os
from pathlib import Path
import shutil
import sqlite3
from tempfile import TemporaryDirectory
from threading import Event
import time
from types import SimpleNamespace
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.test import Client, SimpleTestCase, TestCase
from django.urls import reverse

from apps.core.db import persistent_journal_mode
from apps.projects.context_engine import (
    DEFAULT_DEBOUNCE_SECONDS,
    WorkspaceWatcherManager,
    get_index_stats,
    index_db_path,
    remove_workspace_index,
    search_fts,
    sync_paths,
    sync_workspace_index,
)
from apps.projects.models import Workspace


class _IsolatedIndexMixin:
    def setUp(self):
        super().setUp()
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.base = Path(temp.name).resolve()
        self.data_dir = self.base / "kron_data"
        self.data_dir.mkdir()
        self.root = self.base / "repo"
        self.root.mkdir()

        env_patch = patch.dict(os.environ, {"KRONCODE_DATA_DIR": str(self.data_dir)})
        env_patch.start()
        self.addCleanup(env_patch.stop)

        self.workspace = SimpleNamespace(root_path=str(self.root), pk=None)
        self.addCleanup(lambda: remove_workspace_index(self.workspace))

    def write_text(self, rel_path: str, content: str) -> Path:
        target = self.root / rel_path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(content, encoding="utf-8")
        return target


class IncrementalFTSIndexTests(_IsolatedIndexMixin, SimpleTestCase):
    def test_index_sqlite_lives_in_cache_dir_with_wal_and_keeps_repo_clean(self):
        self.write_text("src/core.py", "def bootstrap_engine():\n    return True\n")
        report = sync_workspace_index(self.workspace)

        db_file = Path(report.db_path)
        self.assertTrue(db_file.is_file())
        self.assertTrue(db_file.is_relative_to(self.data_dir / "cache" / "indexes"))
        self.assertEqual(list(self.root.rglob("*.sqlite3*")), [])

        with closing(sqlite3.connect(db_file)) as conn:
            mode = conn.execute("PRAGMA journal_mode").fetchone()[0]
        self.assertEqual(str(mode).lower(), persistent_journal_mode())

    def test_1000_files_second_sync_reprocesses_zero_files_under_150ms(self):
        for pkg in range(20):
            folder = self.root / f"pkg_{pkg:02d}"
            folder.mkdir()
            for mod in range(50):
                (folder / f"mod_{mod:02d}.py").write_text(
                    f"def compute_{pkg}_{mod}(value):\n    return value + {pkg * 50 + mod}\n",
                    encoding="utf-8",
                )

        first = sync_workspace_index(self.workspace)
        self.assertEqual(first.total_indexed, 1000)
        self.assertEqual(first.added, 1000)
        self.assertEqual(first.updated, 0)

        # Segunda sincronización sin cambios: 0 archivos reprocesados y < 150 ms.
        second = sync_workspace_index(self.workspace)
        self.assertEqual(second.reprocessed, 0)
        self.assertEqual(second.unchanged, 1000)
        self.assertEqual(second.deleted, 0)
        self.assertLess(
            second.elapsed_ms,
            150.0,
            f"La segunda sincronización tardó {second.elapsed_ms} ms (límite < 150 ms).",
        )

        # Modificación real de 1 solo archivo.
        target = self.root / "pkg_04" / "mod_10.py"
        target.write_text("def compute_updated_marker(value):\n    return value * 2\n", encoding="utf-8")
        third = sync_workspace_index(self.workspace)
        self.assertEqual((third.added, third.updated, third.unchanged, third.deleted), (0, 1, 999, 0))

        hits = search_fts(self.workspace, "compute_updated_marker")
        self.assertEqual([h.rel_path for h in hits], ["pkg_04/mod_10.py"])

        # `touch` cambiando `mtime_ns` sin cambiar contenido (`SHA-256` idéntico): 0 reescrituras en FTS5.
        future_ns = target.stat().st_mtime_ns + 5_000_000_000
        os.utime(target, ns=(future_ns, future_ns))
        fourth = sync_workspace_index(self.workspace)
        self.assertEqual(fourth.reprocessed, 0)
        self.assertEqual(fourth.metadata_only, 1)
        self.assertEqual(fourth.unchanged, 999)

        # Eliminación de 1 archivo.
        target.unlink()
        fifth = sync_workspace_index(self.workspace)
        self.assertEqual((fifth.deleted, fifth.total_indexed), (1, 999))
        self.assertEqual(search_fts(self.workspace, "compute_updated_marker"), [])

    def test_fts5_bm25_code_tokenizer_ranking_snippets_and_syntax_safety(self):
        self.write_text(
            "apps/billing/invoice_calculator.py",
            "\n".join([
                "class InvoiceCalculator:",
                "    def calculate_invoice_subtotal(self, items):",
                "        return gateway.stream_events(items)",
                "",
                "    def reset(self):",
                "        return self.calculate_invoice_subtotal([])",
            ]) + "\n",
        )
        self.write_text(
            "docs/notes.md",
            (
                "Guía general del dominio de facturación y conciliación contable del sistema. "
                "En este capítulo explicamos las reglas generales de impuestos, descuentos, "
                "redondeos bancarios, auditoría y una referencia puntual a calculate_invoice_subtotal "
                "dentro del flujo de validación manual.\n"
            ),
        )
        for idx in range(3):
            self.write_text(f"apps/other/mod_{idx}.py", f"def helper_{idx}():\n    return {idx}\n")
        sync_workspace_index(self.workspace)

        # Ranking BM25: el módulo Python con mayor densidad de coincidencias puntúa primero.
        hits = search_fts(self.workspace, "calculate_invoice_subtotal")
        self.assertEqual([h.rel_path for h in hits], ["apps/billing/invoice_calculator.py", "docs/notes.md"])
        self.assertEqual(hits[0].line_number, 2)
        self.assertIn("«calculate_invoice_subtotal»", hits[0].snippet)
        self.assertGreater(hits[0].score, hits[1].score)

        # También encuentra archivos por su nombre sin extensión gracias a `path_terms`.
        by_name = search_fts(self.workspace, "invoice_calculator")
        self.assertEqual([h.rel_path for h in by_name], ["apps/billing/invoice_calculator.py"])

        # `tokenchars '_.'` mantiene `gateway.stream_events` como token de código buscable.
        dotted = search_fts(self.workspace, "gateway.stream_events", language="Python")
        self.assertEqual([h.rel_path for h in dotted], ["apps/billing/invoice_calculator.py"])
        self.assertEqual(dotted[0].line_number, 3)

        # Sintaxis hostil FTS5 jamás lanza `OperationalError`.
        for hostile in ('OR AND NEAR (foo:bar)* "unclosed', "---", "", "NOT * ^"):
            with self.subTest(hostile=hostile):
                self.assertIsInstance(search_fts(self.workspace, hostile), list)

    def test_privacy_guard_purges_file_when_secret_is_added_and_kronignore_invalidates_cache(self):
        service = self.write_text("src/client.py", "def call_endpoint():\n    return 'clean_marker'\n")
        gen = self.write_text("generated/auto.py", "AUTO_GENERATED_TOKEN = 1\n")
        sync_workspace_index(self.workspace)
        self.assertEqual(len(search_fts(self.workspace, "clean_marker")), 1)
        self.assertEqual(len(search_fts(self.workspace, "AUTO_GENERATED_TOKEN")), 1)

        # Si el usuario pega accidentalmente una clave secreta, la siguiente sync la purga de FTS5.
        canary = "sk-proj-" + "Z9y8X7w6V5u4T3s2R1q0P9o8N7m6"
        service.write_text(f"KEY = '{canary}'\ndef call_endpoint():\n    return 'clean_marker'\n", encoding="utf-8")
        report = sync_paths(self.workspace, ["src/client.py"])
        self.assertEqual(report.deleted, 1)
        self.assertEqual(report.blocked_privacy, 1)
        self.assertEqual(search_fts(self.workspace, "clean_marker"), [])
        self.assertEqual(search_fts(self.workspace, canary), [])

        # Añadir un `.kronignore` invalida el fast-path y purga los archivos recién ignorados.
        self.write_text(".kronignore", "generated/\n")
        self.assertTrue(gen.is_file())
        sync_paths(self.workspace, [".kronignore"])
        self.assertEqual(search_fts(self.workspace, "AUTO_GENERATED_TOKEN"), [])


class WatchdogIncrementalTests(_IsolatedIndexMixin, SimpleTestCase):
    def test_default_debounce_is_400ms(self):
        self.assertEqual(DEFAULT_DEBOUNCE_SECONDS, 0.4)

    def test_real_watchdog_updates_edited_file_in_under_500ms_and_ignores_storms(self):
        handler_file = self.write_text("src/webhook.py", "def verify_ping():\n    return True\n")
        self.write_text("src/untouched.py", "def stay_stable():\n    return 42\n")

        synced = Event()
        reports = []

        def on_sync(rep):
            reports.append(rep)
            synced.set()

        manager = WorkspaceWatcherManager()
        self.addCleanup(manager.stop_all)
        watcher = manager.activate(
            self.workspace,
            initial_sync=True,
            debounce_seconds=0.1,
            on_sync=on_sync,
        )
        self.assertTrue(watcher.is_running)

        # Tormenta simulada en carpetas excluidas (`node_modules`, `.git`) y temporales `.kroncode-*`.
        for idx in range(20):
            self.write_text(f"node_modules/pkg/file_{idx}.js", "export const noise = 1;\n")
            self.write_text(f".git/objects/aa/obj_{idx}", "blob")
        self.write_text("src/.kroncode-temp123", "atomic temp")
        time.sleep(0.25)
        self.assertEqual(len(reports), 0)
        self.assertGreater(watcher.ignored_events, 0)

        # Edición externa real de 1 archivo: debe reflejarse en FTS5 en < 500 ms.
        synced.clear()
        edit_started = time.perf_counter()
        handler_file.write_text(
            "def verify_hmac_signature_v2():\n    return True\n",
            encoding="utf-8",
        )
        self.assertTrue(synced.wait(timeout=2.0), "watchdog no disparó la sincronización incremental.")
        elapsed_ms = (time.perf_counter() - edit_started) * 1000.0

        self.assertLess(
            elapsed_ms,
            500.0,
            f"La actualización incremental vía watchdog tardó {elapsed_ms:.1f} ms (límite < 500 ms).",
        )
        last = reports[-1]
        self.assertEqual((last.updated, last.added, last.deleted), (1, 0, 0))
        matches = search_fts(self.workspace, "verify_hmac_signature_v2")
        self.assertEqual([m.rel_path for m in matches], ["src/webhook.py"])

    def test_switching_workspace_closes_windows_directory_handles(self):
        repo_a = self.base / "repo_a"
        repo_b = self.base / "repo_b"
        repo_a.mkdir()
        repo_b.mkdir()
        (repo_a / "a.py").write_text("x = 1\n", encoding="utf-8")
        (repo_b / "b.py").write_text("y = 2\n", encoding="utf-8")
        ws_a = SimpleNamespace(root_path=str(repo_a), pk=101)
        ws_b = SimpleNamespace(root_path=str(repo_b), pk=102)
        self.addCleanup(lambda: remove_workspace_index(ws_a))
        self.addCleanup(lambda: remove_workspace_index(ws_b))

        manager = WorkspaceWatcherManager()
        self.addCleanup(manager.stop_all)

        manager.activate(ws_a, initial_sync=True, debounce_seconds=0.1)
        # Al cambiar a `ws_b`, el `Observer` de `ws_a` debe cerrarse y soltar la carpeta en Windows.
        manager.activate(ws_b, initial_sync=True, debounce_seconds=0.1)

        renamed_a = self.base / "repo_a_moved"
        repo_a.rename(renamed_a)
        shutil.rmtree(renamed_a)
        self.assertFalse(renamed_a.exists())


class WorkspaceDeleteIndexCleanupTests(_IsolatedIndexMixin, TestCase):
    def test_deleting_workspace_removes_its_cached_sqlite_index(self):
        user = get_user_model().objects.create_user(username="cleaner")
        client = Client(headers={"host": "localhost", "origin": "http://localhost"})
        client.force_login(user)

        self.write_text("app.py", "def hello():\n    return 'world'\n")
        ws = Workspace.objects.create(user=user, name="Temporal", root_path=str(self.root))
        sync_workspace_index(ws)
        db_file = index_db_path(ws)
        self.assertTrue(db_file.is_file())
        self.assertEqual(get_index_stats(ws)["indexed_files"], 1)

        response = client.post(reverse("project_delete", args=[ws.pk]))
        self.assertEqual(response.status_code, 302)
        self.assertFalse(db_file.exists())
