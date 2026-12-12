import ast
import importlib.util
import sys
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from django.test import SimpleTestCase

from apps.core.paths import bundle_root, bundled_static_root, is_frozen


ROOT = Path(__file__).resolve().parents[2]
SPEC = ROOT / "packaging" / "pyinstaller" / "kroncode.spec"


def _load_builder():
    spec = importlib.util.spec_from_file_location("kroncode_build_bundle", ROOT / "packaging" / "build_bundle.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


builder = _load_builder()


class FrozenPathTests(SimpleTestCase):
    def test_source_checkout_uses_the_repository(self):
        self.assertFalse(is_frozen())
        self.assertEqual(bundle_root(), ROOT)

    def test_frozen_bundle_uses_meipass(self):
        with TemporaryDirectory() as directory, patch.object(sys, "frozen", True, create=True), \
                patch.object(sys, "_MEIPASS", directory, create=True):
            self.assertTrue(is_frozen())
            self.assertEqual(bundle_root(), Path(directory).resolve())
            self.assertEqual(bundled_static_root(), Path(directory).resolve() / "staticfiles")


class BundleVerificationTests(SimpleTestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.bundle = Path(directory.name) / "KronCode"
        internal = self.bundle / "_internal"
        for required in builder.REQUIRED:
            target = internal / required
            if "." in target.name:
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_text("x", encoding="utf-8")
            else:
                target.mkdir(parents=True, exist_ok=True)
                (target / "purify.min.js").write_text("x", encoding="utf-8")
        (self.bundle / builder.EXECUTABLE).write_bytes(b"MZ")

    def test_clean_bundle_produces_a_size_report(self):
        report = builder.verify(self.bundle)
        self.assertEqual(report["files"], len(builder.REQUIRED) + 1)
        self.assertGreater(report["compressed_bytes"], 0)
        self.assertTrue(report["largest_entries"])

    def test_user_data_secrets_and_models_are_rejected(self):
        for relative in (
            ".env", "_internal/.env.local", "_internal/db.sqlite3", "_internal/kroncode.sqlite3",
            "_internal/kroncode.sqlite3-wal", "_internal/kroncode.sqlite3.bak-0.2.0", "_internal/x/modelo.GGUF",
            "_internal/config/django-secret-key", "_internal/desktop.toml", "_internal/models/a.bin",
        ):
            with self.subTest(relative=relative):
                path = self.bundle / relative
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes(b"x")
                try:
                    with self.assertRaisesRegex(builder.BundleError, "prohibido"):
                        builder.verify(self.bundle)
                finally:
                    path.unlink()

    def test_only_the_public_ca_bundle_is_an_accepted_pem(self):
        public, private = b"-----BEGIN CERTIFICATE-----", b"-----BEGIN PRIVATE KEY-----"
        for relative, content, accepted in (
            (builder.CA_BUNDLE, public, True), (builder.CA_BUNDLE, public + private, False),
            ("_internal/cacert.pem", public, False), ("_internal/certifi/otra.pem", public, False),
        ):
            with self.subTest(relative=relative, accepted=accepted):
                path = self.bundle / relative
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes(content)
                try:
                    if accepted:
                        builder.verify(self.bundle)
                    else:
                        with self.assertRaisesRegex(builder.BundleError, "prohibido"):
                            builder.verify(self.bundle)
                finally:
                    path.unlink()

    def test_missing_static_assets_are_rejected(self):
        (self.bundle / "_internal" / "staticfiles" / "css" / "kroncode.css").unlink()
        with self.assertRaisesRegex(builder.BundleError, "css/kroncode.css"):
            builder.verify(self.bundle)

    def test_build_environment_ignores_developer_variables(self):
        with patch.dict("os.environ", {"LLM_MODEL_PATH": "C:/modelo.gguf", "DJANGO_DEBUG": "true"}):
            env = builder._build_environment(Path("datos"))
        self.assertNotIn("LLM_MODEL_PATH", env)
        self.assertNotIn("DJANGO_DEBUG", env)
        self.assertEqual(env["PYTHONHASHSEED"], "0")


class SpecTests(SimpleTestCase):
    def test_spec_is_onedir_windowed_and_excludes_test_and_model_runtimes(self):
        tree = ast.parse(SPEC.read_text(encoding="utf-8"))
        calls = {node.func.id: node for node in ast.walk(tree)
                 if isinstance(node, ast.Call) and isinstance(node.func, ast.Name)}
        self.assertIn("COLLECT", calls)
        exe = {keyword.arg: keyword.value for keyword in calls["EXE"].keywords}
        self.assertTrue(ast.literal_eval(exe["exclude_binaries"]))
        self.assertFalse(ast.literal_eval(exe["console"]))
        self.assertEqual(ast.literal_eval(exe["name"]), "KronCode")
        excludes = next(
            node.value for node in tree.body
            if isinstance(node, ast.Assign) and getattr(node.targets[0], "id", None) == "excludes"
        )
        names = {element.value for element in excludes.elts}
        self.assertTrue({"llama_cpp", "tests", "PyInstaller"} <= names)

    def test_django_hook_is_replaced_so_no_repository_database_is_copied(self):
        tree = ast.parse(SPEC.read_text(encoding="utf-8"))
        analysis = next(node for node in ast.walk(tree)
                        if isinstance(node, ast.Call) and getattr(node.func, "id", None) == "Analysis")
        hookspath = next(keyword.value for keyword in analysis.keywords if keyword.arg == "hookspath")
        self.assertIn("hooks", ast.unparse(hookspath))
        hook = {}
        exec((SPEC.parent / "hooks" / "hook-django.py").read_text(encoding="utf-8"), hook)
        self.assertEqual((hook["datas"], hook["hiddenimports"]), ([], []))
