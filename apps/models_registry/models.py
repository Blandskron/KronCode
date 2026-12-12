from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.validators import MinValueValidator
from django.db import models


class LocalModel(models.Model):
    """Modelo GGUF de este equipo. Los datos salen de su cabecera; el archivo es la referencia."""

    class Status(models.TextChoices):
        OK = "ok", "Disponible"
        INCOMPLETE = "incomplete", "Faltan partes"
        UNSAFE = "unsafe_template", "Plantilla no segura"

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, null=True, blank=True, related_name="linked_models",
        help_text="Quién enlazó un archivo externo. Vacío si está en la carpeta de KronCode")
    name = models.CharField(max_length=200)
    file_path = models.CharField(max_length=1000, help_text="Ruta absoluta del archivo GGUF, o de su primera parte")
    file_size = models.PositiveBigIntegerField(default=0)
    file_count = models.PositiveIntegerField(default=1)
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.OK)
    architecture = models.CharField(max_length=200, blank=True)
    parameters = models.CharField(max_length=200, blank=True, help_text="Ej. 7B, 13B")
    quantization = models.CharField(max_length=20, blank=True, help_text="Ej. Q4_K_M")
    license = models.CharField(max_length=200, blank=True)
    context_length = models.PositiveBigIntegerField(null=True, blank=True)
    capabilities = models.JSONField(default=dict, blank=True)
    shape = models.JSONField(default=dict, blank=True, help_text="Datos para calcular la memoria que necesita")
    source = models.CharField(max_length=200, blank=True, help_text="Repositorio de Hugging Face")
    file_hashes = models.JSONField(default=dict, blank=True, help_text="SHA-256 comprobados al descargar")
    load_options = models.JSONField(default=dict, blank=True, help_text="Ajustes manuales: n_ctx y n_gpu_layers")
    last_benchmark = models.JSONField(default=dict, blank=True)
    added_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["name", "pk"]
        constraints = [
            models.UniqueConstraint(fields=["file_path"], condition=models.Q(user=None), name="unique_managed_model"),
            models.UniqueConstraint(fields=["user", "file_path"], name="unique_linked_model"),
        ]

    @property
    def is_external(self):
        return self.user_id is not None

    def __str__(self):
        return f"{self.name} ({self.quantization})"


class ProviderConfig(models.Model):
    """Motor de inferencia configurado por el usuario. Su clave está en el llavero, nunca aquí."""

    class Kind(models.TextChoices):
        LLAMACPP = "llamacpp", "llama.cpp integrado"
        LLAMA_SERVER = "llama_server", "llama-server"
        OLLAMA = "ollama", "Ollama"
        LMSTUDIO = "lmstudio", "LM Studio"
        OPENAI = "openai", "OpenAI"
        ANTHROPIC = "anthropic", "Anthropic"
        GEMINI = "gemini", "Google Gemini"
        GROQ = "groq", "Groq"
        DEEPSEEK = "deepseek", "DeepSeek"
        OPENROUTER = "openrouter", "OpenRouter"
        AZURE = "azure", "Azure OpenAI"
        CUSTOM = "custom", "Servidor compatible con OpenAI"

    IN_PROCESS = {Kind.LLAMACPP, Kind.LLAMA_SERVER}

    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="inference_providers")
    name = models.CharField(max_length=100)
    kind = models.CharField(max_length=20, choices=Kind.choices)
    base_url = models.CharField(max_length=500, blank=True, help_text="Vacío para usar la dirección del proveedor")
    api_version = models.CharField(max_length=40, blank=True)
    keyring_ref = models.CharField(max_length=64, blank=True, editable=False)
    key_hint = models.CharField(max_length=16, blank=True, editable=False)
    is_enabled = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["name"]
        constraints = [models.UniqueConstraint(fields=["user", "name"], name="unique_provider_name_per_user")]

    def clean(self):
        super().clean()
        from apps.inference.exceptions import EndpointNotAllowedError
        from apps.inference.http import parse_endpoint

        if self.kind in {self.Kind.AZURE, self.Kind.CUSTOM} and not self.base_url:
            raise ValidationError({"base_url": "Este proveedor necesita una dirección."})
        if self.base_url:
            try:
                self.base_url = parse_endpoint(self.base_url)
            except EndpointNotAllowedError as error:
                raise ValidationError({"base_url": error.message}) from None

    def __str__(self):
        return self.name


class ModelRoleAssignment(models.Model):
    """Modelo que usa una persona para cada tarea. Sin asignación se usa el modelo local de `.env`."""

    class Role(models.TextChoices):
        CHAT = "chat", "Chat"
        AGENT = "agent", "Agente"
        FAST = "fast", "Rápido"
        EMBEDDINGS = "embeddings", "Embeddings"

    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="model_roles")
    role = models.CharField(max_length=20, choices=Role.choices)
    provider = models.ForeignKey(ProviderConfig, on_delete=models.CASCADE, related_name="roles")
    model = models.CharField(max_length=1000, help_text="Identificador del modelo o ruta absoluta del GGUF")
    input_price = models.FloatField(
        null=True, blank=True, validators=[MinValueValidator(0)], help_text="USD por millón de tokens")
    output_price = models.FloatField(
        null=True, blank=True, validators=[MinValueValidator(0)], help_text="USD por millón de tokens")

    class Meta:
        constraints = [models.UniqueConstraint(fields=["user", "role"], name="unique_model_per_role")]

    def clean(self):
        super().clean()
        if self.provider_id and self.provider.user_id != self.user_id:
            raise ValidationError({"provider": "El proveedor pertenece a otra cuenta."})

    def __str__(self):
        return f"{self.role}: {self.model}"
