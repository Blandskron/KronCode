from django.db import models
from django.conf import settings
from .utils import redact_secrets

class AuditEvent(models.Model):
    ACTION_CHOICES = [
        ('login', 'User Login'),
        ('logout', 'User Logout'),
        ('agent_action', 'Agent Action'),
        ('permission', 'Tool Permission'),
        ('inference', 'Inference'),
        ('system', 'System Event'),
    ]

    user = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL)
    action = models.CharField(max_length=50, choices=ACTION_CHOICES)
    description = models.TextField()
    ip_address = models.GenericIPAddressField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    def save(self, *args, **kwargs):
        self.description = redact_secrets(self.description)
        return super().save(*args, **kwargs)

    def __str__(self):
        return f"{self.created_at} - {self.action}"
