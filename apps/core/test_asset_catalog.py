import json
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from django.conf import settings
from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import SimpleTestCase, override_settings
from pydantic import ValidationError

from apps.core.asset_catalog import CATALOG_PATH, METADATA_PATH, render_catalog
from apps.core.asset_catalog_schema import AssetCatalog


class AssetCatalogTests(SimpleTestCase):
    def test_catalog_is_reproducible_and_reflects_runtime_registration(self):
        content = render_catalog(settings.BASE_DIR)
        self.assertEqual(content, render_catalog(settings.BASE_DIR))
        self.assertNotIn(b"\r", content)
        catalog = AssetCatalog.model_validate_json(content)
        self.assertIn("apps.accounts", [app.id for app in catalog.assets.apps])
        self.assertIn("UserPreferences", [model.name for model in catalog.assets.models])
        self.assertIn("generate_asset_catalog", [command.id for command in catalog.assets.commands])
        tools = {tool.name: tool for tool in catalog.assets.tools}
        self.assertTrue(tools["replace_file_content"].mutating)
        self.assertTrue(tools["replace_file_content"].requires_approval)
        self.assertFalse(tools["read_file"].mutating)

    def test_schema_rejects_os_specific_paths(self):
        catalog = json.loads(render_catalog(settings.BASE_DIR))
        for path in ("C:\\repo\\templates\\index.html", "/templates/index.html", "docs/../private"):
            with self.subTest(path=path), self.assertRaises(ValidationError):
                catalog["assets"]["templates"] = [path]
                AssetCatalog.model_validate(catalog)

    def test_new_files_are_discovered_without_editing_the_generated_json(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            files = {
                METADATA_PATH: json.dumps({
                    "project": "KronCode", "slogan": "KronCode", "version": "test", "last_updated": "2026-12-11",
                    "applications": {}, "services": {}, "branding": {}, "documents": {}, "standalone_tests": {},
                }),
                "docs/roadmap/ROADMAP.md": (
                    "> **Etapa Actual:** **Etapa 1**\n> **Siguiente tarea ejecutable:** **`KC-01-T08`**\n"
                ),
                "static/vendor/manifest.json": '{"libraries":[]}',
                "templates/test/new.html": "<p>Ejemplo</p>",
                "docs/decisions/ADR-0001-example.md": "# ADR 0001: Una decisión\n",
                ".agents/skills/example/SKILL.md": "# A skill\n",
                "tests/test_example.py": "def test_something():\n    pass\n",
            }
            for name, content in files.items():
                path = root / name
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text(content, encoding="utf-8")
            with patch("apps.core.asset_catalog._project_apps", return_value=([], [])), patch(
                "apps.core.asset_catalog._tools", return_value=(),
            ):
                result = AssetCatalog.model_validate_json(render_catalog(root)).assets
        self.assertEqual(result.templates, ["templates/test/new.html"])
        self.assertEqual(result.decisions[0].title, "Una decisión")
        self.assertEqual(result.skills[0].id, "example")
        self.assertEqual(result.tests[0].path, "tests/test_example.py")
        self.assertEqual(result.tests[0].effective_test_count, 1)

    def test_check_rejects_missing_or_changed_output_without_rewriting_it(self):
        with TemporaryDirectory() as directory, override_settings(BASE_DIR=Path(directory)), patch(
            "apps.core.management.commands.generate_asset_catalog.render_catalog", return_value=b'{}\n',
        ):
            path = Path(directory) / CATALOG_PATH
            path.parent.mkdir(parents=True)
            with self.assertRaisesMessage(CommandError, "falta o está desactualizado"):
                call_command("generate_asset_catalog", check=True)
            self.assertFalse(path.exists())
            call_command("generate_asset_catalog", stdout=StringIO())
            call_command("generate_asset_catalog", check=True, stdout=StringIO())
            path.write_bytes(b"{}\r\n")
            with self.assertRaisesMessage(CommandError, "falta o está desactualizado"):
                call_command("generate_asset_catalog", check=True)
            self.assertEqual(path.read_bytes(), b"{}\r\n")
