"""Modelos GGUF en un proceso `llama-server` propio, supervisado y en loopback."""

import os
import re
import secrets
import shutil
import socket
import subprocess
import time
from pathlib import Path
from threading import RLock

from django.conf import settings

from apps.core.hardware import run_tool
from apps.core.paths import bundle_root
from apps.runtime.supervisor import ProcessSupervisor

from ..contracts import ContextWindowSpec, HealthResult, ModelCapabilities
from ..exceptions import (
    InferenceError, ModelNotLoadedError, OutOfMemoryInferenceError, ProviderUnreachableError,
)
from ..http import request_json
from ..optimizer import load_model
from .base import estimate_tokens
from .openai_compatible import OpenAICompatibleAdapter


_SERVICE = "llama-server"
_EXECUTABLE = "llama-server.exe" if os.name == "nt" else "llama-server"
_MEMORY_HINTS = ("out of memory", "failed to allocate", "unable to allocate", "not enough memory")
_DEVICE = re.compile(r"^\s+(CUDA|ROCm|HIP|Vulkan|Metal|MTL)\d*:", re.MULTILINE)
_DEVICE_BACKENDS = {"CUDA": "cuda", "ROCm": "rocm", "HIP": "rocm", "Vulkan": "vulkan", "Metal": "metal", "MTL": "metal"}
_DEVICE_TIMEOUT = 10


def find_llama_server():
    """Ruta absoluta del ejecutable, o None. Nunca se busca en la carpeta de trabajo."""
    configured = os.environ.get("KRONCODE_LLAMA_SERVER")
    candidates = [configured] if configured else [
        settings.LOCAL_PATHS.data / "bin" / _EXECUTABLE, bundle_root() / "bin" / _EXECUTABLE,
    ]
    for candidate in map(Path, candidates):
        if candidate.is_absolute() and candidate.is_file():
            return candidate.resolve()
    if configured:
        return None
    for folder in os.environ.get("PATH", "").split(os.pathsep):
        if folder and Path(folder).is_absolute():
            found = shutil.which(str(Path(folder) / _EXECUTABLE))
            if found:
                return Path(found).resolve()
    return None


def engine_backends(command):
    """Aceleradores que este ejecutable puede usar aquí. Vacío si no lo informa: sólo procesador."""
    try:
        output = run_tool(*command, "--list-devices", timeout=_DEVICE_TIMEOUT)
    except (OSError, ValueError, subprocess.SubprocessError):
        return frozenset()
    return frozenset(_DEVICE_BACKENDS[name] for name in _DEVICE.findall(output))


def _free_port():
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        return probe.getsockname()[1]


