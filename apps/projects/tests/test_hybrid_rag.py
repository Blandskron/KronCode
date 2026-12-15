"""Pruebas unitarias, de integración y seguridad de `sqlite-vec` y fusión híbrida RRF (`KC-06-T05`)."""

from collections.abc import Sequence
import hashlib
import math
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.test import SimpleTestCase, TestCase

from apps.audit.models import AuditEvent
from apps.inference.backends.openai_compatible import OpenAICompatibleAdapter
from apps.inference.contracts import EmbeddingResult
from apps.inference.exceptions import PrivacyPolicyViolationError
from apps.models_registry.models import ModelRoleAssignment, ProviderConfig
from apps.projects.context_engine import (
    get_ast_chunks,
    get_file_outline,
    get_index_stats,
    get_vector_stats,
    reciprocal_rank_fusion,
    remove_workspace_index,
    schedule_vector_sync,
    search_fts,
    search_hybrid,
    search_vectors,
    sync_paths,
    sync_vector_index,
    sync_workspace_index,
)
from apps.projects.context_engine import vector_store
from apps.projects.models import Workspace


def _make_semantic_embedder(dimension: int, *, model_id: str = "test-embed"):
    """Generador determinista de embeddings normalizados con ejes semánticos controlados."""
    calls: list[list[str]] = []

    # Conceptos semánticos mapeados a dimensiones específicas aunque no compartan léxico literal.
    concept_axes = (
        (("memoria", "límite", "vram", "headroom", "oom", "ram_budget"), 0),
        (("autenticación", "sesión", "handshake", "token_cookie", "login"), 1),
        (("facturación", "impuesto", "invoice", "subtotal", "ledger"), 2),
        (("terminal", "conpty", "pty", "shell", "websocket"), 3),
    )

    def _embed(texts: Sequence[str]) -> EmbeddingResult:
        batch = list(texts)
        calls.append(batch)
        vectors: list[list[float]] = []
        for txt in batch:
            low = txt.casefold()
            vec = [0.0] * dimension
            matched_concept = False
            for keywords, axis in concept_axes:
                if axis < dimension and any(kw in low for kw in keywords):
                    vec[axis] += 5.0
                    matched_concept = True
            # Añadir huella determinista suave para evitar vectores nulos en textos genéricos.
            digest = hashlib.sha256(low.encode("utf-8")).digest()
            for idx in range(dimension):
                noise = ((digest[idx % len(digest)] / 255.0) - 0.5) * (0.15 if matched_concept else 1.0)
                vec[idx] += noise
            norm = math.hypot(*vec) or 1.0
            vectors.append([v / norm for v in vec])
        return EmbeddingResult(vectors=vectors, dimension=dimension, prompt_tokens=len(batch) * 8)

    _embed.calls = calls  # type: ignore[attr-defined]
    _embed.model_id = model_id  # type: ignore[attr-defined]
    _embed.is_local = True  # type: ignore[attr-defined]
    return _embed


class _IsolatedHybridWorkspaceMixin:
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

        self.workspace = SimpleNamespace(root_path=str(self.root), pk=None, local_only=True)
        self.addCleanup(lambda: remove_workspace_index(self.workspace))

    def write_text(self, rel_path: str, content: str) -> Path:
        target = self.root / rel_path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(content, encoding="utf-8")
        return target


