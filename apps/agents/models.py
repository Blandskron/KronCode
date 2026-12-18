from django.db import models
from django.conf import settings
from django.utils.translation import gettext_lazy as _
from apps.projects.models import Workspace
from apps.tools.permissions import OperationMode
from apps.audit.utils import redact_secrets

class AgentSession(models.Model):
    STATUS_CHOICES = [
        ('running', _('En ejecución')),
        ('waiting_approval', _('Esperando aprobación')),
        ('completed', _('Completada')),
        ('failed', _('Detenida')),
        ('cancelled', _('Cancelada')),
    ]

    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    workspace = models.ForeignKey(Workspace, on_delete=models.CASCADE)
    task_description = models.TextField()
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default='running')
    mode = models.CharField(max_length=16, choices=OperationMode.choices, default=OperationMode.AGENT)
    budget = models.IntegerField(default=10, help_text="Máximo número de iteraciones (tools) permitidas")
    iterations = models.IntegerField(default=0)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['-created_at']
    
    def __str__(self):
        return f"Session {self.id} - {self.status}"


class AgentPlan(models.Model):
    session = models.OneToOneField(AgentSession, on_delete=models.CASCADE, related_name="plan")
    objective = models.TextField()
    steps = models.JSONField()
    updated_at = models.DateTimeField(auto_now=True)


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


class SessionCheckpoint(models.Model):
    """Estado de un archivo antes y después de un cambio del agente.

    El contenido vive en el almacén de blobs (`apps/agents/checkpoints.py`), direccionado por SHA-256.
    `sha256_before` es nulo si el archivo no existía y `sha256_after` si el agente lo eliminó.
    """

    session = models.ForeignKey(AgentSession, on_delete=models.CASCADE, related_name="checkpoints")
    step = models.ForeignKey(AgentStep, on_delete=models.SET_NULL, null=True, blank=True, related_name="checkpoints")
    relative_path = models.CharField(max_length=512)
    existed_before = models.BooleanField()
    sha256_before = models.CharField(max_length=64, null=True, blank=True)
    mode_before = models.PositiveIntegerField(null=True, blank=True)
    sha256_after = models.CharField(max_length=64, null=True, blank=True)
    restored_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["pk"]

    def __str__(self):
        return f"Checkpoint {self.pk} · {self.relative_path}"
