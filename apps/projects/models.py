import os
from django.db import models
from django.conf import settings
from django.core.exceptions import ValidationError
from .services import CanonicalPathGuard, FileSystemException

class Workspace(models.Model):
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='workspaces')
    name = models.CharField(max_length=100)
    root_path = models.CharField(max_length=500, help_text="Ruta absoluta local del repositorio")
    local_only = models.BooleanField(
        'Sólo modelos locales', default=True,
        help_text='Impide enviar contenido de este workspace a proveedores remotos.',
    )
    permission_policy = models.JSONField(default=dict, blank=True, editable=False)
    layout = models.JSONField('Disposición del IDE', default=dict, blank=True, editable=False)
    profile = models.JSONField('Perfil del workspace', default=dict, blank=True, editable=False)
    created_at = models.DateTimeField(auto_now_add=True)

    def clean(self):
        super().clean()
        from apps.tools.permissions import PermissionPolicy

        try:
            PermissionPolicy.model_validate(self.permission_policy)
        except ValueError:
            raise ValidationError("La política de permisos del workspace no es válida.") from None
        try:
            path = CanonicalPathGuard.resolve_root(self.root_path)
        except FileSystemException as exc:
            raise ValidationError({'root_path': str(exc)}) from exc
        if not os.access(path, os.R_OK):
            raise ValidationError({'root_path': 'KronCode no tiene permisos de lectura para esta ruta.'})
        self.root_path = str(path)

    def save(self, *args, **kwargs):
        self.full_clean()
        super().save(*args, **kwargs)

    def __str__(self):
        return f"{self.name} ({self.root_path})"
