"""Pruebas de búsqueda global, reemplazo multi-archivo atómico y parser de diagnósticos (`KC-05-T07`)."""

import io
import json
import os
from unittest import skipUnless
from unittest.mock import patch

from django.contrib.auth import get_user_model

from apps.audit.models import AuditEvent
from apps.projects import files, search_service
from apps.projects.services import WorkspaceService

from .test_editor_api import EditorApiTestCase


class _FakePopen:
    def __init__(self, lines, returncode=0):
        self.stdout = io.StringIO("".join(lines))
        self.stderr = io.StringIO("")
        self.returncode = returncode

    def wait(self, timeout=None):
        return self.returncode

    def poll(self):
        return self.returncode

    def kill(self):
        self.returncode = -9


class GlobalSearchTests(EditorApiTestCase):
    def search_api(self, expected=200, **params):
        return self.call("get", "search", expected, **params)

    def replace_api(self, expected=200, **body):
        return self.call("post", "replace", expected, **body)

    def test_search_respects_nested_gitignore_and_skips_internal_folders(self):
        self.write(".gitignore", b"*.log\nbuild/\n!importante.log\n")
        self.write("src/.gitignore", b"generado/\n!depurar.log\n")
        for name, text in (
            ("a.log", "objetivo"),
            ("importante.log", "objetivo en raiz"),
            ("build/out.js", "objetivo ignorado"),
            ("src/b.log", "objetivo ignorado"),
            ("src/depurar.log", "objetivo depurar"),
            ("src/generado/c.py", "objetivo generado"),
            ("src/main.py", "def objetivo():\n    return 'objetivo'\n"),
            (".git/config", "objetivo git"),
            ("node_modules/pkg/index.js", "objetivo npm"),
            ("__pycache__/x.pyc", "objetivo cache"),
            ("venv/lib/site.py", "objetivo venv"),
        ):
            self.write(name, text.encode("utf-8"))

        data = self.search_api(q="objetivo")
        self.assertEqual(data["total"], 4)
        self.assertEqual(data["file_count"], 3)
        self.assertEqual(data["scanned_files"], 5)  # 2 .gitignore + 3 archivos permitidos
        self.assertFalse(data["truncated"])
        found_files = [(item["file"], item["line_number"]) for item in data["matches"]]
        self.assertEqual(
            found_files,
            [
                ("importante.log", 1),
                ("src/depurar.log", 1),
                ("src/main.py", 1),
                ("src/main.py", 2),
            ],
        )
        # `WorkspaceService.search_text` delega en el nuevo motor sin listas obsoletas.
        legacy = WorkspaceService.search_text(self.workspace, "objetivo")
        self.assertEqual([row["file"] for row in legacy], [row["file"] for row in data["matches"]])

    def test_search_excludes_secrets_external_symlinks_and_junctions(self):
        outside = self.base / "fuera"
        outside.mkdir()
        (outside / "secreto.txt").write_text("clave_buscada", encoding="utf-8")
        self.write(".env", b"CLAVE=clave_buscada\n")
        self.write(".env.example", b"CLAVE=clave_buscada\n")
        self.write("certs/server.key", b"clave_buscada\n")
        self.write("id_rsa_deploy", b"clave_buscada\n")
        self.write("src/ok.py", b"# clave_buscada\n")

        try:
            (self.root / "enlace_fuera.txt").symlink_to(outside / "secreto.txt")
            (self.root / "enlace_env.txt").symlink_to(self.root / ".env")
            (self.root / "carpeta_fuera").symlink_to(outside, target_is_directory=True)
        except OSError as exc:
            if getattr(exc, "winerror", None) != 1314:
                raise

        data = self.search_api(q="clave_buscada")
        self.assertEqual([row["file"] for row in data["matches"]], [".env.example", "src/ok.py"])

    @skipUnless(os.name == "nt", "Las junctions son específicas de Windows.")
    def test_search_does_not_follow_windows_junctions(self):
        from _winapi import CreateJunction

        outside = self.base / "externo"
        outside.mkdir()
        (outside / "fuga.py").write_text("token_unico", encoding="utf-8")
        self.write("local.py", b"token_unico\n")
        junction = self.root / "salto"
        try:
            CreateJunction(str(outside), str(junction))
        except PermissionError:
            self.skipTest("El entorno no concede permiso para crear junctions.")
        self.addCleanup(junction.rmdir)
        data = self.search_api(q="token_unico")
        self.assertEqual([row["file"] for row in data["matches"]], ["local.py"])

    def test_search_supports_case_sensitive_regex_and_glob_filters(self):
        self.write("src/orders.py", b"def TotalPedido(items):\n    return totalpedido(items)\n")
        self.write("tests/test_orders.py", b"def test_total():\n    assert TotalPedido([]) == 0\n")
        self.write("README.md", b"TotalPedido documentado\n")

        insensitive = self.search_api(q="TotalPedido")
        self.assertEqual(insensitive["total"], 4)

        sensitive = self.search_api(q="TotalPedido", case="true")
        self.assertEqual(sensitive["total"], 3)
        self.assertEqual(
            [(m["file"], m["line_number"], m["column"]) for m in sensitive["matches"]],
            [("README.md", 1, 1), ("src/orders.py", 1, 5), ("tests/test_orders.py", 2, 12)],
        )

        filtered = self.search_api(q=r"def\s+\w+\(", regex="true", glob="*.py, !tests/**")
        self.assertEqual(filtered["total"], 1)
        self.assertEqual(filtered["scanned_files"], 1)
        self.assertEqual(filtered["matches"][0]["file"], "src/orders.py")

    def test_search_reports_exact_truncation_and_totals(self):
        lines = "\n".join(f"valor_{i} = needle" for i in range(12)) + "\n"
        self.write("a.py", lines.encode("utf-8"))
        self.write("b.py", lines.encode("utf-8"))

        result = search_service.search(self.workspace, "needle", limit=5, prefer_ripgrep=False)
        self.assertEqual(result["total"], 24)
        self.assertEqual(result["file_count"], 2)
        self.assertEqual(result["scanned_files"], 2)
        self.assertEqual(len(result["matches"]), 5)
        self.assertTrue(result["truncated"])

    def test_search_rejects_invalid_regex_and_mitigates_redos_timeout(self):
        self.write("a.py", b"contenido\n")
        bad = self.search_api(422, q="(sin_cerrar", regex="true")
        self.assertEqual(bad["code"], "invalid_regex")

        empty = self.search_api(400, q="")
        self.assertEqual(empty["code"], "invalid")

        # Backtracking exponencial acotado (~0.15 s) con timeout estricto de 5 ms.
        self.write("lento.txt", ("a" * 24 + "!\n").encode("utf-8"))
        with self.assertRaises(files.FileOperationError) as ctx:
            search_service.search(
                self.workspace,
                r"(a+)+b",
                regex=True,
                timeout=0.005,
                prefer_ripgrep=False,
            )
        self.assertEqual((ctx.exception.code, ctx.exception.status), ("timeout", 408))

    def test_search_handles_windows_1252_utf16_and_skips_binaries(self):
        self.write("antiguo.txt", "año = 2026\n".encode("cp1252"))
        self.write("utf16.txt", b"\xff\xfe" + "año = 2026\n".encode("utf-16-le"))
        self.write("imagen.bin", b"\x89PNG\x00\x00" + "año".encode("utf-8"))

        data = self.search_api(q="año")
        self.assertEqual([m["file"] for m in data["matches"]], ["antiguo.txt", "utf16.txt"])
        self.assertEqual(data["scanned_files"], 2)

    def test_ripgrep_engine_enforces_shell_false_no_follow_and_canonical_allowlist(self):
        self.write("src/app.py", b"hola mundo\n")
        self.write(".env", b"hola secreto\n")

        events = [
            json.dumps({
                "type": "match",
                "data": {
                    "path": {"text": "./src/app.py"},
                    "lines": {"text": "hola mundo\n"},
                    "line_number": 1,
                    "submatches": [{"start": 5, "end": 10}],
                },
            }) + "\n",
            # Incluso si rg devolviera un archivo sensible por `--hidden`, el filtro canónico lo descarta.
            json.dumps({
                "type": "match",
                "data": {
                    "path": {"text": ".env"},
                    "lines": {"text": "hola secreto\n"},
                    "line_number": 1,
                    "submatches": [{"start": 0, "end": 4}],
                },
            }) + "\n",
        ]
        captured = {}

        def fake_popen(argv, **kwargs):
            captured["argv"] = argv
            captured["kwargs"] = kwargs
            return _FakePopen(events, returncode=0)

        with patch.object(search_service, "_rg_executable", return_value="/usr/bin/rg"), patch(
            "apps.projects.search_service.subprocess.Popen", side_effect=fake_popen
        ):
            result = search_service.search(self.workspace, "mundo", prefer_ripgrep=True)

        self.assertEqual(result["engine"], "ripgrep")
        self.assertFalse(captured["kwargs"]["shell"])
        self.assertIn("--no-follow", captured["argv"])
        self.assertIn("--no-config", captured["argv"])
        self.assertIn("--fixed-strings", captured["argv"])
        self.assertEqual(result["total"], 1)
        self.assertEqual(result["matches"][0]["file"], "src/app.py")
        self.assertEqual(result["matches"][0]["column"], 6)


