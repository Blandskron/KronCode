from django import forms

from .models import ChatThread


class ThreadSettingsForm(forms.ModelForm):
    class Meta:
        model = ChatThread
        fields = ['title', 'system_prompt']
        labels = {'title': 'Título', 'system_prompt': 'Instrucciones de sistema'}
        widgets = {
            'title': forms.TextInput(attrs={'data-autofocus': ''}),
            'system_prompt': forms.Textarea(attrs={'rows': 5}),
        }
