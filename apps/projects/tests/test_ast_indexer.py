"""Pruebas unitarias y de integración del indexador AST Tree-sitter y grafo de dependencias (`KC-06-T03`)."""

import os
from pathlib import Path
import socket
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import patch

from django.conf import settings
from django.test import SimpleTestCase

from apps.projects.context_engine import (
    MAX_AST_LINE_CHARS,
    get_ast_chunks,
    get_dependency_graph,
    get_file_neighbors,
    get_file_outline,
    get_index_stats,
    index_file_ast,
    remove_workspace_index,
    search_symbols,
    sync_paths,
    sync_workspace_index,
)


class _IsolatedASTWorkspaceMixin:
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


class PythonAndSecurityASTTests(_IsolatedASTWorkspaceMixin, SimpleTestCase):
    def test_python_symbols_signatures_docstrings_lines_and_zero_execution(self):
        # Incluye una bomba en tiempo de importación para demostrar que jamás se importa ni ejecuta.
        code = "\n".join([
            'raise RuntimeError("JAMAS_EJECUTAR_AL_INDEXAR")',
            "",
            'INTERNAL_TOKEN_LABEL: str = "valor_literal_no_incluido_en_firma"',
            "MAX_RETRIES = 5",
            "",
            "@router.post('/api/v1/billing/charge')",
            "async def charge_customer(account_id: int, note: str = 'valor_largo_ocultado_en_firma_12345') -> dict:",
            '    """Procesa un cargo asíncrono sobre la cuenta indicada."""',
            "    return {'ok': True}",
            "",
            "class PaymentProcessor(BaseProcessor):",
            '    """Motor principal de pagos."""',
            "",
            "    def validate_amount(self, cents: int) -> bool:",
            '        """Valida que el monto sea positivo."""',
            "        return cents > 0",
        ]) + "\n"
        self.write_text("billing/service.py", code)
        sync_workspace_index(self.workspace)

        outline = get_file_outline(self.workspace, "billing/service.py")
        by_qual = {s.qualified_name: s for s in outline}

        self.assertIn("INTERNAL_TOKEN_LABEL", by_qual)
        self.assertEqual(by_qual["INTERNAL_TOKEN_LABEL"].kind, "constant")
        self.assertNotIn("valor_literal_no_incluido_en_firma", by_qual["INTERNAL_TOKEN_LABEL"].signature)

        self.assertIn("charge_customer", by_qual)
        fn_sym = by_qual["charge_customer"]
        self.assertEqual(fn_sym.kind, "function")
        self.assertEqual(fn_sym.start_line, 6)
        self.assertEqual(fn_sym.end_line, 9)
        self.assertIn("async def charge_customer", fn_sym.signature)
        self.assertIn("-> dict:", fn_sym.signature)
        self.assertNotIn("valor_largo_ocultado_en_firma_12345", fn_sym.signature)
        self.assertEqual(fn_sym.docstring, "Procesa un cargo asíncrono sobre la cuenta indicada.")

        self.assertIn("POST:/api/v1/billing/charge", by_qual)
        ep_sym = by_qual["POST:/api/v1/billing/charge"]
        self.assertEqual(ep_sym.kind, "endpoint")
        self.assertEqual(ep_sym.metadata["method"], "POST")

        cls_sym = by_qual["PaymentProcessor"]
        self.assertEqual(cls_sym.kind, "class")
        self.assertEqual(cls_sym.signature, "class PaymentProcessor(BaseProcessor):")
        self.assertEqual(cls_sym.docstring, "Motor principal de pagos.")
        self.assertEqual((cls_sym.start_line, cls_sym.end_line), (11, 16))

        meth_sym = by_qual["PaymentProcessor.validate_amount"]
        self.assertEqual(meth_sym.kind, "method")
        self.assertEqual(meth_sym.parent_name, "PaymentProcessor")
        self.assertEqual((meth_sym.start_line, meth_sym.end_line), (14, 16))