class GlobalReplaceTests(EditorApiTestCase):
    def test_preview_and_detail_do_not_modify_files(self):
        self.write("a.py", b"total = calcular_viejo(1)\n")
        self.write("b.py", b"x = calcular_viejo(2)\ny = calcular_viejo(3)\n")
        self.write(".env", b"SECRETO=calcular_viejo(9)\n")

        preview = self.call(
            "post",
            "replace",
            200,
            query=r"calcular_viejo\((\d+)\)",
            replacement="calcular_nuevo($1)",
            regex=True,
            dry_run=True,
        )
        self.assertEqual(preview["file_count"], 2)
        self.assertEqual(preview["total_replacements"], 3)
        self.assertEqual([item["path"] for item in preview["files"]], ["a.py", "b.py"])
        self.assertEqual(preview["files"][0]["samples"][0]["after"], "total = calcular_nuevo(1)")
        self.assertIn(b"calcular_viejo", (self.root / "a.py").read_bytes())

        detail = self.call(
            "post",
            "replace",
            200,
            query=r"calcular_viejo\((\d+)\)",
            replacement="calcular_nuevo($1)",
            regex=True,
            dry_run=True,
            detail_path="b.py",
        )["detail"]
        self.assertEqual(detail["replacements"], 2)
        self.assertEqual(detail["modified"], "x = calcular_nuevo(2)\ny = calcular_nuevo(3)\n")

    def test_apply_replace_preserves_encoding_and_eol_and_records_audit(self):
        self.write("unix.py", b"nombre = 'viejo'\n")
        self.write("win.txt", b"linea uno viejo\r\nlinea dos viejo\r\n")
        self.write("cp1252.txt", "año viejo\n".encode("cp1252"))

        preview = self.call(
            "post", "replace", 200, query="viejo", replacement="nuevo", dry_run=True,
        )
        targets = [{"path": item["path"], "etag": item["etag"]} for item in preview["files"]]

        applied = self.call(
            "post",
            "replace",
            200,
            query="viejo",
            replacement="nuevo",
            dry_run=False,
            targets=targets,
        )
        self.assertEqual(applied["replaced_files"], 3)
        self.assertEqual(applied["total_replacements"], 4)
        self.assertEqual((self.root / "unix.py").read_bytes(), b"nombre = 'nuevo'\n")
        self.assertEqual((self.root / "win.txt").read_bytes(), b"linea uno nuevo\r\nlinea dos nuevo\r\n")
        self.assertEqual((self.root / "cp1252.txt").read_bytes(), "año nuevo\n".encode("cp1252"))
        self.assertEqual(self.leftovers(), [])
        self.assertTrue(
            AuditEvent.objects.filter(
                user=self.user, description__contains="Reemplazo global desde el editor en 3 archivos"
            ).exists()
        )

    def test_apply_replace_aborts_atomically_on_etag_conflict_or_encoding_error(self):
        self.write("primero.py", b"valor = 'antes'\n")
        self.write("segundo.py", b"valor = 'antes'\n")

        preview = self.call(
            "post", "replace", 200, query="antes", replacement="despues", dry_run=True,
        )
        targets = [{"path": item["path"], "etag": item["etag"]} for item in preview["files"]]

        # Modificación externa del segundo archivo antes de confirmar.
        self.write("segundo.py", b"valor = 'antes'  # editado fuera\n")
        conflict = self.call(
            "post",
            "replace",
            409,
            query="antes",
            replacement="despues",
            dry_run=False,
            targets=targets,
        )
        self.assertEqual(conflict["code"], "conflict")
        self.assertEqual(conflict["path"], "segundo.py")
        # El primer archivo permanece intacto.
        self.assertEqual((self.root / "primero.py").read_bytes(), b"valor = 'antes'\n")
        self.assertEqual(self.leftovers(), [])

        # Error de codificación en el segundo archivo tampoco altera el primero.
        self.write("cp1252.txt", "año antes\n".encode("cp1252"))
        preview2 = self.call(
            "post", "replace", 200, query="antes", replacement="日", dry_run=True,
        )
        targets2 = [{"path": item["path"], "etag": item["etag"]} for item in preview2["files"]]
        enc_err = self.call(
            "post", "replace", 422, query="antes", replacement="日", dry_run=False, targets=targets2,
        )
        self.assertEqual(enc_err["code"], "encoding")
        self.assertEqual((self.root / "primero.py").read_bytes(), b"valor = 'antes'\n")

    def test_replace_blocks_sensitive_and_git_files_and_checks_permissions(self):
        self.write(".env", b"TOKEN=abc\n")
        self.write(".git/config", b"abc\n")
        self.write("ok.txt", b"abc\n")

        for protected in (".env", ".git/config"):
            with self.subTest(protected=protected):
                err = self.call(
                    "post",
                    "replace",
                    403,
                    query="abc",
                    replacement="xyz",
                    dry_run=True,
                    detail_path=protected,
                )
                self.assertEqual(err["code"], "forbidden")
                err_apply = self.call(
                    "post",
                    "replace",
                    403,
                    query="abc",
                    replacement="xyz",
                    dry_run=False,
                    targets=[{"path": protected, "etag": "falso"}],
                )
                self.assertEqual(err_apply["code"], "forbidden")

        other = get_user_model().objects.create_user("ajeno")
        self.client.force_login(other)
        self.assertEqual(self.call("get", "search", 404, q="abc")["code"], "not_found")
        self.client.logout()
        self.assertEqual(self.call("get", "search", 401, q="abc")["code"], "login")


