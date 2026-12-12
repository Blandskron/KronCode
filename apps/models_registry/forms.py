from django import forms

from . import manager
from .models import ModelRoleAssignment, ProviderConfig


DEFAULT = "default"
CURRENT = "current"


class LinkForm(forms.Form):
    path = forms.CharField(
        label="Ruta completa", max_length=1000,
        help_text="Un archivo .gguf o una carpeta con modelos. Se enlazan sin copiarlos ni moverlos.",
        widget=forms.TextInput(attrs={"spellcheck": "false", "data-autofocus": ""}))


class LoadOptionsForm(forms.Form):
    n_ctx = forms.IntegerField(
        label="Contexto en tokens", required=False, min_value=manager.MIN_CONTEXT, max_value=manager.MAX_CONTEXT,
        help_text="Vacío para que KronCode lo elija. Un contexto mayor ocupa más memoria.")
    n_gpu_layers = forms.IntegerField(
        label="Capas en la gráfica", required=False, min_value=0, max_value=10_000,
        help_text="Vacío para que KronCode lo elija. Con 0 sólo se usa el procesador.")


class HubKeyForm(forms.Form):
    token = forms.CharField(
        label="Clave de Hugging Face", max_length=1024,
        help_text="Sólo hace falta para repositorios privados o con licencia que aceptar.",
        widget=forms.PasswordInput(attrs={"autocomplete": "off"}))


class ProviderForm(forms.ModelForm):
    api_key = forms.CharField(
        label="Clave de API", required=False, max_length=1024,
        widget=forms.PasswordInput(attrs={"autocomplete": "off"}))

    class Meta:
        model = ProviderConfig
        fields = ["kind", "name", "base_url", "api_version", "is_enabled"]
        labels = {"kind": "Proveedor", "name": "Nombre", "base_url": "Dirección", "api_version": "Versión de la API",
                  "is_enabled": "Estado"}
        help_texts = {
            "base_url": "Vacío para usar la dirección oficial. Obligatoria en Azure y en servidores compatibles.",
            "api_version": "Sólo para Azure OpenAI.",
            "is_enabled": "Desactivado, ninguna tarea puede usarlo.",
        }
        widgets = {"base_url": forms.TextInput(attrs={"spellcheck": "false"}),
                   "is_enabled": forms.Select(choices=[(True, "Activado"), (False, "Desactivado")])}

    field_order = ["kind", "name", "base_url", "api_key", "api_version", "is_enabled"]

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["kind"].choices = [
            choice for choice in ProviderConfig.Kind.choices if choice[0] not in ProviderConfig.IN_PROCESS]
        self.fields["api_key"].help_text = (
            "Ya hay una guardada. Escribe otra sólo para sustituirla." if self.instance.keyring_ref
            else "Se guarda en el llavero del sistema. No hace falta en Ollama ni LM Studio.")
        # `_post_clean` cambia la instancia: se guarda a quién pertenecía la clave.
        self._owner = self.instance.kind, self.instance.base_url

    def clean(self):
        data = super().clean()
        name = data.get("name")
        if name and ProviderConfig.objects.filter(user=self.instance.user, name=name).exclude(pk=self.instance.pk).exists():
            self.add_error("name", "Ya tienes un proveedor con ese nombre.")
        return data

    def _post_clean(self):
        super()._post_clean()
        # Una clave guardada no debe llegar a otro servidor sin que la persona la escriba de nuevo.
        if self.instance.keyring_ref and not self.cleaned_data.get("api_key") and not self.errors \
                and (self.instance.kind, self.instance.base_url) != self._owner:
            self.add_error("api_key", "Cambió el proveedor o su dirección: escribe la clave de nuevo o bórrala antes.")


class RoleForm(forms.Form):
    """Modelo de una tarea: el predeterminado, uno del catálogo o el de un proveedor."""

    source = forms.ChoiceField(label="Modelo")
    model = forms.CharField(
        label="Identificador del modelo", required=False, max_length=500,
        help_text="Sólo para proveedores, tal como lo nombra el servicio.",
        widget=forms.TextInput(attrs={"spellcheck": "false", "autocomplete": "off"}))
    input_price = forms.FloatField(
        label="Precio de entrada", required=False, min_value=0, help_text="Opcional. USD por millón de tokens.")
    output_price = forms.FloatField(
        label="Precio de salida", required=False, min_value=0, help_text="Opcional. USD por millón de tokens.")

    def __init__(self, role, models, providers, assignment=None, data=None):
        """`models` son las fichas utilizables; `providers`, pares de proveedor y si es local."""
        self.role = ModelRoleAssignment.Role(role)
        self.models = {f"catalog:{model.pk}": model for model in models}
        self.providers = {f"{'local' if local else 'remote'}:{item.pk}": item for item, local in providers}
        source, initial = DEFAULT, {}
        choices = [(DEFAULT, "Predeterminado")]
        if assignment is not None and assignment.provider.kind in ProviderConfig.IN_PROCESS:
            source = next((key for key, model in self.models.items() if model.file_path == assignment.model), CURRENT)
        elif assignment is not None:
            source = next((key for key, item in self.providers.items() if item.pk == assignment.provider_id), CURRENT)
            initial = {"model": assignment.model, "input_price": assignment.input_price,
                       "output_price": assignment.output_price}
        if source == CURRENT:
            choices.append((CURRENT, "El actual, que ya no está disponible"))
        for label, options in (
            ("En este equipo", [(key, model.name) for key, model in self.models.items()]),
            ("Servidores de este equipo", self._options("local")), ("Proveedores remotos", self._options("remote")),
        ):
            if options:
                choices.append((label, options))
        self.is_remote = source.startswith("remote:")
        super().__init__(data, prefix=self.role.value, initial={"source": source, **initial})
        self.fields["source"].choices = choices
        self.fields["model"].widget.attrs["list"] = f"{self.role.value}-models"

    def _options(self, place):
        return [(key, item.name) for key, item in self.providers.items() if key.startswith(place)]

    def clean(self):
        data = super().clean()
        if data.get("source") in self.providers:
            if not data.get("model"):
                self.add_error("model", "Escribe el identificador del modelo.")
            if (data.get("input_price") is None) != (data.get("output_price") is None) \
                    and not {"input_price", "output_price"} & self.errors.keys():
                self.add_error("output_price", "Indica los dos precios o ninguno.")
        return data

    def apply(self, user):
        data = self.cleaned_data
        source = data["source"]
        if source == DEFAULT:
            manager.unassign(user, self.role)
        elif source in self.models:
            manager.assign(user, self.role, self.models[source])
        elif source in self.providers:
            manager.assign_served(user, self.role, self.providers[source], data["model"],
                                  input_price=data["input_price"], output_price=data["output_price"])
