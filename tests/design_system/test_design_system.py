"""Contrato del Kron Design System: tokens, componentes, catálogo e identidad."""

import importlib.util
import json
import re
from pathlib import Path

from django.conf import settings
from django.contrib.auth import get_user_model
from django.contrib.messages import constants
from django.contrib.messages.storage.base import Message
from django.template import Context, Template
from django.template.loader import render_to_string
from django.test import Client, SimpleTestCase, TestCase, override_settings
from django.urls import reverse

from desktop.recovery import RECOVERY_HTML, SPLASH_HTML


ROOT = Path(settings.BASE_DIR)
SCRIPT = ROOT / ".agents" / "skills" / "kron-design-system" / "scripts" / "kds.py"
spec = importlib.util.spec_from_file_location("kds", SCRIPT)
kds = importlib.util.module_from_spec(spec)
spec.loader.exec_module(kds)


class DesignSystemTests(SimpleTestCase):
    def test_the_whole_frontend_follows_the_system(self):
        self.assertEqual(kds.check(), [])

    def test_index_loads_every_component_and_no_reserved_pattern(self):
        base = ROOT / "static" / "kds"
        imported = set(re.findall(r'@import url\("([^"]+)"\)', (base / "index.css").read_text(encoding="utf-8")))
        components = {
            path.relative_to(base).as_posix() for path in base.rglob("*.css")
            if path.name != "index.css" and path.parent.name != "patterns"
        }
        self.assertEqual(imported, components)

    def test_desktop_fallback_pages_use_system_colors(self):
        tokens = (ROOT / "static" / "kds" / "tokens" / "primitives.css").read_text(encoding="utf-8")
        tokens += (ROOT / "static" / "css" / "brand.css").read_text(encoding="utf-8")
        for page in (SPLASH_HTML, RECOVERY_HTML):
            colors = set(re.findall(r"#[0-9a-f]{6}\b", page))
            self.assertTrue(colors)
            self.assertEqual(colors - set(re.findall(r"#[0-9a-f]{6}\b", tokens)), set())

    def test_manifest_and_browser_chrome_match_the_dark_background(self):
        dark = json.loads((ROOT / "static" / "kds" / "tokens" / "tokens.json").read_text(encoding="utf-8"))["dark"]["kron-bg"]
        manifest = json.loads((ROOT / "static" / "manifest.webmanifest").read_text(encoding="utf-8"))
        self.assertEqual({manifest["theme_color"], manifest["background_color"]}, {dark})
        self.assertIn(f'content="{dark}"', render_to_string("base/_head.html"))


class ComponentTests(SimpleTestCase):
    def render(self, source, **context):
        return Template("{% load kron %}" + source).render(Context(context))

    def test_icons_are_decorative_unless_labelled(self):
        self.assertIn('aria-hidden="true"', self.render('{% icon "folder" "sm" %}'))
        labelled = self.render('{% icon "folder" label=text %}', text='<script>"')
        self.assertIn('role="img"', labelled)
        self.assertNotIn("<script>", labelled)

    def test_components_escape_user_content(self):
        hostile = "<img src=x onerror=alert(1)>"
        for template in ("toast", "empty"):
            html = render_to_string(f"components/{template}.html", {
                "tone": "info", "text": hostile, "title": hostile, "icon": "info",
            })
            self.assertNotIn("<img", html)
        self.assertNotIn("<img", self.render("<pre>{{ value|pretty_json }}</pre>", value={"path": hostile}))

    def test_errors_are_announced_and_other_notices_are_not_urgent(self):
        self.assertIn('role="alert"', render_to_string("components/toast.html", {"tone": "error", "text": "x"}))
        self.assertIn('role="status"', render_to_string("components/toast.html", {"tone": "success", "text": "x"}))

    def test_unknown_message_levels_fall_back_to_info(self):
        render = lambda level: self.render("{{ message|message_tone }}", message=Message(level, "x"))
        self.assertEqual(render(constants.ERROR), "error")
        self.assertEqual(render(constants.DEBUG), "info")


class CatalogTests(TestCase):
    def setUp(self):
        self.client = Client(headers={"host": "localhost", "origin": "http://localhost"})
        self.client.force_login(get_user_model().objects.create_user("design", password="x"))

    @override_settings(DESIGN_CATALOG=False)
    def test_catalog_does_not_exist_outside_development(self):
        self.assertEqual(self.client.get(reverse("design_catalog")).status_code, 404)

    @override_settings(DESIGN_CATALOG=True)
    def test_catalog_marks_reserved_patterns_as_planned(self):
        response = self.client.get(reverse("design_catalog"))
        self.assertContains(response, "Planificado · Etapa", count=3)
        self.client.logout()
        self.assertEqual(self.client.get(reverse("design_catalog")).status_code, 302)

    def test_form_errors_are_linked_to_their_field(self):
        response = self.client.post(reverse("project_list"), {"name": "", "root_path": ""})
        self.assertContains(response, 'id="id_name_error"')
        self.assertRegex(response.content.decode(), r'aria-describedby="[^"]*id_name_error')
