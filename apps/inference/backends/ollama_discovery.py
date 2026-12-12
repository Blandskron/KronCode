"""Capacidades reales de los modelos de Ollama, que su API compatible no informa."""

import re

from ..contracts import ContextWindowSpec, ModelCapabilities
from ..http import request_json


# Ollama recorta el contexto en silencio a este valor si el modelo no fija `num_ctx`.
DEFAULT_CONTEXT = 4096
_NUM_CTX = re.compile(r"^num_ctx\s+(\d+)\s*$", re.MULTILINE)


def _root(base_url):
    return base_url.removesuffix("/v1")


def list_models(base_url, *, transport=None):
    data = request_json("GET", _root(base_url) + "/api/tags", timeout=5, transport=transport)
    return [item["name"] for item in data.get("models") or [] if isinstance(item, dict) and item.get("name")]


def inspect(base_url, model, *, transport=None):
    data = request_json(
        "POST", _root(base_url) + "/api/show", payload={"model": model}, timeout=10, transport=transport,
    )
    declared = set(data.get("capabilities") or [])
    info = data.get("model_info") or {}
    trained = next(
        (value for key, value in info.items() if key.endswith(".context_length") and isinstance(value, int) and value > 0),
        None,
    )
    configured = _NUM_CTX.search(str(data.get("parameters") or ""))
    loaded = int(configured.group(1)) if configured else DEFAULT_CONTEXT
    return ModelCapabilities(
        supports_native_tools="tools" in declared,
        supports_structured_output="completion" in declared,
        supports_vision="vision" in declared,
        supports_reasoning="thinking" in declared,
        supports_embeddings="embedding" in declared,
        context_window=ContextWindowSpec(trained=trained or loaded or DEFAULT_CONTEXT, loaded=loaded or None),
    )