class HybridRAGAndSqliteVecTests(_IsolatedHybridWorkspaceMixin, SimpleTestCase):
    def test_rrf_formula_and_hybrid_conceptual_plus_identifier_retrieval(self):
        # 1. Verificación matemática directa de Reciprocal Rank Fusion.
        fused = reciprocal_rank_fusion(
            {
                "fts5": ["chunk_b", "chunk_a"],
                "ast": ["chunk_a"],
                "vector": ["chunk_a", "chunk_c"],
            },
            k=60,
        )
        self.assertEqual(fused[0][0], "chunk_a")
        self.assertEqual(set(fused[0][2].keys()), {"fts5", "ast", "vector"})

        # 2. Repositorio políglota donde la consulta conceptual en español NO comparte palabras con el código inglés.
        self.write_text(
            "core/oom_guard.py",
            "\n".join([
                "class HardwareGuard:",
                "    def verify_vram_headroom(self, gguf_bytes: int, kv_bytes: int) -> bool:",
                "        ram_budget = 8 * 1024 * 1024 * 1024",
                "        return (gguf_bytes + kv_bytes) < ram_budget",
            ]) + "\n",
        )
        self.write_text(
            "billing/taxes.py",
            "\n".join([
                "class TaxService:",
                "    def compute_invoice_subtotal(self, amount: float) -> float:",
                "        return amount * 1.19",
            ]) + "\n",
        )
        self.write_text(
            "runtime/pty_host.py",
            "\n".join([
                "class ShellSession:",
                "    def open_conpty_websocket(self) -> None:",
                "        pass",
            ]) + "\n",
        )
        sync_workspace_index(self.workspace)

        embedder = _make_semantic_embedder(16, model_id="local:sem-16")

        # Consulta conceptual pura ("¿dónde se valida el límite de memoria antes de cargar un modelo?"):
        # FTS5 no encuentra esas palabras en español en `oom_guard.py`, pero `sqlite-vec` KNN sí lo recupera #1.
        conceptual = search_hybrid(
            self.workspace,
            "¿dónde se valida el límite de memoria antes de cargar un modelo?",
            embed_fn=embedder,
            limit=5,
        )
        self.assertTrue(conceptual.vector_used)
        self.assertIsNone(conceptual.degraded_reason)
        self.assertGreaterEqual(len(conceptual.hits), 1)
        self.assertEqual(conceptual.hits[0].rel_path, "core/oom_guard.py")
        self.assertIn("vector", conceptual.hits[0].sources)

        # Consulta por identificador exacto: convergen las 3 señales (`fts5`, `ast` y `vector`) en RRF.
        exact = search_hybrid(
            self.workspace,
            "verify_vram_headroom",
            embed_fn=embedder,
            limit=5,
        )
        self.assertTrue(exact.vector_used)
        self.assertEqual(exact.hits[0].rel_path, "core/oom_guard.py")
        self.assertEqual(exact.hits[0].sources, ("fts5", "ast", "vector"))

    def test_incremental_chunk_hash_reindexing_and_line_shift_cache_reuse(self):
        # Cada método mide ~1.500 caracteres para que Tree-sitter emita 1 chunk independiente por método (< 2.400).
        methods = []
        for idx in range(4):
            lines = [f"        acc_{idx}_{k:02d} = seed + {k} * 31  # etapa determinista del pipeline" for k in range(22)]
            methods.append(
                f"    def stage_{idx}(self, seed: int) -> int:\n"
                + "\n".join(lines)
                + f"\n        return acc_{idx}_21\n"
            )
        original_pipeline = "class StagedPipeline:\n\n" + "\n".join(methods)
        self.write_text("engine/pipeline.py", original_pipeline)
        self.write_text("engine/helper.py", "def static_helper() -> int:\n    return 7\n")
        sync_workspace_index(self.workspace)

        total_chunks = len(get_ast_chunks(self.workspace))
        self.assertGreaterEqual(total_chunks, 4)

        embedder = _make_semantic_embedder(32, model_id="local:inc-32")
        first = sync_vector_index(self.workspace, embed_fn=embedder)
        self.assertTrue(first.active)
        self.assertEqual(first.embedded_chunks, total_chunks)
        self.assertEqual(first.total_vectors, total_chunks)

        # 1. Segunda sincronización sin cambios: 0 llamadas al modelo de embeddings.
        embedder.calls.clear()
        second = sync_vector_index(self.workspace, embed_fn=embedder)
        self.assertEqual(second.embedded_chunks, 0)
        self.assertEqual(second.reused_cached, 0)
        self.assertEqual(second.unchanged_chunks, total_chunks)
        self.assertEqual(embedder.calls, [])

        # 2. Edición de 1 solo método al final (`stage_3`): únicamente se re-embebe ese chunk modificado.
        edited_tail = original_pipeline.replace("return acc_3_21", "return acc_3_21 + 999")
        self.write_text("engine/pipeline.py", edited_tail)
        sync_paths(self.workspace, ["engine/pipeline.py"])

        embedder.calls.clear()
        third = sync_vector_index(self.workspace, embed_fn=embedder)
        self.assertEqual(third.embedded_chunks, 1)
        self.assertEqual(sum(len(b) for b in embedder.calls), 1)
        self.assertEqual(third.unchanged_chunks, total_chunks - 1)

        # 3. Insertar líneas dentro del primer método (`stage_0`) desplaza los números de línea de
        # `stage_1..stage_3` sin alterar su contenido: `vector_hash_cache` reutiliza los 3 chunks desplazados.
        shifted_top = edited_tail.replace(
            "acc_0_00 = seed + 0 * 31",
            "# Nota interna\n        # Segunda línea\n        acc_0_00 = seed + 100",
            1,
        )
        self.write_text("engine/pipeline.py", shifted_top)
        sync_paths(self.workspace, ["engine/pipeline.py"])

        embedder.calls.clear()
        fourth = sync_vector_index(self.workspace, embed_fn=embedder)
        self.assertEqual(fourth.embedded_chunks, 1)
        self.assertGreaterEqual(fourth.reused_cached, 3)
        self.assertEqual(sum(len(b) for b in embedder.calls), 1)

    def test_dimension_switch_384_to_768_to_1536_rebuilds_only_vec0_preserving_fts5_and_ast(self):
        self.write_text(
            "payments/ledger.py",
            "class LedgerBook:\n    def post_invoice_entry(self, subtotal: float) -> bool:\n        return subtotal > 0\n",
        )
        self.write_text(
            "payments/service.py",
            "from .ledger import LedgerBook\ndef run_billing() -> LedgerBook:\n    return LedgerBook()\n",
        )
        sync_workspace_index(self.workspace)

        stats_before = get_index_stats(self.workspace)
        fts_before = search_fts(self.workspace, "post_invoice_entry", auto_sync_if_missing=False)
        syms_before = get_file_outline(self.workspace, "payments/ledger.py", auto_sync_if_missing=False)

        # Paso 1: Indexar con modelo de 384 dimensiones.
        emb_384 = _make_semantic_embedder(384, model_id="local:nomic-384")
        rep_384 = sync_vector_index(self.workspace, embed_fn=emb_384)
        self.assertEqual(rep_384.dimension, 384)
        self.assertFalse(rep_384.dimension_rebuilt)
        self.assertEqual(get_vector_stats(self.workspace)["dimension"], 384)

        # Paso 2: Cambiar a modelo de 768 dimensiones -> reconstruye solo `vec_chunks`, FTS5 y AST intactos.
        emb_768 = _make_semantic_embedder(768, model_id="local:bge-768")
        rep_768 = sync_vector_index(self.workspace, embed_fn=emb_768)
        self.assertTrue(rep_768.dimension_rebuilt)
        self.assertEqual(rep_768.dimension, 768)
        self.assertEqual(get_vector_stats(self.workspace)["dimension"], 768)

        hits_768 = search_vectors(self.workspace, "facturación subtotal invoice", embed_fn=emb_768, limit=5)
        self.assertGreaterEqual(len(hits_768), 1)
        self.assertEqual(hits_768[0].rel_path, "payments/ledger.py")

        # Paso 3: Cambiar dimensión a 1536 incluso manteniendo el mismo `model_id` tras añadir un archivo.
        self.write_text("payments/extra.py", "def audit_tax() -> bool:\n    return True\n")
        sync_paths(self.workspace, ["payments/extra.py"])
        emb_1536_same_id = _make_semantic_embedder(1536, model_id="local:bge-768")
        rep_1536 = sync_vector_index(self.workspace, embed_fn=emb_1536_same_id)
        self.assertTrue(rep_1536.dimension_rebuilt)
        self.assertEqual(rep_1536.dimension, 1536)
        self.assertEqual(rep_1536.total_vectors, 3)

        # Verificar que FTS5, símbolos AST y aristas del grafo siguen 100 % intactos.
        stats_after = get_index_stats(self.workspace)
        self.assertEqual(stats_after["module_edges"], stats_before["module_edges"])
        self.assertEqual(
            [h.rel_path for h in search_fts(self.workspace, "post_invoice_entry", auto_sync_if_missing=False)],
            [h.rel_path for h in fts_before],
        )
        self.assertEqual(
            [s.qualified_name for s in get_file_outline(self.workspace, "payments/ledger.py", auto_sync_if_missing=False)],
            [s.qualified_name for s in syms_before],
        )

    def test_transparent_fallback_without_embedder_or_without_sqlite_vec_and_privacy_vector_purge(self):
        client_file = self.write_text(
            "auth/session_handshake.py",
            "class HandshakeVerifier:\n    def verify_desktop_cookie(self, code: str) -> bool:\n        return bool(code)\n",
        )
        sync_workspace_index(self.workspace)

        # 1. Sin modelo de embeddings activo -> degrada limpiamente a `AST + FTS5`.
        no_emb = search_hybrid(self.workspace, "verify_desktop_cookie")
        self.assertFalse(no_emb.vector_used)
        self.assertEqual(no_emb.degraded_reason, "no_embedder")
        self.assertEqual(no_emb.hits[0].rel_path, "auth/session_handshake.py")
        self.assertIn("fts5", no_emb.hits[0].sources)
        self.assertIn("ast", no_emb.hits[0].sources)

        # 2. Con `sqlite-vec` deshabilitado -> cero excepciones, continúa con `AST + FTS5`.
        emb = _make_semantic_embedder(16)
        with patch.object(vector_store, "_sqlite_vec_mod", None):
            vec_rep = sync_vector_index(self.workspace, embed_fn=emb)
            self.assertFalse(vec_rep.active)
            self.assertEqual(vec_rep.skipped_reason, "sqlite_vec_unavailable")

            degraded = search_hybrid(self.workspace, "HandshakeVerifier", embed_fn=emb)
            self.assertFalse(degraded.vector_used)
            self.assertEqual(degraded.degraded_reason, "sqlite_vec_unavailable")
            self.assertEqual(degraded.hits[0].rel_path, "auth/session_handshake.py")

        # 3. Con `sqlite-vec` activo: si se introduce un secreto en un archivo ya vectorizado, `sync_paths` purga su vector al instante.
        sync_vector_index(self.workspace, embed_fn=emb)
        self.assertEqual(get_vector_stats(self.workspace)["indexed_vectors"], 1)

        canary = "sk-proj-" + "Q1w2E3r4T5y6U7i8O9p0A1s2D3f4"
        client_file.write_text(
            f"TOKEN = '{canary}'\nclass HandshakeVerifier:\n    pass\n",
            encoding="utf-8",
        )
        sync_paths(self.workspace, ["auth/session_handshake.py"])
        self.assertEqual(get_vector_stats(self.workspace)["indexed_vectors"], 0)
        self.assertEqual(search_vectors(self.workspace, "handshake cookie", embed_fn=emb), [])


