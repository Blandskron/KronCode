from django.db import models
from django.conf import settings
from apps.projects.models import Workspace
from apps.audit.utils import redact_secrets

class AgentSession(models.Model):
    STATUS_CHOICES = [
        ('running', 'Running'),
        ('waiting_approval', 'Waiting Approval'),
        ('completed', 'Completed'),
        ('failed', 'Failed'),
        ('cancelled', 'Cancelled')
    ]

    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    workspace = models.ForeignKey(Workspace, on_delete=models.CASCADE)
    task_description = models.TextField()
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default='running')
    budget = models.IntegerField(default=10, help_text="Máximo número de iteraciones (tools) permitidas")
    iterations = models.IntegerField(default=0)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    
    def __str__(self):
        return f"Session {self.id} - {self.status}"

class AgentStep(models.Model):
    session = models.ForeignKey(AgentSession, on_delete=models.CASCADE, related_name='steps')
    thought = models.TextField(blank=True, null=True)
    tool_name = models.CharField(max_length=100, blank=True, null=True)
    tool_args = models.JSONField(blank=True, null=True)
    tool_result = models.TextField(blank=True, null=True)
    is_approved = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)

    def save(self, *args, **kwargs):
        for field in ("thought", "tool_result"):
            value = getattr(self, field)
            if value is not None:
                setattr(self, field, redact_secrets(value))
        return super().save(*args, **kwargs)

    def __str__(self):
        return f"Step {self.id} for Session {self.session.id}"
