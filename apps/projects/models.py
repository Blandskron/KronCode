import os
from django.db import models
from django.conf import settings
from django.core.exceptions import ValidationError
from .services import CanonicalPathGuard, FileSystemException

class Workspace(models.Model):
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='workspaces')
    name = models.CharField(max_length=100)
    root_path = models.CharField(max_length=500, help_text="Ruta absoluta local del repositorio")
    created_at = models.DateTimeField(auto_now_add=True)

    def clean(self):
        super().clean()
        try:
            path = CanonicalPathGuard.resolve_root(self.root_path)
        except FileSystemException as exc:
            raise ValidationError({'root_path': str(exc)}) from exc
        if not os.access(path, os.R_OK):
            raise ValidationError({'root_path': 'Blandskron AI no tiene permisos de lectura para esta ruta.'})
        self.root_path = str(path)

    def save(self, *args, **kwargs):
        self.full_clean()
        super().save(*args, **kwargs)

    def __str__(self):
        return f"{self.name} ({self.root_path})"
