"""Pruebas unitarias y de integración de `WorkspaceScanner`, `PrivacyGuard` y `WorkspaceProfile` (`KC-06-T01`)."""

import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest import skipUnless

from django.conf import settings
from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.test import Client, SimpleTestCase, TestCase
from django.urls import reverse

from apps.projects.context_engine import (
    PrivacyGuard,
    WorkspaceProfile,
    WorkspaceScanner,
    analyze_workspace,
)
from apps.projects.models import Workspace


class _RepoTestMixin:
    def setUp(self):
        super().setUp()
        temporary = TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.base = Path(temporary.name).resolve()
        self.root = self.base / "repo"
        self.root.mkdir()
        self.workspace = SimpleNamespace(root_path=str(self.root), pk=None)

    def write_text(self, rel_path: str, content: str, encoding: str = "utf-8") -> Path:
        target = self.root / rel_path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(content, encoding=encoding)
        return target

    def write_bytes(self, rel_path: str, data: bytes) -> Path:
        target = self.root / rel_path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)
        return target


class PrivacyGuardAndScannerTests(_RepoTestMixin, SimpleTestCase):
    def test_privacy_guard_blocks_all_sensitive_paths_even_when_unignored(self):
        # Intentamos forzar su inclusión con `!` tanto en `.gitignore` como en `.kronignore`.
        self.write_text(".gitignore", "!.env\n!id_rsa\n!certs/server.pem\n!data/local.sqlite3\n")
        self.write_text(".kronignore", "!.env\n!secrets.yaml\n!credentials.json\n!.npmrc\n")

        blocked_targets = [
            ".env",
            ".env.local",
            ".env.production",
            "config/.env.staging",
            "certs/server.pem",
            "certs/private.key",
            "certs/archive.pfx",
            "id_rsa",
            "keys/id_ed25519_prod",
            ".ssh/config",
            ".aws/credentials",
            ".npmrc",
            ".pypirc",
            "credentials.json",
            "client_secret_oauth.json",
            "service-account-gcp.json",
            "secrets.yaml",
            "data/local.sqlite3",
            "data/session.db-wal",
            ".git/config",
        ]
        for rel in blocked_targets:
            self.write_text(rel, "placeholder = 'ok'\n")

        self.write_text(".env.example", "DATABASE_URL= sqlite:///example\nAPI_KEY=your_api_key_placeholder\n")
        self.write_text("src/app.py", "def run():\n    return True\n")

        scan = WorkspaceScanner(self.workspace).scan()
        indexed = [item.rel_path for item in scan.files]

        self.assertIn(".env.example", indexed)
        self.assertIn("src/app.py", indexed)
        for rel in blocked_targets:
            self.assertNotIn(rel, indexed, f"Fuga de ruta sensible en índice: {rel}")

        blocked_paths = {item.rel_path for item in scan.excluded_privacy}
        for expected in (".env", "certs/server.pem", "id_rsa", "data/local.sqlite3", "secrets.yaml", ".ssh/"):
            self.assertIn(expected, blocked_paths)

    def test_canary_secrets_in_regular_files_have_zero_leaks(self):
        # Construimos canarios en tiempo de ejecución para no escribir literales tipo token en el repo.
        canary_sk = "sk-proj-" + "A9b8C7d6E5f4G3h2I1j0K9l8M7n6"
        canary_aws = "AKIA" + "IOSFODNN7CANARY9"
        canary_gh = "ghp_" + "1234567890abcdefABCDEF1234567890abcd"
        canary_google = "AIza" + "SyDaGmW7_canary_0123456789abcdefXYZ"
        canary_hf = "hf_" + "AbCdEfGhIjKlMnOpQrStUvWxYz0123"
        canary_pem = "-----BEGIN " + "RSA PRIVATE KEY-----\nMIIBOgIBAAJBA...\n-----END RSA PRIVATE KEY-----"
        canary_url_pwd = "K9#vQ2!mZp8$Lx4Rw"
        canary_entropy = "9fK3$vP8mQx2!Lz7Wn4@Rb6Yt1Zq"

        self.write_text("src/leaked_openai.py", f'OPENAI = "{canary_sk}"\n')
        self.write_text("src/leaked_aws.py", f'AWS_ID = "{canary_aws}"\n')
        self.write_text("src/leaked_gh.js", f'const token = "{canary_gh}";\n')
        self.write_text("src/leaked_gcp.ts", f'export const key = "{canary_google}";\n')
        self.write_text("src/leaked_hf.py", f'HF = "{canary_hf}"\n')
        self.write_text("src/leaked_pem.txt", canary_pem + "\n")
        self.write_text("src/leaked_url.py", f'DSN = "postgres://prod_admin:{canary_url_pwd}@db.internal:5432/app"\n')
        self.write_text("src/leaked_entropy.py", f'STRIPE_SIGNING_SECRET = "{canary_entropy}"\n')

        # Archivos legítimos que NO deben bloquearse por falsos positivos.
        self.write_text(
            "src/clean_settings.py",
            "\n".join([
                "import os",
                'API_KEY = os.environ.get("API_KEY", "")',
                ' EXAMPLE_SECRET = "your_secret_key_placeholder_value"',
                'PUBLIC_URL = "https://api.kroncode.local/v1/models"',
                "MAX_TOKENS = 4096",
            ]) + "\n",
        )

        profile, scan = analyze_workspace(self.workspace, persist=False)
        indexed = {item.rel_path for item in scan.files}

        self.assertEqual(indexed, {"src/clean_settings.py"})
        self.assertEqual(scan.stats.blocked_by_privacy, 8)

        serialized = profile.model_dump_json()
        for canary in (
            canary_sk, canary_aws, canary_gh, canary_google, canary_hf, canary_url_pwd, canary_entropy,
        ):
            self.assertNotIn(canary, serialized)

        rules = {entry.path: entry.rule_id for entry in profile.privacy.blocked_entries}
        self.assertEqual(rules["src/leaked_openai.py"], "secret_pattern:api_key_sk")
        self.assertEqual(rules["src/leaked_aws.py"], "secret_pattern:aws_access_key")
        self.assertEqual(rules["src/leaked_gh.js"], "secret_pattern:github_token")
        self.assertEqual(rules["src/leaked_gcp.ts"], "secret_pattern:google_api_key")
        self.assertEqual(rules["src/leaked_hf.py"], "secret_pattern:huggingface_token")
        self.assertEqual(rules["src/leaked_pem.txt"], "secret_pattern:private_key_block")
        self.assertEqual(rules["src/leaked_url.py"], "secret_pattern:credential_url")
        self.assertEqual(rules["src/leaked_entropy.py"], "high_entropy_secret")

    def test_nested_gitignore_and_kronignore_composition_and_binary_filtering(self):
        self.write_text(".gitignore", "*.log\ndist/\n!keep.log\n")
        self.write_text(".kronignore", "fixtures/heavy/\n*.snap\n")
        self.write_text("packages/api/.gitignore", "generated/\n!trace.log\n")
        self.write_text("packages/web/.kronignore", "storybook-static/\n")

        for rel in (
            "app.log",
            "keep.log",
            "dist/bundle.js",
            "fixtures/heavy/data.json",
            "packages/api/server.py",
            "packages/api/error.log",
            "packages/api/trace.log",
            "packages/api/generated/schema.py",
            "packages/web/index.tsx",
            "packages/web/card.snap",
            "packages/web/storybook-static/main.js",
            "node_modules/react/index.js",
        ):
            self.write_text(rel, "export const ok = 1;\n")

        self.write_bytes("assets/logo.bin", b"\x89PNG\r\n\x1a\n\x00\x00\x00")
        self.write_bytes("assets/huge.txt", b"a" * 1024)

        scan = WorkspaceScanner(self.workspace, max_file_bytes=512).scan()
        indexed = [item.rel_path for item in scan.files]

        self.assertEqual(
            indexed,
            [
                ".gitignore",
                ".kronignore",
                "keep.log",
                "packages/api/.gitignore",
                "packages/api/server.py",
                "packages/api/trace.log",
                "packages/web/.kronignore",
                "packages/web/index.tsx",
            ],
        )
        self.assertEqual(scan.stats.skipped_binary_or_large, 2)

    def test_symlinks_outside_or_to_secrets_are_blocked(self):
        outside = self.base / "outside"
        outside.mkdir()
        (outside / "leak.py").write_text("x = 1\n", encoding="utf-8")
        self.write_text(".env", "A=1\n")
        self.write_text("real.py", "x = 2\n")

        try:
            (self.root / "ext.py").symlink_to(outside / "leak.py")
            (self.root / "ext_dir").symlink_to(outside, target_is_directory=True)
            (self.root / "alias_env.txt").symlink_to(self.root / ".env")
            (self.root / "alias_ok.py").symlink_to(self.root / "real.py")
        except OSError as exc:
            if getattr(exc, "winerror", None) == 1314:
                self.skipTest("Windows no concede permiso para crear enlaces simbólicos.")
            raise

        scan = WorkspaceScanner(self.workspace).scan()
        self.assertEqual([f.rel_path for f in scan.files], ["alias_ok.py", "real.py"])
        self.assertIn("alias_env.txt", {item.rel_path for item in scan.excluded_privacy})

    @skipUnless(os.name == "nt", "Las junctions son específicas de Windows.")
    def test_ntfs_junctions_are_never_traversed(self):
        from _winapi import CreateJunction

        outside = self.base / "outside_ntfs"
        outside.mkdir()
        (outside / "escaped.py").write_text("x = 1\n", encoding="utf-8")
        self.write_text("inside.py", "x = 2\n")
        junction = self.root / "linked_dir"
        try:
            CreateJunction(str(outside), str(junction))
        except PermissionError:
            self.skipTest("El entorno no concede permiso para crear junctions.")
        self.addCleanup(junction.rmdir)

        scan = WorkspaceScanner(self.workspace).scan()
        self.assertEqual([f.rel_path for f in scan.files], ["inside.py"])


