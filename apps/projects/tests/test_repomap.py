"""Pruebas unitarias y de integración del generador de *Repo-Map* y compresión incremental (`KC-06-T04`)."""

import os
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import patch

from django.conf import settings
from django.test import SimpleTestCase

from apps.inference.contracts import ChatTurn
from apps.projects.context_engine import (
    build_repo_map,
    compress_conversation_history,
    compute_personalized_pagerank,
    count_tokens,
    remove_workspace_index,
    sanitize_signature_for_map,
    sync_workspace_index,
)


class _IsolatedRepoMapMixin:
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


class RepoMapGraphAndBudgetTests(_IsolatedRepoMapMixin, SimpleTestCase):
    def test_cyclic_imports_converge_and_focus_prioritizes_connected_modules(self):
        # Ciclo mutuo + ciclo de 3 nodos + auto-importación + nodo sumidero (dangling).
        self.write_text(
            "core/hub.py",
            "class CoreHub:\n    def dispatch(self, event: str) -> bool:\n        return True\n",
        )
        self.write_text(
            "cycle/alpha.py",
            "from .beta import Beta\nfrom core.hub import CoreHub\nclass Alpha:\n    def step_a(self): pass\n",
        )
        self.write_text(
            "cycle/beta.py",
            "from .gamma import Gamma\nfrom .alpha import Alpha\nclass Beta:\n    def step_b(self): pass\n",
        )
        self.write_text(
            "cycle/gamma.py",
            "from .alpha import Alpha\nfrom .gamma import Gamma\nclass Gamma:\n    def step_c(self): pass\n",
        )

        # Subgrafo funcional conectado (`checkout.py` -> `gateway.py` + `templates/checkout.html`).
        self.write_text(
            "payments/gateway.py",
            "class PaymentGateway:\n    def authorize_card(self, amount_cents: int) -> str:\n        return 'ok'\n",
        )
        self.write_text(
            "templates/checkout.html",
            "{% block checkout_summary %}<section>Checkout</section>{% endblock %}\n",
        )
        self.write_text(
            "feature/checkout.py",
            "\n".join([
                "from django.shortcuts import render",
                "from payments.gateway import PaymentGateway",
                "def checkout_view(request):",
                "    return render(request, 'checkout.html', {})",
            ]) + "\n",
        )

        # 15 módulos aislados de ruido que también importan `core/hub.py` para darle máxima centralidad global.
        for idx in range(15):
            self.write_text(
                f"noise/module_{idx:02d}.py",
                f"from core.hub import CoreHub\nclass NoiseWorker{idx}:\n    def execute_{idx}(self): return {idx}\n",
            )

        sync_workspace_index(self.workspace)

        # 1. Sin foco, `core/hub.py` debe liderar la centralidad global por ser importado por 16 módulos.
        global_map = build_repo_map(self.workspace, max_map_tokens=512)
        self.assertLessEqual(count_tokens(global_map.text), 512)
        self.assertEqual(global_map.ranked_files[0].rel_path, "core/hub.py")

        # 2. Con foco en `feature/checkout.py` y presupuesto estrecho, sus vecinos directos superan al ruido.
        focused_map = build_repo_map(
            self.workspace,
            max_map_tokens=110,
            focus_files=["feature/checkout.py"],
        )
        self.assertLessEqual(count_tokens(focused_map.text), 110)
        self.assertEqual(focused_map.token_count, count_tokens(focused_map.text))

        top_four = [rf.rel_path for rf in focused_map.ranked_files[:4]]
        self.assertEqual(top_four[0], "feature/checkout.py")
        self.assertIn("payments/gateway.py", top_four)
        self.assertIn("templates/checkout.html", top_four)
        self.assertIn("payments/gateway.py:", focused_map.text)

        # 3. `exclude_files` conserva el archivo como semilla del grafo pero no lo duplica en el texto del mapa.
        neighbors_only = build_repo_map(
            self.workspace,
            max_map_tokens=110,
            focus_files=["feature/checkout.py"],
            exclude_files=["feature/checkout.py"],
        )
        self.assertLessEqual(count_tokens(neighbors_only.text), 110)
        self.assertNotIn("feature/checkout.py:", neighbors_only.text)
        self.assertIn("payments/gateway.py:", neighbors_only.text)

    def test_pagerank_handles_pure_cycles_self_loops_and_empty_graphs(self):
        self.assertEqual(compute_personalized_pagerank([], []), {})
        self.assertEqual(compute_personalized_pagerank(["only.py"], [("only.py", "only.py", 1.0)]), {"only.py": 1.0})

        nodes = ["a.py", "b.py", "c.py", "sink.py"]
        edges = [
            ("a.py", "b.py", 1.0),
            ("b.py", "c.py", 1.0),
            ("c.py", "a.py", 1.0),
            ("a.py", "a.py", 5.0),
            ("c.py", "sink.py", 0.5),
        ]
        scores = compute_personalized_pagerank(nodes, edges, {"a.py": 10.0, "b.py": 1.0})
        self.assertAlmostEqual(sum(scores.values()), 1.0, places=5)
        self.assertGreater(scores["a.py"], scores["c.py"])
        self.assertGreater(scores["b.py"], scores["sink.py"])

    def test_strict_token_budget_never_exceeded_across_all_budgets_and_custom_counter(self):
        for pkg in range(6):
            for mod in range(6):
                self.write_text(
                    f"pkg_{pkg}/service_{mod}.py",
                    "\n".join([
                        f"class Service_{pkg}_{mod}:",
                        f"    def run_primary_{pkg}_{mod}(self, payload: dict) -> list:",
                        "        return []",
                        f"    def validate_schema_{pkg}_{mod}(self, strict: bool = True) -> bool:",
                        "        return strict",
                    ]) + "\n",
                )
        sync_workspace_index(self.workspace)

        budgets = (0, 1, 4, 12, 24, 48, 96, 192, 384, 768, 1024, 2048)
        prev_symbols = 0
        for budget in budgets:
            with self.subTest(budget=budget):
                res = build_repo_map(self.workspace, max_map_tokens=budget)
                measured = count_tokens(res.text)
                self.assertEqual(res.token_count, measured)
                self.assertLessEqual(
                    measured,
                    budget,
                    f"El Repo-Map generó {measured} tokens superando max_map_tokens={budget}.",
                )
                self.assertGreaterEqual(res.included_symbols, prev_symbols)
                prev_symbols = res.included_symbols

        # Verificación adicional con un contador de tokens personalizado (ej. por palabras/símbolos).
        def word_counter(txt: str) -> int:
            return len(txt.split())

        custom_res = build_repo_map(self.workspace, max_map_tokens=45, token_counter=word_counter)
        self.assertLessEqual(word_counter(custom_res.text), 45)
        self.assertEqual(custom_res.token_count, word_counter(custom_res.text))

    def test_query_terms_boost_relevant_symbol_into_tight_budget(self):
        for idx in range(25):
            self.write_text(
                f"catalog/item_{idx:02d}.py",
                f"class CatalogItem{idx}:\n    def describe(self) -> str:\n        return 'item'\n",
            )
        self.write_text(
            "accounting/reconciliation.py",
            "class LedgerEngine:\n    def reconcile_ledger_discrepancy(self, account_id: int) -> float:\n        return 0.0\n",
        )
        sync_workspace_index(self.workspace)

        res = build_repo_map(
            self.workspace,
            max_map_tokens=80,
            query="¿Dónde se calcula reconcile_ledger_discrepancy?",
        )
        self.assertLessEqual(count_tokens(res.text), 80)
        self.assertIn("accounting/reconciliation.py:", res.text)
        self.assertIn("reconcile_ledger_discrepancy", res.text)