class StrictLocalOnlyGatewayVectorTests(_IsolatedHybridWorkspaceMixin, TestCase):
    def test_strict_local_only_blocks_remote_embeddings_and_allows_local_gateway_background_sync(self):
        user = get_user_model().objects.create_user(username="vec_owner")
        self.write_text(
            "src/memory_planner.py",
            "class MemoryPlanner:\n    def check_vram_limit(self) -> int:\n        return 4096\n",
        )
        ws = Workspace.objects.create(
            user=user,
            name="Privado",
            root_path=str(self.root),
            local_only=True,
        )
        self.addCleanup(lambda: remove_workspace_index(ws))
        sync_workspace_index(ws)

        # 1. Sin rol `embeddings` asignado: no invade ni descarga el modelo del chat; degrada a `AST + FTS5`.
        unassigned = search_hybrid(ws, "check_vram_limit", user=user)
        self.assertFalse(unassigned.vector_used)
        self.assertEqual(unassigned.degraded_reason, "no_embeddings_role_assigned")
        self.assertEqual(unassigned.hits[0].rel_path, "src/memory_planner.py")

        # 2. Proveedor REMOTO asignado a `embeddings` en un workspace `local_only=True`:
        #    DEBE bloquearse con `PrivacyPolicyViolationError`, registrar `AuditEvent` y hacer 0 llamadas remotas.
        remote_provider = ProviderConfig.objects.create(
            user=user,
            name="Cloud OpenAI",
            kind=ProviderConfig.Kind.OPENAI,
        )
        assignment = ModelRoleAssignment.objects.create(
            user=user,
            role=ModelRoleAssignment.Role.EMBEDDINGS,
            provider=remote_provider,
            model="text-embedding-3-small",
        )

        with patch.object(
            OpenAICompatibleAdapter,
            "embed",
            side_effect=AssertionError("Jamás debe invocarse un proveedor remoto en un workspace local_only."),
        ):
            with self.assertRaises(PrivacyPolicyViolationError):
                sync_vector_index(ws, user=user)

            # En `search_hybrid`, por defecto bloquea el envío remoto y degrada de forma segura a `AST + FTS5`.
            safe_fallback = search_hybrid(ws, "check_vram_limit", user=user)
            self.assertFalse(safe_fallback.vector_used)
            self.assertEqual(safe_fallback.degraded_reason, "privacy_local_only_blocked")
            self.assertEqual(safe_fallback.hits[0].rel_path, "src/memory_planner.py")

            with self.assertRaises(PrivacyPolicyViolationError):
                search_hybrid(ws, "check_vram_limit", user=user, raise_on_privacy_violation=True)

        self.assertTrue(
            AuditEvent.objects.filter(
                user=user,
                action="inference",
                description__icontains="Envío bloqueado a un proveedor remoto",
            ).exists()
        )
        self.assertEqual(get_vector_stats(ws)["indexed_vectors"], 0)

        # 3. Proveedor LOCAL (`ollama` en loopback) asignado a `embeddings`: permitido en `local_only=True`
        #    y funciona también mediante `schedule_vector_sync` en segundo plano a través de `InferenceGateway.embed()`.
        local_provider = ProviderConfig.objects.create(
            user=user,
            name="Ollama Local",
            kind=ProviderConfig.Kind.OLLAMA,
            base_url="http://127.0.0.1:11434",
        )
        assignment.provider = local_provider
        assignment.model = "nomic-embed-text"
        assignment.save()

        local_emb = _make_semantic_embedder(24, model_id="ollama:nomic-embed-text")
        with patch.object(
            OpenAICompatibleAdapter,
            "embed",
            side_effect=lambda req: local_emb(req.texts),
        ):
            bg_future = schedule_vector_sync(ws, user=user)
            bg_report = bg_future.result(timeout=5.0)
            self.assertTrue(bg_report.active)
            self.assertEqual(bg_report.dimension, 24)
            self.assertEqual(bg_report.total_vectors, 1)

            hybrid_ok = search_hybrid(
                ws,
                "¿dónde se valida el límite de memoria?",
                user=user,
                auto_sync_vectors=False,
            )
            self.assertTrue(hybrid_ok.vector_used)
            self.assertIsNone(hybrid_ok.degraded_reason)
            self.assertEqual(hybrid_ok.hits[0].rel_path, "src/memory_planner.py")

        # 4. Cuando `local_only=False` con proveedor remoto autorizado, `search_hybrid`
        #    registra un único evento de auditoría por operación (sin triplicar llamadas al gateway).
        ws.local_only = False
        ws.save(update_fields=["local_only"])
        assignment.provider = remote_provider
        assignment.model = "text-embedding-3-small"
        assignment.save()
        AuditEvent.objects.filter(user=user).delete()

        remote_emb = _make_semantic_embedder(12, model_id="openai:text-embedding-3-small")
        with patch.object(
            OpenAICompatibleAdapter,
            "embed",
            side_effect=lambda req: remote_emb(req.texts),
        ):
            remote_res = search_hybrid(
                ws,
                "check_vram_limit",
                user=user,
                auto_sync_vectors=True,
            )
            self.assertTrue(remote_res.vector_used)
            self.assertEqual(remote_res.hits[0].rel_path, "src/memory_planner.py")

        self.assertEqual(
            AuditEvent.objects.filter(
                user=user,
                action="inference",
                description__icontains="Envío a un proveedor remoto",
            ).count(),
            1,
        )
