from django import forms
from django.contrib.auth.forms import UserCreationForm

from .models import User, UserPreferences


class RegistrationForm(UserCreationForm):
    class Meta(UserCreationForm.Meta):
        model = User


class ThemeForm(forms.ModelForm):
    class Meta:
        model = UserPreferences
        fields = ['theme']
        labels = {'theme': 'Tema'}
