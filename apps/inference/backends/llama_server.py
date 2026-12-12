"""Modelos GGUF en un proceso `llama-server` propio, supervisado y en loopback."""

import os
import secrets
import shutil
import socket
import time
from pathlib import Path
from threading import RLock

from django.conf import settings

from apps.core.paths import bundle_root
from apps.runtime.supervisor import ProcessSupervisor

from ..contracts import ContextWindowSpec, HealthResult, ModelCapabilities
from ..exceptions import (
    InferenceError, ModelNotLoadedError, OutOfMemoryInferenceError, ProviderUnreachableError,
)
from ..http import request_json
from .base import estimate_tokens
from .openai_compatible import OpenAICompatibleAdapter


_SERVICE = "llama-server"
_EXECUTABLE = "llama-server.exe" if os.name == "nt" else "llama-server"
_MEMORY_HINTS = ("out of memory", "failed to allocate", "unable to allocate", "not enough memory")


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

    def _arguments(self, port):
        command = self.command
        if command is None:
            executable = find_llama_server()
            if executable is None:
                raise ModelNotLoadedError("No se encontró llama-server en este equipo.")
            command = [str(executable)]
        arguments = [
            *command, "--host", "127.0.0.1", "--port", str(port), "--model", str(self.model_path),
            "--ctx-size", str(self._options.get("n_ctx", 4096)),
            "--n-gpu-layers", str(self._options.get("n_gpu_layers", 0)),
            "--parallel", "1", "--jinja",
        ]
        if self._options.get("embeddings"):
            arguments.append("--embeddings")
        return arguments

    def _start(self, token):
        port = _free_port()
        arguments = self._arguments(port)
        self._key = secrets.token_urlsafe(32)
        self.base_url = f"http://127.0.0.1:{port}"
        self.log_path.parent.mkdir(parents=True, exist_ok=True)
        if self.log_path.is_file() and not self.log_path.is_symlink():
            self.log_path.unlink()
        self._supervisor = ProcessSupervisor()
        try:
            # La clave va por el entorno: los argumentos son visibles para otros usuarios del equipo.
            self._supervisor.start(
                _SERVICE, arguments, cwd=self.model_path.parent, log_path=self.log_path,
                environment={"LLAMA_API_KEY": self._key},
            )
            self._wait_until_ready(token)
        except BaseException as error:
            self.unload()
            if isinstance(error, (OSError, ValueError, RuntimeError)):
                raise InferenceError("No se pudo iniciar llama-server.") from None
            raise
        self.load_count += 1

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
            log = self.log_path.read_bytes()[-32768:].decode("utf-8", "replace").lower()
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
        context = (props.get("default_generation_settings") or {}).get("n_ctx") or self._options.get("n_ctx", 4096)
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
