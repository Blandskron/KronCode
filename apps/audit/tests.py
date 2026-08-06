from django.test import TestCase
from apps.audit.utils import redact_secrets

class TestRedactSecrets(TestCase):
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
