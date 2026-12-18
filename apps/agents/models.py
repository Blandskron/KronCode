from django.db import models
from django.conf import settings
from django.utils.translation import gettext_lazy as _
from apps.projects.models import Workspace
from apps.tools.permissions import OperationMode
from apps.audit.utils import redact_secrets, redact_tool_args
from .state_machine import Phase

# Límites por defecto de cada sesión y cuánto los amplía «Ampliar presupuesto y reanudar».
DEFAULT_LIMITS = {"iterations": 10, "tokens": 200_000, "cost_usd": 1.0, "timeout_sec": 1800}


class AgentSession(models.Model):
    STATUS_CHOICES = [
        ('queued', _('En cola')),
        ('running', _('En ejecución')),
        ('waiting_approval', _('Esperando aprobación')),
        ('paused_recoverable', _('En pausa')),
        ('paused_budget', _('Límite alcanzado')),
        ('completed', _('Completada')),
        ('failed', _('Detenida')),
        ('cancelled', _('Cancelada')),
    ]
    # Estados en los que el worker puede estar trabajando en la sesión.
    ACTIVE = ('queued', 'running')
    FINISHED = ('completed', 'failed', 'cancelled')

    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    workspace = models.ForeignKey(Workspace, on_delete=models.CASCADE)
    task_description = models.TextField()
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default='running')
    mode = models.CharField(max_length=16, choices=OperationMode.choices, default=OperationMode.AGENT)
    budget = models.IntegerField(default=10, help_text="Máximo número de iteraciones (tools) permitidas")
    iterations = models.IntegerField(default=0)
    phase = models.CharField(max_length=16, choices=Phase.choices, default=Phase.UNDERSTAND)
    corrections = models.PositiveIntegerField(default=0)
    max_tokens_budget = models.PositiveIntegerField(default=DEFAULT_LIMITS["tokens"])
    max_cost_usd = models.FloatField(null=True, blank=True, default=DEFAULT_LIMITS["cost_usd"])
    session_timeout_sec = models.PositiveIntegerField(default=DEFAULT_LIMITS["timeout_sec"])
    tokens_used = models.PositiveIntegerField(default=0)
    cost_usd = models.FloatField(default=0)
    active_ms = models.PositiveBigIntegerField(default=0)
    pause_reason = models.CharField(max_length=16, blank=True)
    loop_reset_step = models.PositiveBigIntegerField(default=0)
    context_options = models.JSONField(null=True, blank=True)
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
    class Status(models.TextChoices):
        PROPOSED = "proposed", _("Pendiente de aprobación")
        APPROVED = "approved", _("Aprobado")
        EXECUTING = "executing", _("Ejecutándose")
        DONE = "done", _("Hecho")
        REJECTED = "rejected", _("Rechazado")
        FAILED = "failed", _("Con error")

    session = models.ForeignKey(AgentSession, on_delete=models.CASCADE, related_name='steps')
    thought = models.TextField(blank=True, null=True)
    tool_name = models.CharField(max_length=100, blank=True, null=True)
    tool_args = models.JSONField(blank=True, null=True)
    tool_result = models.TextField(blank=True, null=True)
    is_approved = models.BooleanField(default=True)
    phase = models.CharField(max_length=16, choices=Phase.choices, blank=True)
    status = models.CharField(max_length=16, choices=Status.choices, default=Status.DONE)
    rejection_feedback = models.TextField(blank=True)
    duration_ms = models.PositiveIntegerField(null=True, blank=True)
    tokens_used = models.PositiveIntegerField(default=0)
    error_code = models.CharField(max_length=40, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    def save(self, *args, **kwargs):
        for field in ("thought", "tool_result", "rejection_feedback"):
            value = getattr(self, field)
            if value is not None:
                setattr(self, field, redact_secrets(value))
        return super().save(*args, **kwargs)

    def __str__(self):
        return f"Step {self.id} for Session {self.session.id}"


def _clean(value):
    if isinstance(value, str):
        return redact_secrets(value)
    if isinstance(value, list):
        return [_clean(item) for item in value]
    if isinstance(value, dict):
        return {key: _clean(item) for key, item in value.items() if key != "_expected_digest"}
    return value


class AgentEvent(models.Model):
    """Evento del ciclo del agente. El panel lo recibe por SSE y sirve para reanudar la vista."""

    session = models.ForeignKey(AgentSession, on_delete=models.CASCADE, related_name="events")
    kind = models.CharField(max_length=32)
    payload = models.JSONField(default=dict)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["pk"]

    def save(self, *args, **kwargs):
        self.payload = _clean(redact_tool_args(self.payload) if isinstance(self.payload, dict) else self.payload)
        return super().save(*args, **kwargs)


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
