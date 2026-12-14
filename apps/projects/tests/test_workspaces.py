import os
import re
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest import skipUnless
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.contrib.staticfiles import finders
from django.test import Client, SimpleTestCase, TestCase
from django.urls import reverse

from apps.agents.models import AgentSession
from apps.audit.models import AuditEvent
from apps.models_registry.models import ModelRoleAssignment, ProviderConfig
from apps.projects.forms import LayoutForm
from apps.projects.models import Workspace
from apps.projects.services import CanonicalPathGuard, FileSystemException, WorkspaceService


class WorkspaceRegistrationTests(TestCase):
    def test_form_keeps_invalid_input_and_registers_only_valid_root(self):
        client = Client(headers={'host': 'localhost', 'origin': 'http://localhost'})
        user = get_user_model().objects.create_user(username='workspace')
        client.force_login(user)
        url = reverse('project_list')
        with TemporaryDirectory() as directory:
            root = Path(directory).resolve()
            missing = str(root / 'no-existe')
            invalid = client.post(url, {'name': 'Mi repositorio', 'root_path': missing})
            self.assertContains(invalid, 'data-reopen-dialog')
            self.assertContains(invalid, 'value="Mi repositorio"')
            self.assertContains(invalid, f'value="{missing}"')
            self.assertIn('root_path', invalid.context['form'].errors)
            self.assertFalse(Workspace.objects.exists())
            valid = client.post(url, {'name': 'Mi repositorio', 'root_path': str(root)})
            workspace = Workspace.objects.get(user=user)
            self.assertEqual(workspace.root_path, str(root))
            self.assertRedirects(valid, reverse('project_detail', args=[workspace.pk]))


class TestWorkspaceService(SimpleTestCase):
    def setUp(self):
        temporary = TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.base = Path(temporary.name).resolve()
        self.root = self.base / "workspace"
        self.root.mkdir()
        self.workspace = SimpleNamespace(root_path=str(self.root))

    def test_is_safe_path_valid(self):
        self.assertTrue(WorkspaceService.is_safe_path(self.root, self.root / "src/main.py"))
        
    def test_is_safe_path_invalid_traversal(self):
        self.assertFalse(WorkspaceService.is_safe_path(self.root, self.root / "../secret.txt"))
        
    def test_is_safe_path_invalid_prefix(self):
        self.assertFalse(WorkspaceService.is_safe_path(self.root, self.base / "workspace_other" / "file.txt"))

    def test_environment_example_is_visible_but_environment_file_is_protected(self):
        (self.root / ".env").write_text("needle", encoding="utf-8")
        (self.root / ".env.example").write_text("needle", encoding="utf-8")
        self.assertEqual([item["name"] for item in WorkspaceService.get_tree(self.workspace)], [".env.example"])
        self.assertEqual([item["file"] for item in WorkspaceService.search_text(self.workspace, "needle")], [".env.example"])

    def test_resolved_destination_must_stay_in_workspace(self):
        original_resolve = CanonicalPathGuard._resolve
        alias = self.root / "external"

        def resolve(path, *, strict=False):
            if path == alias:
                return self.base / "outside"
            return original_resolve(path, strict=strict)

        with patch.object(CanonicalPathGuard, "_resolve", side_effect=resolve):
            with self.assertRaises(FileSystemException):
                CanonicalPathGuard.resolve_in_workspace(self.workspace, "external")

    def test_symlink_and_sensitive_alias_are_blocked(self):
        outside = self.base / "outside.txt"
        outside.write_text("needle", encoding="utf-8")
        secret = self.root / ".env"
        secret.write_text("needle", encoding="utf-8")
        try:
            (self.root / "external.txt").symlink_to(outside)
            (self.root / "internal.txt").symlink_to(secret)
        except OSError as exc:
            if getattr(exc, "winerror", None) == 1314:
                self.skipTest("Windows no concede permiso para crear enlaces simbólicos.")
            raise
        for name in ("external.txt", "internal.txt"):
            with self.subTest(name=name), self.assertRaises(FileSystemException):
                CanonicalPathGuard.resolve_in_workspace(self.workspace, name)
        self.assertEqual(WorkspaceService.get_tree(self.workspace), [])
        self.assertEqual(WorkspaceService.search_text(self.workspace, "needle"), [])

    @skipUnless(os.name == "nt", "Las junctions son específicas de Windows.")
    def test_real_junction_cannot_escape_and_cannot_replace_workspace_root(self):
        from _winapi import CreateJunction

        outside = self.base / "outside"
        outside.mkdir()
        (outside / "file.txt").write_text("needle", encoding="utf-8")
        junction = self.root / "external"
        try:
            CreateJunction(str(outside), str(junction))
        except PermissionError:
            self.skipTest("El entorno no concede permiso para crear junctions.")
        self.addCleanup(junction.rmdir)
        self.assertFalse(CanonicalPathGuard.is_safe_path(self.root, junction / "file.txt"))
        self.assertEqual(WorkspaceService.search_text(self.workspace, "needle"), [])
        redirected = SimpleNamespace(root_path=str(junction))
        with self.assertRaises(FileSystemException):
            CanonicalPathGuard.workspace_root(redirected)