class RepoMapSecurityAndCompressionTests(_IsolatedRepoMapMixin, SimpleTestCase):
    def test_never_leaks_constant_literals_or_default_parameter_secrets(self):
        canary_literal = "LiteralConstValue_998877"
        canary_default = "DefaultParamLiteral_554433"
        canary_token = "sk-proj-" + "R9t8Y7u6I5o4P3a2S1d0F9g8H7j6"

        # 1. Sanitizador directo frente a firmas crudas hostiles.
        self.assertEqual(
            sanitize_signature_for_map(f'WEBHOOK_SIGNING_LABEL: str = "{canary_literal}"', "constant"),
            "WEBHOOK_SIGNING_LABEL: str",
        )
        self.assertNotIn(
            canary_default,
            sanitize_signature_for_map(f'def connect(host: str = "{canary_default}") -> None:', "function"),
        )
        self.assertNotIn(
            canary_token,
            sanitize_signature_for_map(f'def call_api(key="{canary_token}"):', "function"),
        )
        self.assertEqual(
            sanitize_signature_for_map('"apiSecret": "top_secret_json_val"', "property"),
            '"apiSecret"',
        )

        # 2. Flujo completo desde código fuente indexado hasta `build_repo_map`.
        self.write_text(
            "config/constants.py",
            "\n".join([
                f'DEFAULT_WORKSPACE_HEADER: str = "{canary_literal}"',
                f' INTERNAL_ENDPOINT_HINT = "{canary_literal}"'.lstrip(),
                f'def open_channel(label: str = "{canary_default}") -> bool:',
                "    return True",
            ]) + "\n",
        )
        sync_workspace_index(self.workspace)
        repomap = build_repo_map(self.workspace, max_map_tokens=256)

        self.assertIn("DEFAULT_WORKSPACE_HEADER: str", repomap.text)
        self.assertIn("open_channel", repomap.text)
        self.assertNotIn(canary_literal, repomap.text)
        self.assertNotIn(canary_default, repomap.text)

    def test_incremental_conversation_history_compression_and_secret_redaction(self):
        leaked_key = "sk-proj-" + "M1n2B3v4C5x6Z7l8K9j0H1g2F3d4"
        big_code = "```python\n" + "\n".join(f"def helper_{i}(x):\n    return x + {i}" for i in range(25)) + "\n```"

        turns = [
            ChatTurn(role="user", content=f"Revisa apps/projects/scanner.py con token {leaked_key}"),
            ChatTurn(role="assistant", content=f"Analicé WorkspaceScanner y PrivacyGuard:\n{big_code}"),
            ChatTurn(role="user", content="Ahora añade soporte para .kronignore anidados en subcarpetas."),
            ChatTurn(role="assistant", content="Actualizado WorkspaceScanner.scan() para evaluar reglas profundas primero."),
            ChatTurn(role="user", content="Ejecuta las pruebas unitarias de test_context_scanner.py."),
            ChatTurn(role="assistant", content="Las 10 pruebas en test_context_scanner.py pasaron sin fugas."),
        ]

        step1 = compress_conversation_history(turns, max_history_tokens=210, preserve_recent_turns=2)
        self.assertLessEqual(step1.total_tokens, 210)
        self.assertGreater(step1.summarized_turn_count, 0)
        self.assertTrue(step1.summary_text)
        self.assertNotIn(leaked_key, step1.summary_text)
        self.assertIn("[python:", step1.summary_text)
        # La ventana reciente nunca empieza con `assistant` huérfano.
        if step1.kept_turns:
            self.assertEqual(step1.kept_turns[0].role, "user")

        # Paso incremental: se añaden 2 turnos nuevos y NO se reprocesan los turnos ya resumidos en `step1`.
        extended_turns = [
            *turns,
            ChatTurn(role="user", content="Construye ahora build_repo_map en apps/projects/context_engine/repomap.py."),
            ChatTurn(role="assistant", content="Implementado PageRank amortiguado con ajuste binario exacto."),
        ]
        step2 = compress_conversation_history(
            extended_turns,
            max_history_tokens=210,
            previous_summary=step1.summary_text,
            summarized_turn_count=step1.summarized_turn_count,
            preserve_recent_turns=2,
        )
        self.assertLessEqual(step2.total_tokens, 210)
        self.assertGreaterEqual(step2.summarized_turn_count, step1.summarized_turn_count)
        self.assertEqual(step2.evicted_this_step, step2.summarized_turn_count - step1.summarized_turn_count)
        self.assertNotIn(leaked_key, step2.summary_text)

        rendered_turns = step2.as_turns()
        self.assertLessEqual(sum(count_tokens(t.text) for t in rendered_turns), 210)


