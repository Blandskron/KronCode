from datetime import datetime, timezone

from django.contrib.auth import get_user_model
from django.test import Client, SimpleTestCase, TestCase
from django.urls import reverse

from apps.audit.models import AuditEvent
from apps.audit.utils import redact_secrets

class TestRedactSecrets(SimpleTestCase):
    def test_aws_key(self):
        text = "Mi key es AKIA1234567890ABCDEF y listo"
        result = redact_secrets(text)
        self.assertEqual(result, "Mi key es [REDACTED_AWS_KEY] y listo")
        
    def test_github_token(self):
        text = "Usa token ghp_123456789012345678901234567890123456 para login"
        result = redact_secrets(text)
        self.assertEqual(result, "Usa token [REDACTED_GITHUB_TOKEN] para login")
        
    def test_generic_password(self):
        text = "Conectate con password='mi_super_secreto' al DB"
        result = redact_secrets(text)
        self.assertEqual(result, "Conectate con password=[REDACTED] al DB")
        
    def test_bearer_token(self):
        text = "Authorization: Bearer eyJhbGciOiJIUzI1.eyJzdWIi.SflKxwRJS"
        result = redact_secrets(text)
        self.assertEqual(result, "Authorization: Bearer [REDACTED_TOKEN]")

    def test_current_provider_tokens(self):
        tokens = {
            "sk-proj-" + "A" * 32: "[REDACTED_API_KEY]",
            "sk-ant-api03-" + "B" * 32: "[REDACTED_API_KEY]",
            "AIza" + "C" * 35: "[REDACTED_GOOGLE_KEY]",
            "hf_" + "D" * 32: "[REDACTED_HF_TOKEN]",
        }
        for token, replacement in tokens.items():
            with self.subTest(replacement=replacement):
                self.assertEqual(redact_secrets(f"antes {token} después"), f"antes {replacement} después")

    def test_url_credentials_and_multiline_private_keys(self):
        fixture_label = "OPENSSH PRIVATE KEY"
        original = (
            "postgresql://example:sample%40password@localhost/db\n"
            f"-----BEGIN {fixture_label}-----\nexample data\n-----END {fixture_label}-----\n"
            "texto público"
        )
        self.assertEqual(
            redact_secrets(original),
            "postgresql://[REDACTED]@localhost/db\n[REDACTED_PRIVATE_KEY]\ntexto público",
        )
        generic_label = "PRIVATE KEY"
        self.assertEqual(
            redact_secrets(f"-----BEGIN {generic_label}-----\nclave truncada"),
            "[REDACTED_PRIVATE_KEY]",
        )

    def test_quoted_secret_fields(self):
        self.assertEqual(redact_secrets('{"password": "example"}'), '{"password"=[REDACTED]}')


class AuditViewTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        users = get_user_model()
        cls.user = users.objects.create_user(username="owner", password="audit-test-fixture")
        cls.other_user = users.objects.create_user(username="other")
        cls.admin = users.objects.create_superuser(username="admin")

    def setUp(self):
        self.client = Client(headers={"host": "localhost", "origin": "http://localhost"})

    def test_login_and_logout_are_audited_with_source_ip(self):
        self.client.post(reverse("login"), {"username": self.user.username, "password": "audit-test-fixture"},
                         REMOTE_ADDR="192.0.2.5", HTTP_X_FORWARDED_FOR="198.51.100.1")
        self.client.post(reverse("logout"), REMOTE_ADDR="192.0.2.5")
        events = AuditEvent.objects.filter(user=self.user).order_by("pk")
        self.assertEqual(list(events.values_list("action", "ip_address")), [
            ("login", "192.0.2.5"), ("logout", "192.0.2.5"),
        ])

    def test_anonymous_requests_redirect_and_owner_sees_only_own_events(self):
        url = reverse("audit_list")
        self.assertRedirects(self.client.get(url), f"{reverse('login')}?next={url}")
        self.client.force_login(self.user)
        AuditEvent.objects.create(user=self.user, action="agent_action", description="Evento propio")
        AuditEvent.objects.create(user=self.other_user, action="agent_action", description="Evento ajeno")
        response = self.client.get(url, {"action": "agent_action", "user": self.other_user.pk})
        self.assertContains(response, "Evento propio")
        self.assertNotContains(response, "Evento ajeno")
        self.assertNotIn("user", response.context["filter_form"].fields)
        self.assertIn("no-store", response.headers["Cache-Control"])

    def test_superuser_filters_by_user_action_and_date(self):
        selected = AuditEvent.objects.create(user=self.other_user, action="agent_action", description="Seleccionado")
        old = AuditEvent.objects.create(user=self.other_user, action="agent_action", description="Fecha anterior")
        AuditEvent.objects.create(user=self.user, action="agent_action", description="Usuario distinto")
        AuditEvent.objects.filter(pk=selected.pk).update(created_at=datetime(2026, 12, 11, 12, tzinfo=timezone.utc))
        AuditEvent.objects.filter(pk=old.pk).update(created_at=datetime(2026, 12, 10, 12, tzinfo=timezone.utc))
        self.client.force_login(self.admin)
        url = reverse("audit_list")
        response = self.client.get(url, {
            "action": "agent_action", "user": self.other_user.pk, "start": "2026-12-11", "end": "2026-12-11",
        })
        self.assertContains(response, "Seleccionado")
        self.assertNotContains(response, "Fecha anterior")
        self.assertNotContains(response, "Usuario distinto")
        invalid = self.client.get(url, {"start": "2026-12-11", "end": "2026-12-10"})
        self.assertContains(invalid, "La fecha final debe ser igual o posterior a la inicial.")
        self.assertEqual(invalid.context["events_page"].paginator.count, 0)

    def test_pagination_keeps_current_filter_and_applies_redaction_to_legacy_rows(self):
        token = "hf_" + ("E" * 32)
        saved = AuditEvent.objects.create(user=self.user, action="agent_action", description=token)
        saved.refresh_from_db()
        self.assertEqual(saved.description, "[REDACTED_HF_TOKEN]")
        AuditEvent.objects.bulk_create([
            AuditEvent(user=self.user, action="agent_action", description=f"Evento {index}")
            for index in range(24)
        ] + [
            AuditEvent(user=self.user, action="agent_action", description=f"<script>{token}</script>"),
        ])
        self.client.force_login(self.user)
        url = reverse("audit_list")
        first = self.client.get(url, {"action": "agent_action"})
        self.assertEqual(first.context["events_page"].paginator.count, 26)
        self.assertContains(first, "action=agent_action&amp;page=2")
        self.assertContains(first, "&lt;script&gt;[REDACTED_HF_TOKEN]&lt;/script&gt;")
        self.assertNotContains(first, token)
        second = self.client.get(url, {"action": "agent_action", "page": 2})
        self.assertEqual(len(second.context["events_page"]), 1)