class DiagnosticsParserTests(EditorApiTestCase):
    def test_parses_tracebacks_pytest_and_linters_and_ignores_unrelated_output(self):
        self.write("src/orders.py", b"def total(items):\n    return sum(items)\n")
        self.write("web/app.ts", b"const x: number = 'a';\n")

        raw_output = "\n".join([
            "\x1b[31mTraceback (most recent call last):\x1b[0m",
            '  File "/usr/lib/python3.12/unittest/case.py", line 58, in testPartExecutor',
            f'  File "{self.root / "src" / "orders.py"}", line 2, in total',
            "    return sum(items)",
            "           ^^^^^^^^^^",
            "TypeError: unsupported operand type(s) for +: 'int' and 'NoneType'",
            "src/orders.py:1:5: F401 'os' imported but unused",
            "web/app.ts(1,7): error TS2322: Type 'string' is not assignable to type 'number'.",
            "echo src/orders.py:2",
        ])

        problems = search_service.parse_diagnostics(raw_output, self.workspace, source="tests")
        self.assertEqual(
            [(p["severity"], p["path"], p["line"], p["column"], p["code"]) for p in problems],
            [
                ("error", "src/orders.py", 2, 8, "TypeError"),
                ("error", "src/orders.py", 1, 5, "F401"),
                ("error", "web/app.ts", 1, 7, "TS2322"),
            ],
        )