class JavaScriptTypeScriptAndWebBridgeTests(_IsolatedASTWorkspaceMixin, SimpleTestCase):
    def test_typescript_declarations_iife_and_route_calls(self):
        self.write_text(
            "frontend/types.ts",
            "\n".join([
                "export interface OrderPayload { id: string; total: number; }",
                "export type OrderId = string;",
                "export enum OrderStatus { Pending, Paid }",
                "/** Formatea el total para la vista. */",
                "export const formatOrder = (item: OrderPayload): string => `${item.total}`;",
                "export class OrderClient {",
                "  async submit(id: OrderId): Promise<void> {",
                "    await fetch(`/api/orders/${id}/confirm/`);",
                "  }",
                "}",
            ]) + "\n",
        )
        self.write_text(
            "static/js/legacy_panel.js",
            "\n".join([
                "(function () {",
                "  'use strict';",
                "  function openOrderDrawer(orderId) {",
                "    return fetch('/api/orders/' + orderId);",
                "  }",
                "  window.openOrderDrawer = openOrderDrawer;",
                "})();",
            ]) + "\n",
        )
        sync_workspace_index(self.workspace)

        ts_syms = {s.qualified_name: s for s in get_file_outline(self.workspace, "frontend/types.ts")}
        self.assertEqual(ts_syms["OrderPayload"].kind, "interface")
        self.assertEqual(ts_syms["OrderId"].kind, "type")
        self.assertEqual(ts_syms["OrderStatus"].kind, "enum")
        self.assertEqual(ts_syms["formatOrder"].kind, "function")
        self.assertEqual(ts_syms["formatOrder"].docstring, "Formatea el total para la vista.")
        self.assertEqual(ts_syms["OrderClient"].kind, "class")
        self.assertEqual(ts_syms["OrderClient.submit"].kind, "method")
        self.assertIn("fetch:/api/orders/{param}/confirm/", ts_syms)

        iife_syms = {s.qualified_name: s for s in get_file_outline(self.workspace, "static/js/legacy_panel.js")}
        self.assertIn("openOrderDrawer", iife_syms)
        self.assertEqual(iife_syms["openOrderDrawer"].kind, "function")

    def test_django_frontend_to_backend_full_dependency_graph(self):
        self.write_text(
            "config/urls.py",
            "\n".join([
                "from django.urls import include, path",
                "urlpatterns = [",
                "    path('orders/', include('apps.orders.urls')),",
                "    path('api/orders/', include('apps.orders.api_urls')),",
                "]",
            ]) + "\n",
        )
        self.write_text(
            "apps/orders/models.py",
            "class Order:\n    pass\n",
        )
        self.write_text(
            "apps/orders/views.py",
            "\n".join([
                "from django.shortcuts import render",
                "from .models import Order",
                "def order_detail(request, pk):",
                "    return render(request, 'orders/detail.html', {'pk': pk})",
            ]) + "\n",
        )
        self.write_text(
            "apps/orders/api.py",
            "\n".join([
                "from .models import Order",
                "def confirm_order(request, pk):",
                "    return {'confirmed': pk}",
            ]) + "\n",
        )
        self.write_text(
            "apps/orders/urls.py",
            "\n".join([
                "from django.urls import path",
                "from . import views",
                "urlpatterns = [",
                "    path('<int:pk>/', views.order_detail, name='order_detail'),",
                "]",
            ]) + "\n",
        )
        self.write_text(
            "apps/orders/api_urls.py",
            "\n".join([
                "from django.urls import path",
                "from . import api",
                "urlpatterns = [",
                "    path('<int:pk>/confirm/', api.confirm_order, name='order_confirm'),",
                "]",
            ]) + "\n",
        )
        self.write_text(
            "templates/base/layout.html",
            "<!doctype html><html><body>{% block main %}{% endblock %}</body></html>\n",
        )
        self.write_text(
            "templates/orders/detail.html",
            "\n".join([
                "{% extends 'base/layout.html' %}",
                "{% block main %}",
                "<a href=\"{% url 'order_detail' pk %}\">Ver</a>",
                "<script src=\"{% static 'js/orders.js' %}\"></script>",
                "{% endblock %}",
            ]) + "\n",
        )
        self.write_text(
            "static/js/orders.js",
            "\n".join([
                "import { formatCurrency } from './currency';",
                "export async function confirmOrder(id) {",
                "  return fetch(`/api/orders/${id}/confirm/`, { method: 'POST' });",
                "}",
            ]) + "\n",
        )
        self.write_text(
            "static/js/currency.js",
            "export function formatCurrency(v) { return String(v); }\n",
        )

        sync_workspace_index(self.workspace)

        # 1. `views.py` -> importa `models.py` y renderiza `templates/orders/detail.html`; es invocado por `urls.py` y la plantilla.
        views_nb = get_file_neighbors(self.workspace, "apps/orders/views.py")
        self.assertEqual(
            {n.rel_path for n in views_nb.outgoing},
            {"apps/orders/models.py", "templates/orders/detail.html"},
        )
        self.assertIn("apps/orders/urls.py", {n.rel_path for n in views_nb.incoming})
        self.assertIn("templates/orders/detail.html", {n.rel_path for n in views_nb.incoming})

        # 2. `templates/orders/detail.html` -> extiende `layout.html`, carga `static/js/orders.js` y referencia `order_detail`.
        tpl_nb = get_file_neighbors(self.workspace, "templates/orders/detail.html")
        tpl_out = {n.rel_path for n in tpl_nb.outgoing}
        self.assertIn("templates/base/layout.html", tpl_out)
        self.assertIn("static/js/orders.js", tpl_out)
        self.assertIn("apps/orders/views.py", tpl_out)
        tpl_blocks = search_symbols(self.workspace, "main", kind="template_block", rel_path="templates/orders/detail.html")
        self.assertEqual(len(tpl_blocks), 1)
        self.assertEqual((tpl_blocks[0].start_line, tpl_blocks[0].end_line), (2, 5))

        # 3. `static/js/orders.js` -> importa `./currency` (`static/js/currency.js`) y llama vía `fetch` a `api_urls.py` / `api.py`.
        js_nb = get_file_neighbors(self.workspace, "static/js/orders.js")
        js_out = {n.rel_path for n in js_nb.outgoing}
        self.assertIn("static/js/currency.js", js_out)
        self.assertIn("apps/orders/api.py", js_out)
        self.assertIn("apps/orders/api_urls.py", js_out)


