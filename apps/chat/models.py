from django.db import models
from django.conf import settings

class ChatThread(models.Model):
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='threads')
    workspace = models.ForeignKey(
        'projects.Workspace',
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='threads',
    )
    title = models.CharField(max_length=255, default="Nuevo Chat")
    auto_title = models.BooleanField(default=True)
    system_prompt = models.TextField(blank=True, null=True, help_text="Instrucciones del sistema para este chat")
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['-updated_at']

    def __str__(self):
        return f"{self.title} ({self.user.username})"

class ChatMessage(models.Model):
    ROLE_CHOICES = [
        ('user', 'User'),
        ('assistant', 'Assistant'),
        ('system', 'System'),
    ]

    thread = models.ForeignKey(ChatThread, on_delete=models.CASCADE, related_name='messages')
    role = models.CharField(max_length=20, choices=ROLE_CHOICES)
    content = models.TextField()
    created_at = models.DateTimeField(auto_now_add=True)

    # Sólo en las respuestas del asistente. Los mensajes anteriores a estas columnas no tienen datos.
    model_name = models.CharField(max_length=500, blank=True)
    provider_name = models.CharField(max_length=100, blank=True)
    is_local = models.BooleanField(null=True)
    prompt_tokens = models.PositiveIntegerField(null=True)
    completion_tokens = models.PositiveIntegerField(null=True)
    tokens_estimated = models.BooleanField(default=False)
    ttft_ms = models.FloatField(null=True)
    tokens_per_sec = models.FloatField(null=True)
    estimated_cost_usd = models.FloatField(null=True)
    finish_reason = models.CharField(max_length=20, blank=True)

    class Meta:
        ordering = ['created_at']

    FINISH_NOTES = {
        'cancelled': 'Detenida', 'length': 'Cortada por longitud', 'error': 'Interrumpida por un error',
    }

    @property
    def summary(self):
        """Pie de la respuesta: modelo, consumo y cómo terminó."""
        if not self.finish_reason:
            return ''
        parts = []
        if self.model_name:
            place = self.provider_name if self.is_local else f'{self.provider_name}, remoto'
            parts.append(f'{self.model_name} ({place})')
        if self.prompt_tokens is not None:
            mark = '≈' if self.tokens_estimated else ''
            parts.append(f'{mark}{self.prompt_tokens} + {mark}{self.completion_tokens} tokens')
        if self.tokens_per_sec is not None:
            parts.append(f'{self.tokens_per_sec:.1f} tok/s'.replace('.', ',', 1))
        if self.ttft_ms is not None:
            parts.append(f'primer token en {self.ttft_ms / 1000:.2f} s'.replace('.', ',', 1))
        if self.estimated_cost_usd is not None:
            parts.append(f'US$ {self.estimated_cost_usd:.4f}'.replace('.', ','))
        if self.finish_reason in self.FINISH_NOTES:
            parts.append(self.FINISH_NOTES[self.finish_reason])
        return ' · '.join(parts)

    def metrics(self):
        names = (
            'model_name', 'provider_name', 'is_local', 'prompt_tokens', 'completion_tokens', 'tokens_estimated',
            'ttft_ms', 'tokens_per_sec', 'estimated_cost_usd', 'summary',
        )
        return {name: getattr(self, name) for name in names}

    def __str__(self):
        return f"{self.role} at {self.created_at}"
