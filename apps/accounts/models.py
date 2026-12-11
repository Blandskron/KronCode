from django.contrib.auth.models import AbstractUser
from django.db import models
from django.utils.translation import gettext_lazy as _

class User(AbstractUser):
    pass

class UserPreferences(models.Model):
    class Theme(models.TextChoices):
        SYSTEM = 'system', _('Sistema')
        LIGHT = 'light', _('Claro')
        DARK = 'dark', _('Oscuro')

    user = models.OneToOneField(User, on_delete=models.CASCADE, related_name='preferences')
    theme = models.CharField(max_length=20, choices=Theme.choices, default=Theme.SYSTEM)

    def __str__(self):
        return f"{self.user.username} Preferences"