class PolyglotResilienceAndChunkingTests(_IsolatedASTWorkspaceMixin, SimpleTestCase):
    def test_polyglot_rust_go_java_cpp_sql_css_and_json_extraction(self):
        self.write_text(
            "src/lib.rs",
            "pub mod engine;\nuse crate::engine::Runner;\npub fn boot() {}\n",
        )
        self.write_text(
            "src/engine.rs",
            "\n".join([
                "/// Ejecutor nativo.",
                "pub struct Runner { pub workers: usize }",
                "pub trait Executable { fn execute(&self); }",
                "impl Runner {",
                "    pub fn new(workers: usize) -> Self { Self { workers } }",
                "}",
            ]) + "\n",
        )
        self.write_text(
            "internal/store/repo.go",
            "package store\ntype Store struct{}\nfunc (s *Store) Save(key string) error { return nil }\n",
        )
        self.write_text(
            "cmd/app/main.go",
            'package main\nimport "github.com/kron/demo/internal/store"\nfunc main() {}\n',
        )
        self.write_text(
            "src/main/java/com/kron/UserApi.java",
            "\n".join([
                "package com.kron;",
                "public class UserApi {",
                '    @GetMapping("/api/users")',
                "    public String listUsers() { return \"ok\"; }",
                "}",
            ]) + "\n",
        )
        self.write_text("include/calc.hpp", "namespace kron { class Calc { public: int add(int a, int b); }; }\n")
        self.write_text(
            "src/calc.cpp",
            '#include "calc.hpp"\nnamespace kron { int Calc::add(int a, int b) { return a + b; } }\n',
        )
        self.write_text(
            "db/schema.sql",
            "CREATE TABLE accounts (id INTEGER PRIMARY KEY);\nCREATE INDEX idx_accounts_id ON accounts(id);\n",
        )
        self.write_text("styles/tokens.css", ":root { --brand: #b55239; }\n")
        self.write_text(
            "styles/app.css",
            '@import "tokens.css";\n@keyframes pulse { from { opacity: 0; } to { opacity: 1; } }\n.card { display: flex; }\n',
        )
        self.write_text("manifest.json", '{"name": "demo", "version": "1.0.0"}\n')

        sync_workspace_index(self.workspace)

        # Rust: símbolos y arista `src/lib.rs` -> `src/engine.rs`
        rs_syms = {s.qualified_name: s for s in get_file_outline(self.workspace, "src/engine.rs")}
        self.assertEqual(rs_syms["Runner"].kind, "struct")
        self.assertEqual(rs_syms["Runner"].docstring, "Ejecutor nativo.")
        self.assertEqual(rs_syms["Executable"].kind, "trait")
        self.assertEqual(rs_syms["Runner::new"].kind, "method")
        self.assertIn("src/engine.rs", get_file_neighbors(self.workspace, "src/lib.rs").all_paths)

        # Go: método con receptor y resolución de paquete interno
        go_syms = {s.qualified_name: s for s in get_file_outline(self.workspace, "internal/store/repo.go")}
        self.assertEqual(go_syms["Store"].kind, "struct")
        self.assertEqual(go_syms["Store.Save"].kind, "method")
        self.assertIn("internal/store/repo.go", get_file_neighbors(self.workspace, "cmd/app/main.go").all_paths)

        # Java + Spring endpoint
        java_syms = {s.qualified_name: s for s in get_file_outline(self.workspace, "src/main/java/com/kron/UserApi.java")}
        self.assertIn("UserApi.listUsers", java_syms)
        self.assertIn("GET:/api/users", java_syms)

        # C++ `#include` y método cualificado
        cpp_syms = {s.qualified_name: s for s in get_file_outline(self.workspace, "src/calc.cpp")}
        self.assertIn("kron::Calc::add", cpp_syms)
        self.assertIn("include/calc.hpp", get_file_neighbors(self.workspace, "src/calc.cpp").all_paths)

        # SQL, CSS y JSON
        sql_syms = {s.qualified_name: s for s in get_file_outline(self.workspace, "db/schema.sql")}
        self.assertIn("table:accounts", sql_syms)
        self.assertIn("index:idx_accounts_id", sql_syms)

        css_syms = {s.qualified_name: s for s in get_file_outline(self.workspace, "styles/app.css")}
        self.assertIn(".card", css_syms)
        self.assertIn("@keyframes pulse", css_syms)
        self.assertIn("styles/tokens.css", get_file_neighbors(self.workspace, "styles/app.css").all_paths)

        json_syms = {s.name: s for s in get_file_outline(self.workspace, "manifest.json")}
        self.assertIn("name", json_syms)
        self.assertNotIn("demo", json_syms["name"].signature)

    def test_syntax_errors_mid_typing_still_extract_valid_symbols(self):
        broken_py = "\n".join([
            "def unfinished_call(a, b:",
            "    x = [1, 2",
            "",
            "class SurvivingEngine:",
            "    def run_safe(self) -> int:",
            "        return 42",
        ]) + "\n"
        broken_js = "\n".join([
            "function brokenHeader(x, {",
            "export function survivingHelper(v) {",
            "  return v * 2;",
            "}",
        ]) + "\n"
        res_py = index_file_ast("draft.py", broken_py)
        self.assertTrue(res_py.has_syntax_errors)
        py_map = {s.qualified_name: s for s in res_py.symbols}
        self.assertIn("SurvivingEngine", py_map)
        self.assertIn("SurvivingEngine.run_safe", py_map)
        self.assertEqual((py_map["SurvivingEngine"].start_line, py_map["SurvivingEngine"].end_line), (4, 6))
        self.assertEqual((py_map["SurvivingEngine.run_safe"].start_line, py_map["SurvivingEngine.run_safe"].end_line), (5, 6))

        res_js = index_file_ast("draft.js", broken_js)
        self.assertTrue(res_js.has_syntax_errors)
        js_map = {s.qualified_name: s for s in res_js.symbols}
        self.assertIn("survivingHelper", js_map)
        self.assertEqual((js_map["survivingHelper"].start_line, js_map["survivingHelper"].end_line), (2, 4))

    def test_offline_zero_network_calls_during_ast_indexing(self):
        self.write_text("app.py", "class OfflineNode:\n    def ping(self) -> str:\n        return 'pong'\n")
        self.write_text("ui.ts", "export function renderView(): void {}\n")
        self.write_text("index.html", "{% block body %}<script src=\"{% static 'ui.ts' %}\"></script>{% endblock %}\n")

        def forbid_network(*_args, **_kwargs):
            raise AssertionError("El indexador AST intentó abrir una conexión de red en modo offline.")

        with patch.object(socket, "create_connection", side_effect=forbid_network):
            report = sync_workspace_index(self.workspace)

        self.assertEqual(report.total_indexed, 3)
        self.assertEqual(
            [s.qualified_name for s in search_symbols(self.workspace, "OfflineNode")],
            ["OfflineNode", "OfflineNode.ping"],
        )
        self.assertEqual(len(search_symbols(self.workspace, "renderView")), 1)

    def test_syntactic_chunks_respect_method_boundaries_and_skip_oversized_lines(self):
        methods = []
        for idx in range(10):
            body_lines = [f"        step_{idx}_{k} = value + {k}" for k in range(10)]
            methods.append(
                f"    def process_stage_{idx}(self, value: int) -> int:\n"
                + "\n".join(body_lines)
                + f"\n        return step_{idx}_9\n"
            )
        large_class = "class PipelineRunner:\n    \"\"\"Clase extensa para probar chunking sintáctico.\"\"\"\n\n" + "\n".join(methods)
        self.write_text("pipeline.py", large_class)

        # Un archivo con una línea de > 10.000 caracteres debe omitirse del parseo AST sin colgarse.
        huge_line = "const DATA = '" + ("x" * (MAX_AST_LINE_CHARS + 500)) + "';\n"
        direct_huge = index_file_ast("huge_inline.js", huge_line)
        self.assertEqual(direct_huge.skipped_reason, "minified_or_long_line")
        self.assertEqual(direct_huge.symbols, ())

        sync_workspace_index(self.workspace)
        chunks = get_ast_chunks(self.workspace, "pipeline.py")
        self.assertGreater(len(chunks), 1)

        # Ningún método `def process_stage_X` debe quedar partido a la mitad entre dos chunks.
        for idx in range(10):
            header = f"def process_stage_{idx}("
            return_stmt = f"return step_{idx}_9"
            containing = [c for c in chunks if header in c.content]
            self.assertEqual(len(containing), 1, f"El método {idx} no apareció exactamente en 1 chunk.")
            self.assertIn(return_stmt, containing[0].content, f"El método {idx} fue cortado a la mitad.")

        # Si editamos sólo `process_stage_9`, el hash SHA-256 del primer chunk permanece idéntico.
        first_sha_before = chunks[0].content_sha256
        updated_code = large_class.replace("return step_9_9", "return step_9_9 + 100")
        self.write_text("pipeline.py", updated_code)
        sync_paths(self.workspace, ["pipeline.py"])
        chunks_after = get_ast_chunks(self.workspace, "pipeline.py")
        self.assertEqual(chunks_after[0].content_sha256, first_sha_before)

    def test_cyclic_imports_late_file_creation_and_privacy_cascade_purge(self):
        self.write_text("cycle/a.py", "from .b import B\nfrom .future_mod import Future\nclass A:\n    pass\n")
        self.write_text("cycle/b.py", "from .c import C\nclass B:\n    pass\n")
        self.write_text("cycle/c.py", "from .a import A\nclass C:\n    pass\n")
        sync_workspace_index(self.workspace)

        # Ciclos A -> B -> C -> A a profundidad 5 terminan sin recursión infinita.
        nb_a = get_file_neighbors(self.workspace, "cycle/a.py", depth=5)
        self.assertEqual({n.rel_path for n in nb_a.outgoing}, {"cycle/b.py", "cycle/c.py"})

        # Crear `cycle/future_mod.py` después resuelve automáticamente la arista pendiente de `cycle/a.py`.
        future_file = self.write_text("cycle/future_mod.py", "class Future:\n    pass\n")
        sync_paths(self.workspace, ["cycle/future_mod.py"])
        self.assertIn("cycle/future_mod.py", get_file_neighbors(self.workspace, "cycle/a.py").all_paths)
        self.assertEqual(len(search_symbols(self.workspace, "Future")), 1)

        # Si `future_mod.py` pasa a contener un secreto bloqueado por `PrivacyGuard`, se purgan símbolos, chunks y aristas.
        canary = "sk-proj-" + "K9m8N7b6V5c4X3z2L1k0J9h8G7f6"
        future_file.write_text(f"API_SECRET = '{canary}'\nclass Future:\n    pass\n", encoding="utf-8")
        sync_paths(self.workspace, ["cycle/future_mod.py"])

        self.assertEqual(search_symbols(self.workspace, "Future"), [])
        self.assertEqual(get_ast_chunks(self.workspace, "cycle/future_mod.py"), [])
        self.assertNotIn("cycle/future_mod.py", get_file_neighbors(self.workspace, "cycle/a.py").all_paths)