class KronCodeRealRepoMapTests(SimpleTestCase):
    def test_kroncode_repomap_fits_1024_tokens_and_reduces_context_over_85_percent(self):
        with TemporaryDirectory() as tmp:
            with patch.dict(os.environ, {"KRONCODE_DATA_DIR": tmp}):
                kron_ws = SimpleNamespace(root_path=str(settings.BASE_DIR), pk=8888)
                sync_workspace_index(kron_ws)

                repomap = build_repo_map(
                    kron_ws,
                    max_map_tokens=1024,
                    focus_files=["apps/projects/context_engine/index_store.py"],
                )
                self.assertLessEqual(count_tokens(repomap.text), 1024)
                self.assertGreater(len(repomap.included_files), 8)
                self.assertIn("apps/projects/context_engine/scanner.py", repomap.included_files)
                self.assertIn("apps/projects/context_engine/ast_indexer.py", repomap.included_files)
                self.assertIn("apps/projects/context_engine/dependency_graph.py", repomap.included_files)

                # Verificar ahorro > 85 % respecto al contenido fuente bruto de los archivos representados.
                raw_tokens = 0
                for rel in repomap.included_files:
                    candidate = Path(settings.BASE_DIR) / rel
                    if candidate.is_file():
                        raw_tokens += count_tokens(candidate.read_text(encoding="utf-8", errors="replace"))
                self.assertGreater(raw_tokens, 0)
                reduction_ratio = 1.0 - (repomap.token_count / raw_tokens)
                self.assertGreater(
                    reduction_ratio,
                    0.85,
                    f"Reducción de tokens insuficiente: {reduction_ratio:.2%} (esperado > 85 %).",
                )

                remove_workspace_index(kron_ws)
