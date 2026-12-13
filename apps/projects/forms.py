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


class LayoutForm(forms.Form):
    """Disposición del IDE de un workspace: qué se ve y cuánto mide cada panel, en píxeles."""

    VIEWS = [
        ('explorer', 'Explorador'), ('search', 'Búsqueda'), ('git', 'Git'), ('agents', 'Agente'),
        ('models', 'Modelos'), ('skills', 'Skills y MCP'), ('audit', 'Auditoría'),
    ]
    PANEL_VIEWS = [('terminal', 'Terminal'), ('output', 'Ejecución'), ('problems', 'Problemas')]
    LIMITS = {'side': (200, 640), 'aside': (240, 720), 'panel': (120, 800)}
    DEFAULTS = {
        'view': 'explorer', 'panel_view': 'terminal',
        'side_open': True, 'aside_open': True, 'panel_open': False,
        'side_size': 280, 'aside_size': 320, 'panel_size': 220,
    }

    view = forms.ChoiceField(choices=VIEWS)
    panel_view = forms.ChoiceField(choices=PANEL_VIEWS)
    side_open = forms.BooleanField(required=False)
    aside_open = forms.BooleanField(required=False)
    panel_open = forms.BooleanField(required=False)
    side_size = forms.IntegerField(min_value=LIMITS['side'][0], max_value=LIMITS['side'][1])
    aside_size = forms.IntegerField(min_value=LIMITS['aside'][0], max_value=LIMITS['aside'][1])
    panel_size = forms.IntegerField(min_value=LIMITS['panel'][0], max_value=LIMITS['panel'][1])

    @classmethod
    def restore(cls, stored):
        """Disposición guardada, o la inicial si falta o ya no es válida."""
        form = cls({**cls.DEFAULTS, **stored} if isinstance(stored, dict) else cls.DEFAULTS)
        return form.cleaned_data if form.is_valid() else dict(cls.DEFAULTS)
