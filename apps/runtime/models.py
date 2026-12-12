from django.conf import settings
from django.core.validators import RegexValidator
from django.db import models
from django.db.models import Q


class InferenceJob(models.Model):
    STATUS_CHOICES = [
        ('pending', 'Pending'),
        ('running', 'Running'),
        ('completed', 'Completed'),
        ('failed', 'Failed'),
        ('cancelled', 'Cancelled'),
    ]

    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, null=True, blank=True)
    prompt = models.TextField()
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default='pending')
    result_text = models.TextField(blank=True, null=True)
    error_message = models.TextField(blank=True, null=True)
    
    created_at = models.DateTimeField(auto_now_add=True)
    started_at = models.DateTimeField(null=True, blank=True)
    completed_at = models.DateTimeField(null=True, blank=True)
    
    def __str__(self):
        return f"Job {self.id} - {self.status}"


class DownloadTask(models.Model):
    """Descarga de un modelo. El archivo sólo aparece en `models/` cuando su SHA-256 coincide."""

    class Status(models.TextChoices):
        QUEUED = "queued", "En cola"
        DOWNLOADING = "downloading", "Descargando"
        PAUSED = "paused", "En pausa"
        VERIFYING = "verifying", "Verificando"
        COMPLETED = "completed", "Completada"
        FAILED = "failed", "Fallida"
        CANCELLED = "cancelled", "Cancelada"

    ACTIVE = (Status.QUEUED, Status.DOWNLOADING, Status.VERIFYING)
    FINISHED = (Status.COMPLETED, Status.CANCELLED)

    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="downloads")
    url = models.CharField(max_length=2000)
    file_name = models.CharField(max_length=500, help_text="Ruta relativa dentro de la carpeta de modelos")
    sha256 = models.CharField(max_length=64, validators=[RegexValidator(r"\A[0-9a-f]{64}\Z")])
    credential_ref = models.CharField(max_length=64, blank=True, editable=False)
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.QUEUED)
    total_bytes = models.PositiveBigIntegerField(null=True, blank=True)
    downloaded_bytes = models.PositiveBigIntegerField(default=0)
    error_message = models.CharField(max_length=500, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    completed_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-created_at", "-pk"]
        constraints = [models.UniqueConstraint(
            fields=["file_name"], condition=~Q(status__in=["completed", "cancelled"]), name="unique_unfinished_download",
        )]

    def __str__(self):
        return f"{self.file_name} ({self.get_status_display()})"