class KronCodeSelfIndexingIntegrationTests(SimpleTestCase):
    def test_indexes_kroncode_own_repository_symbols_endpoints_and_graph(self):
        with TemporaryDirectory() as tmp:
            with patch.dict(os.environ, {"KRONCODE_DATA_DIR": tmp}):
                kron_ws = SimpleNamespace(root_path=str(settings.BASE_DIR), pk=9999)
                self.addCleanup(lambda: None)
                report = sync_workspace_index(kron_ws)
                stats = get_index_stats(kron_ws)

                self.assertGreater(report.total_indexed, 80)
                self.assertGreater(stats["code_symbols"], 300)
                self.assertGreater(stats["ast_chunks"], 80)
                self.assertGreater(stats["module_edges"], 100)

                scanner_hits = search_symbols(kron_ws, "WorkspaceScanner", kind="class")
                self.assertTrue(
                    any(s.rel_path == "apps/projects/context_engine/scanner.py" for s in scanner_hits)
                )

                gateway_hits = search_symbols(kron_ws, "InferenceGateway", kind="class")
                self.assertTrue(
                    any(s.rel_path == "apps/inference/gateway.py" for s in gateway_hits)
                )

                idx_neighbors = get_file_neighbors(kron_ws, "apps/projects/context_engine/index_store.py")
                idx_out = {n.rel_path for n in idx_neighbors.outgoing}
                self.assertIn("apps/projects/context_engine/scanner.py", idx_out)
                self.assertIn("apps/projects/context_engine/ast_indexer.py", idx_out)
                self.assertIn("apps/projects/context_engine/dependency_graph.py", idx_out)

                proj_views_nb = get_file_neighbors(kron_ws, "apps/projects/views.py")
                self.assertIn(
                    "templates/ide/workspace.html",
                    {n.rel_path for n in proj_views_nb.outgoing},
                )

                graph = get_dependency_graph(kron_ws)
                self.assertGreater(len(graph.nodes), 80)
                self.assertGreater(len(graph.edges), 100)

                remove_workspace_index(kron_ws)