class WorkspaceIdeTests(TestCase):
    def setUp(self):
        temporary = TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name).resolve() / "repo"
        (self.root / "src" / "api & web").mkdir(parents=True)
        (self.root / "src" / "main.py").write_text("print('<b>needle</b>')\n", encoding="utf-8")
        self.client = Client(headers={"host": "localhost", "origin": "http://localhost"})
        User = get_user_model()
        self.user = User.objects.create_user("ide")
        self.other = User.objects.create_user("otra")
        self.client.force_login(self.user)
        self.workspace = Workspace.objects.create(user=self.user, name="Repo", root_path=str(self.root))
        self.url = reverse("project_detail", args=[self.workspace.pk])
        self.layout_url = reverse("project_layout", args=[self.workspace.pk])

    def page(self, query=""):
        response = self.client.get(self.url + query)
        self.assertEqual(response.status_code, 200)
        return response, response.content.decode()

    def element(self, html, identifier):
        match = re.search(rf'<[^>]*\sid="{identifier}"[^>]*>', html)
        self.assertIsNotNone(match, identifier)
        return match[0]

    def test_every_tab_controls_an_existing_labelled_panel(self):
        _, html = self.page()
        tabs = re.findall(r'<(?:a|button)[^>]*role="tab"[^>]*>', html)
        self.assertEqual(len(tabs), len(LayoutForm.VIEWS) + len(LayoutForm.PANEL_VIEWS) + 1)
        for tab in tabs:
            identifier = re.search(r'\sid="([^"]+)"', tab)[1]
            panel = self.element(html, re.search(r'aria-controls="([^"]+)"', tab)[1])
            self.assertIn('role="tabpanel"', panel)
            self.assertIn(f'aria-labelledby="{identifier}"', panel)
            self.assertRegex(tab, r'aria-selected="(true|false)"')
        # La cuarta lista es la de las terminales: terminal.js crea sus pestañas.
        self.assertEqual(html.count('role="tablist"'), 4)
        self.assertRegex(html, r'role="tablist" aria-label="Terminales abiertas" data-terminal="tabs" hidden>')
        self.assertEqual(len(re.findall(r"\sid=\"", html)), len(set(re.findall(r'\sid="([^"]+)"', html))))

    def test_splitters_and_toggles_expose_their_state(self):
        _, html = self.page()
        for region, limits in LayoutForm.LIMITS.items():
            splitter = re.search(rf'<div class="splitter[^>]*data-ide-splitter="{region}"[^>]*>', html)[0]
            self.assertIn('role="separator" tabindex="0"', splitter)
            self.assertIn(f'aria-valuemin="{limits[0]}" aria-valuemax="{limits[1]}"', splitter)
            self.assertIn(f'aria-valuenow="{LayoutForm.DEFAULTS[region + "_size"]}"', splitter)
            is_open = LayoutForm.DEFAULTS[region + "_open"]
            self.assertEqual(" hidden" in splitter, not is_open)
            self.assertRegex(html, rf'data-ide-toggle="{region}" aria-controls="ide-{region}" aria-expanded="{str(is_open).lower()}"')

    def test_layout_is_saved_and_restored_per_workspace(self):
        second = Workspace.objects.create(user=self.user, name="Otro", root_path=str(self.root / "src"))
        layout = {
            "view": "audit", "panel_view": "problems", "side_open": "false", "aside_open": "false",
            "panel_open": "true", "side_size": "333", "aside_size": "400", "panel_size": "150",
        }
        self.assertEqual(self.client.post(self.layout_url, layout).status_code, 204)
        response, html = self.page()
        self.assertEqual(response.context["layout"], {
            "view": "audit", "panel_view": "problems", "side_open": False, "aside_open": False,
            "panel_open": True, "side_size": 333, "aside_size": 400, "panel_size": 150,
        })
        self.assertIn(" hidden", self.element(html, "ide-side"))
        self.assertNotIn(" hidden", self.element(html, "ide-panel"))
        self.assertNotIn(" hidden", self.element(html, "ide-view-problems"))
        self.assertEqual(
            self.client.get(reverse("project_detail", args=[second.pk])).context["layout"], LayoutForm.DEFAULTS,
        )

    def test_layout_can_be_saved_without_the_folder(self):
        Workspace.objects.filter(pk=self.workspace.pk).update(root_path=str(self.root / "desconectada"))
        self.assertEqual(self.client.post(self.layout_url, LayoutForm.DEFAULTS).status_code, 204)
        self.page()
        _, html = self.page("?view=search&q=needle")
        self.assertIn("No se pudo resolver la ruta.", html)

    def test_invalid_layout_is_rejected_and_damaged_layout_is_ignored(self):
        for change in ({"side_size": 9999}, {"view": "otra"}, {"panel_size": "x"}):
            with self.subTest(change=change):
                self.assertEqual(self.client.post(self.layout_url, {**LayoutForm.DEFAULTS, **change}).status_code, 400)
        self.workspace.refresh_from_db()
        self.assertEqual(self.workspace.layout, {})
        for stored in ([], {"side_size": "x"}, {"view": "retirada"}):
            with self.subTest(stored=stored):
                self.assertEqual(LayoutForm.restore(stored), LayoutForm.DEFAULTS)

    def test_layout_requires_owner_post_and_csrf(self):
        self.assertEqual(self.client.get(self.layout_url).status_code, 405)
        strict = Client(enforce_csrf_checks=True, headers={"host": "localhost"})
        strict.force_login(self.user)
        self.assertEqual(strict.post(self.layout_url, LayoutForm.DEFAULTS).status_code, 403)
        self.client.force_login(self.other)
        self.assertEqual(self.client.post(self.layout_url, LayoutForm.DEFAULTS).status_code, 404)
        self.assertEqual(self.client.get(self.url).status_code, 404)
        self.client.logout()
        self.assertEqual(self.client.post(self.layout_url, LayoutForm.DEFAULTS).status_code, 302)

    def test_views_work_as_links_without_javascript(self):
        self.client.post(self.layout_url, {**LayoutForm.DEFAULTS, "side_open": "false"})
        for view, _ in LayoutForm.VIEWS:
            with self.subTest(view=view):
                _, html = self.page(f"?view={view}")
                self.assertIn('aria-selected="true"', self.element(html, f"ide-tab-{view}"))
                self.assertNotIn(" hidden", self.element(html, f"ide-view-{view}"))
                self.assertNotIn(" hidden", self.element(html, "ide-side"))
        self.assertFalse(self.page("?view=inexistente")[0].context["layout"]["side_open"])

    def test_search_escapes_content_and_links_to_the_editor(self):
        _, html = self.page("?view=search&q=needle")
        self.assertIn("1 coincidencia en todo", html)
        self.assertIn("&lt;b&gt;needle&lt;/b&gt;", html)
        self.assertNotIn("<b>needle", html)
        self.assertIn('data-open="src/main.py" data-line="1"', html)
        self.assertIn("Ningún archivo legible", self.page("?view=search&q=ausente")[1])

    def test_editor_is_served_from_local_files(self):
        response, html = self.page()
        self.assertIn(f'data-tree-url="/api/projects/{self.workspace.pk}/fs/tree/"', html)
        self.assertIn('data-monaco="/static/vendor/monaco/vs"', html)
        for name in ("files", "editor", "tabs", "diff-viewer", "explorer", "global-search", "quick-open", "problems-panel", "terminal", "shortcuts"):
            self.assertIn(f'src="/static/js/ide/{name}.js"', html)
        self.assertNotRegex(html, r'(?:src|href)="https?://')
        self.assertIn("script-src 'self'", response.headers["Content-Security-Policy"])
        self.assertIn("worker-src 'self' blob:", response.headers["Content-Security-Policy"])
        for name in ("loader.js", "editor/editor.main.js", "editor/editor.main.css", "nls/lang/es.js"):
            self.assertIsNotNone(finders.find(f"vendor/monaco/vs/{name}"), name)

    def test_side_views_only_show_own_data(self):
        AgentSession.objects.create(user=self.user, workspace=self.workspace, task_description="Tarea propia")
        theirs = Workspace.objects.create(user=self.other, name="Ajeno", root_path=str(self.root))
        AgentSession.objects.create(user=self.other, workspace=theirs, task_description="Tarea ajena")
        AuditEvent.objects.create(user=self.user, action="system", description="Evento propio")
        AuditEvent.objects.create(user=self.other, action="system", description="Evento ajeno")
        _, html = self.page()
        self.assertIn("Tarea propia", html)
        self.assertIn("Evento propio", html)
        self.assertNotIn("Tarea ajena", html)
        self.assertNotIn("Evento ajeno", html)

    def test_remote_agent_model_is_marked_as_blocked_by_the_workspace(self):
        provider = ProviderConfig.objects.create(user=self.user, name="Remoto", kind="anthropic")
        for role in ("agent", "chat"):
            ModelRoleAssignment.objects.create(user=self.user, role=role, provider=provider, model="modelo-remoto")
        agent, chat = self.page()[0].context["models"]
        self.assertTrue(agent["blocked"])
        self.assertFalse(chat["blocked"])
        Workspace.objects.filter(pk=self.workspace.pk).update(local_only=False)
        self.assertFalse(self.page()[0].context["models"][0]["blocked"])

    def test_unfinished_areas_say_so(self):
        _, html = self.page()
        for text in (
            "El panel de Git aún no está disponible", "aún no administra skills",
        ):
            self.assertIn(text, html)
        self.assertNotIn("KronCode aún no analiza el código en busca de problemas", html)
        self.assertIn('data-problems="list"', html)

    def test_terminal_view_points_to_the_workspace_socket(self):
        _, html = self.page()
        self.assertIn(f'data-socket="/ws/projects/{self.workspace.pk}/terminal/"', html)
        self.assertIn('vendor/xterm/xterm.css', html)
        self.assertIn('js/ide/terminal.js', html)
        self.assertNotIn("La terminal integrada aún no está disponible", html)