class LlamaServerAdapter(OpenAICompatibleAdapter):
    """Un modelo cargado. El proceso se inicia al usarlo y se reinicia si terminó."""

    is_local = True

    def __init__(self, *, command=None, load_timeout=300, transport=None):
        super().__init__("custom", base_url="http://127.0.0.1:1", transport=transport)
        self.command = [str(part) for part in command] if command else None
        self.load_timeout = load_timeout
        self.credential = lambda: self._key
        self._key = ""
        self._lock = RLock()
        self._supervisor = None
        self._options = {}
        self._log_start = 0
        self.plan = None
        self.model_path = None
        self.load_count = 0

    @property
    def log_path(self):
        return settings.LOCAL_PATHS.logs / "llama-server.log"

    def load(self, model_path="", *, token=None, **options):
        path = Path(model_path)
        if not path.is_absolute() or path.suffix.lower() != ".gguf" or not path.is_file():
            raise ModelNotLoadedError("No se encontró el archivo GGUF del modelo.")
        with self._lock:
            if self._running() and (self.model_path, self._options) == (path, options):
                return
            self.unload()
            self.model_path, self._options = path, options
            self.model = path.stem
            self._start(token)

    def unload(self):
        with self._lock:
            supervisor, self._supervisor = self._supervisor, None
            self._capabilities = None
            if supervisor is not None:
                supervisor.shutdown()

    def _running(self):
        return self._supervisor is not None and self._supervisor.status(_SERVICE).pid is not None

    def _command(self):
        if self.command is not None:
            return self.command
        executable = find_llama_server()
        if executable is None:
            raise ModelNotLoadedError("No se encontró llama-server en este equipo.")
        return [str(executable)]

    def _arguments(self, command, port, plan, backends):
        arguments = [
            *command, "--host", "127.0.0.1", "--port", str(port), "--model", str(self.model_path),
            "--ctx-size", str(plan.n_ctx), "--n-gpu-layers", str(plan.n_gpu_layers),
            "--threads", str(plan.n_threads), "--batch-size", str(plan.n_batch),
            "--parallel", "1", "--jinja",
        ]
        if plan.cache_type != "f16":
            arguments += ["--cache-type-k", plan.cache_type]
        if backends and not plan.n_gpu_layers:
            # Sin esto, el motor inicia la gráfica y reserva memoria en ella aunque no le toquen capas.
            arguments += ["--device", "none"]
        if self._options.get("embeddings"):
            arguments.append("--embeddings")
        return arguments

    def _start(self, token):
        command = self._command()
        backends = engine_backends(command)
        self.log_path.parent.mkdir(parents=True, exist_ok=True)
        if self.log_path.is_file() and not self.log_path.is_symlink():
            self.log_path.unlink()
        self.plan, _ = load_model(
            self.model_path, backends, lambda plan: self._launch(command, plan, backends, token),
            n_ctx=self._options.get("n_ctx"), n_gpu_layers=self._options.get("n_gpu_layers"))
        self._notice = self.plan.notice
        self.load_count += 1

    def _launch(self, command, plan, backends, token):
        port = _free_port()
        self._key = secrets.token_urlsafe(32)
        self.base_url = f"http://127.0.0.1:{port}"
        # Si se repite la carga, el log conserva el primer intento y sólo se examina el último.
        self._log_start = self.log_path.stat().st_size if self.log_path.is_file() else 0
        self._supervisor = ProcessSupervisor()
        try:
            # La clave va por el entorno: los argumentos son visibles para otros usuarios del equipo.
            self._supervisor.start(
                _SERVICE, self._arguments(command, port, plan, backends), cwd=self.model_path.parent,
                log_path=self.log_path, environment={"LLAMA_API_KEY": self._key},
            )
            self._wait_until_ready(token)
        except BaseException as error:
            self.unload()
            if isinstance(error, (OSError, ValueError, RuntimeError)):
                raise InferenceError("No se pudo iniciar llama-server.") from None
            raise

    def _wait_until_ready(self, token):
        deadline = time.monotonic() + self.load_timeout
        while time.monotonic() < deadline:
            if token is not None:
                token.raise_if_cancelled()
            if not self._running():
                raise self._exit_error()
            try:
                request_json("GET", self.base_url + "/health", timeout=2)
                return
            except InferenceError:
                time.sleep(0.1)
        raise ProviderUnreachableError("El modelo tardó demasiado en cargar.")

    def _exit_error(self):
        try:
            log = self.log_path.read_bytes()[self._log_start:][-32768:].decode("utf-8", "replace").lower()
        except OSError:
            log = ""
        if any(hint in log for hint in _MEMORY_HINTS):
            return OutOfMemoryInferenceError()
        return InferenceError("llama-server terminó al cargar el modelo. Revisa llama-server.log.")

    def _ensure_running(self, token=None):
        with self._lock:
            if self.model_path is None:
                raise ModelNotLoadedError()
            if not self._running():
                self.unload()
                self._start(token)

    # ------------------------------------------------------------------- Peticiones

    def _url(self, path):
        return f"{self.base_url}/v1{path}"

    def _get(self, path, payload=None):
        headers, secret = self._auth()
        return request_json(
            "POST" if payload is not None else "GET", self.base_url + path,
            headers=headers, payload=payload, timeout=30, secrets=secret,
        )

    def capabilities(self):
        with self._lock:
            if self._capabilities is None:
                self._ensure_running()
                self._capabilities = self._inspect(self._get("/props"))
            return self._capabilities

    def _inspect(self, props):
        caps = props.get("chat_template_caps") or {}
        context = (props.get("default_generation_settings") or {}).get("n_ctx") or self.plan.n_ctx
        return ModelCapabilities(
            supports_native_tools=bool(caps.get("supports_tools", "tools" in str(props.get("chat_template") or ""))),
            supports_grammar=True,
            supports_structured_output=True,
            supports_vision=bool((props.get("modalities") or {}).get("vision")),
            supports_embeddings=bool(self._options.get("embeddings")),
            context_window=ContextWindowSpec(trained=context, loaded=context),
        )

    def _events(self, request, token):
        self._ensure_running(token)
        yield from super()._events(request, token)

    def embed(self, request):
        self._ensure_running()
        return super().embed(request)

    def count_tokens(self, text):
        if not self._running():
            return estimate_tokens(text)
        return len(self._get("/tokenize", {"content": text}).get("tokens") or [])

    def list_models(self, timeout=10):
        return [self.model] if self.model else []

    def health(self):
        if not self._running():
            return HealthResult(status="error", error_message="Ningún modelo cargado")
        memory = 0.0
        try:
            import psutil

            memory = psutil.Process(self._supervisor.status(_SERVICE).pid).memory_info().rss / 1024 ** 2
        except Exception:
            pass  # El proceso pudo terminar entre ambas lecturas.
        return HealthResult(status="ok", model_name=self.model, memory_usage_mb=round(memory, 1))
