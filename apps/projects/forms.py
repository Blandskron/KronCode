from django import forms

from .models import Workspace


class WorkspaceForm(forms.ModelForm):
    class Meta:
        model = Workspace
        fields = ['name', 'root_path']
        labels = {'name': 'Nombre', 'root_path': 'Ruta absoluta'}
        widgets = {
            'name': forms.TextInput(attrs={'data-autofocus': ''}),
            'root_path': forms.TextInput(attrs={'spellcheck': 'false'}),
        }
        help_texts = {'root_path': 'Debe existir, ser un directorio y tener permisos de lectura.'}