class ProjectAnalyzerTests(_RepoTestMixin, SimpleTestCase):
    def test_analyzes_kroncode_own_repository_accurately(self):
        kron_ws = SimpleNamespace(root_path=str(settings.BASE_DIR), pk=None)
        profile, _ = analyze_workspace(kron_ws, persist=False)

        self.assertEqual(profile.primary_language, "Python")
        self.assertIn("Django", profile.frameworks)
        self.assertIn("Pydantic", profile.frameworks)
        self.assertIn("pywebview", profile.frameworks)
        self.assertIn("pip", profile.package_managers)
        self.assertIn("django-test", profile.test_runners)
        self.assertIn("playwright", profile.test_runners)
        for entry in ("manage.py", "kroncode_app.py", "config/asgi.py", "config/urls.py"):
            self.assertIn(entry, profile.entrypoints)
        self.assertIn("AGENTS.md", profile.instruction_files)
        self.assertIn(".agents/skills/kron-design-system/SKILL.md", profile.instruction_files)

    def test_detects_typescript_react_vite_stack_and_editorconfig(self):
        self.write_text(
            ".editorconfig",
            "root = true\n\n[*]\nindent_style = space\nindent_size = 2\nmax_line_length = 100\n",
        )
        self.write_text("pnpm-lock.yaml", "lockfileVersion: '9.0'\n")
        self.write_text("tsconfig.json", '{"compilerOptions": {"strict": true}}\n')
        self.write_text("vite.config.ts", "export default {};\n")
        self.write_text(
            "package.json",
            json.dumps({
                "name": "web-app",
                "dependencies": {"react": "^19.0.0", "tailwindcss": "^4.0.0"},
                "devDependencies": {"vite": "^6.0.0", "vitest": "^3.0.0", "eslint": "^9.0.0", "prettier": "^3.0.0"},
            }),
        )
        self.write_text("src/main.tsx", "export const App = () => <div />;\n" * 10)

        profile, _ = analyze_workspace(self.workspace, persist=False)
        self.assertEqual(profile.primary_language, "TypeScript")
        self.assertEqual(profile.frameworks, ["React", "Tailwind CSS", "Vite"])
        self.assertIn("pnpm", profile.package_managers)
        self.assertEqual(profile.test_runners, ["vitest"])
        self.assertEqual(profile.linters, ["editorconfig", "eslint", "prettier", "tsc"])
        self.assertEqual(profile.conventions.indent_style, "space")
        self.assertEqual(profile.conventions.indent_size, 2)
        self.assertEqual(profile.conventions.line_length, 100)
        self.assertIn("src/main.tsx", profile.entrypoints)

    def test_detects_polyglot_monorepo_fastapi_nextjs_rust_and_go(self):
        self.write_text("CLAUDE.md", "# Rules\n")
        self.write_text("GEMINI.md", "# Gemini\n")
        self.write_text("services/api/uv.lock", "version = 1\n")
        self.write_text(
            "services/api/pyproject.toml",
            "\n".join([
                "[project]",
                'name = "api"',
                'dependencies = ["fastapi>=0.115", "sqlalchemy>=2.0"]',
                "[dependency-groups]",
                'dev = ["pytest>=8.0", "ruff>=0.8"]',
                "[tool.ruff]",
                "line-length = 110",
            ]) + "\n",
        )
        self.write_text("services/api/main.py", "app = object()\n")
        self.write_text(
            "services/web/package.json",
            json.dumps({"dependencies": {"next": "15.0.0", "react": "19.0.0"}}),
        )
        self.write_text(
            "services/worker/Cargo.toml",
            '[package]\nname = "worker"\nversion = "0.1.0"\n[dependencies]\naxum = "0.8"\ntokio = "1"\n',
        )
        self.write_text("services/worker/src/main.rs", "fn main() {}\n")
        self.write_text(
            "services/proxy/go.mod",
            "module example.com/proxy\n\ngo 1.23\n\nrequire github.com/gin-gonic/gin v1.10.0\n",
        )
        self.write_text("services/proxy/proxy_test.go", "package main\n")

        profile, _ = analyze_workspace(self.workspace, persist=False)
        for expected_fw in ("Axum", "FastAPI", "Gin", "Next.js", "React", "SQLAlchemy", "Tokio"):
            self.assertIn(expected_fw, profile.frameworks)
        for expected_pm in ("cargo", "go", "npm", "pip", "uv"):
            self.assertIn(expected_pm, profile.package_managers)
        for expected_runner in ("cargo-test", "go-test", "pytest"):
            self.assertIn(expected_runner, profile.test_runners)
        self.assertIn("ruff", profile.linters)
        self.assertEqual(profile.conventions.line_length, 110)
        self.assertEqual(profile.instruction_files, ["CLAUDE.md", "GEMINI.md"])


class WorkspaceProfilePersistenceTests(_RepoTestMixin, TestCase):
    def test_registration_persists_valid_workspace_profile_and_migrations_are_clean(self):
        call_command("makemigrations", "projects", check=True, dry_run=True, verbosity=0)

        self.write_text("manage.py", "#!/usr/bin/env python\n")
        self.write_text("AGENTS.md", "# Guía\n")
        self.write_text(".env", "SECRET=should_not_be_indexed\n")

        user = get_user_model().objects.create_user(username="profiler")
        client = Client(headers={"host": "localhost", "origin": "http://localhost"})
        client.force_login(user)

        response = client.post(
            reverse("project_list"),
            {"name": "Proyecto Perfilado", "root_path": str(self.root)},
        )
        self.assertEqual(response.status_code, 302)
        workspace = Workspace.objects.get(user=user, name="Proyecto Perfilado")
        validated = WorkspaceProfile.model_validate(workspace.profile)
        self.assertIn("Django", validated.frameworks)
        self.assertIn("AGENTS.md", validated.instruction_files)
        self.assertEqual(validated.privacy.blocked_by_privacy, 1)
        self.assertEqual(validated.privacy.blocked_entries[0].path, ".env")
