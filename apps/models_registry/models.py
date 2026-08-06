from django.db import models

class LocalModel(models.Model):
    name = models.CharField(max_length=100)
    file_path = models.CharField(max_length=500, unique=True, help_text="Ruta absoluta al archivo GGUF")
    file_size_mb = models.FloatField(default=0.0)
    parameters = models.CharField(max_length=50, blank=True, help_text="Ej. 7B, 13B")
    quantization = models.CharField(max_length=20, blank=True, help_text="Ej. Q4_K_M")
    is_active = models.BooleanField(default=True)
    added_at = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return f"{self.name} ({self.quantization})"
