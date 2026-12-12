"""Adaptador del protocolo `/chat/completions` para servidores locales y remotos."""

import json
import re
import time
from contextlib import closing
from dataclasses import dataclass
from urllib.parse import quote, urlencode

from ..contracts import (
    EmbeddingResult, HealthResult, ModelCapabilities, NamedToolChoice, ReasoningDelta,
    StreamEnd, TextDelta, ToolCallEvent, UsageMetrics,
)
from ..exceptions import ContentFilteredError, InferenceError, ProviderUnreachableError
from ..http import (
    is_loopback_url, iter_sse_json, open_response, parse_endpoint, provider_error,
    rate_limit_status, request_json, with_retries,
)
from . import ollama_discovery
from .base import EventBackend, ThinkTagSplitter, build_tool_call


@dataclass(frozen=True)
class ProviderProfile:
    base_url: str = ""
    auth: str = "bearer"
    requires_key: bool = True
    max_tokens_field: str = "max_tokens"
    capabilities: ModelCapabilities = ModelCapabilities()


_TOOLS = ModelCapabilities(supports_native_tools=True)
_FULL = ModelCapabilities(supports_native_tools=True, supports_structured_output=True, supports_vision=True)

# Son valores iniciales: la configuración de cada modelo puede sustituir las capacidades.
PROFILES = {
    "ollama": ProviderProfile("http://127.0.0.1:11434/v1", requires_key=False),
    "lmstudio": ProviderProfile("http://127.0.0.1:1234/v1", requires_key=False),
    "openai": ProviderProfile("https://api.openai.com/v1", max_tokens_field="max_completion_tokens", capabilities=_FULL),
    "groq": ProviderProfile("https://api.groq.com/openai/v1", capabilities=_TOOLS),
    "deepseek": ProviderProfile(
        "https://api.deepseek.com/v1",
        capabilities=ModelCapabilities(supports_native_tools=True, supports_reasoning=True),
    ),
    "openrouter": ProviderProfile("https://openrouter.ai/api/v1", capabilities=_TOOLS),
    "azure": ProviderProfile(auth="api-key", max_tokens_field="max_completion_tokens", capabilities=_FULL),
    "custom": ProviderProfile(requires_key=False),
}
_FINISH = {"stop": "stop", "length": "length", "tool_calls": "tool_calls", "function_call": "tool_calls"}


def _content(turn):
    if not turn.images:
        return turn.text
    return [
        {"type": "text", "text": part.text} if part.type == "text" else
        {"type": "image_url", "image_url": {"url": f"data:{part.media_type};base64,{part.data}"}}
        for part in turn.content
    ]


def _message(turn):
    message = {"role": turn.role, "content": _content(turn)}
    if turn.tool_calls:
        message["tool_calls"] = [
            {"id": call.id, "type": "function", "function": {
                "name": call.name, "arguments": json.dumps(call.arguments, ensure_ascii=False),
            }} for call in turn.tool_calls
        ]
    if turn.tool_call_id:
        message["tool_call_id"] = turn.tool_call_id
    return message


def build_payload(request, model, max_tokens_field="max_tokens"):
    payload = {
        "model": model,
        "messages": [_message(turn) for turn in request.messages],
        "temperature": request.temperature,
        max_tokens_field: request.max_tokens,
        "stream": True,
        "stream_options": {"include_usage": True},
    }
    if request.stop_sequences:
        payload["stop"] = request.stop_sequences
    if request.seed is not None:
        payload["seed"] = request.seed
    if request.tools:
        payload["tools"] = [{"type": "function", "function": tool.model_dump()} for tool in request.tools]
        choice = request.tool_choice
        payload["tool_choice"] = (
            {"type": "function", "function": {"name": choice.name}} if isinstance(choice, NamedToolChoice) else choice
        )
    if request.response_schema:
        schema = request.response_schema
        payload["response_format"] = {
            "type": "json_schema", "json_schema": {"name": schema.name, "schema": schema.json_schema},
        }
    return payload


def degrade(payload, message):
    """Quitar el parámetro opcional que el servidor rechazó. Devuelve False si no hay ninguno."""
    for field, other in (("max_tokens", "max_completion_tokens"), ("max_completion_tokens", "max_tokens")):
        if field in payload and field in message:
            payload[other] = payload.pop(field)
            return True
    for field in ("stream_options", "temperature", "seed"):
        if field in payload and field in message:
            del payload[field]
            return True
    return False


class ChunkAssembler:
    """Reunir los fragmentos `chat.completion.chunk` en eventos tipados."""

    def __init__(self):
        self.started = time.monotonic()
        self.first_token = None
        self.finish = None
        self.calls = {}
        self.usage = {}
        self.timings = {}
        self.think = ThinkTagSplitter()

    def feed(self, chunk):
        if isinstance(chunk.get("usage"), dict):
            self.usage = chunk["usage"]
        if isinstance(chunk.get("timings"), dict):
            self.timings = chunk["timings"]
        for choice in (chunk.get("choices") or [])[:1]:
            delta = choice.get("delta") or {}
            reasoning = delta.get("reasoning_content") or delta.get("reasoning")
            if isinstance(reasoning, str) and reasoning:
                self._mark()
                yield ReasoningDelta(delta=reasoning)
            if delta.get("content"):
                self._mark()
                yield from self.think.feed(delta["content"])
            for position, fragment in enumerate(delta.get("tool_calls") or []):
                self._mark()
                self._collect(position, fragment)
            if choice.get("finish_reason"):
                self.finish = choice["finish_reason"]

    def _mark(self):
        if self.first_token is None:
            self.first_token = time.monotonic()

    def _collect(self, position, fragment):
        index = fragment.get("index")
        call = self.calls.setdefault(position if index is None else index, {"id": "", "name": "", "arguments": ""})
        function = fragment.get("function") or {}
        call["id"] = fragment.get("id") or call["id"]
        call["name"] = function.get("name") or call["name"]
        arguments = function.get("arguments")
        if isinstance(arguments, dict):
            arguments = json.dumps(arguments)
        call["arguments"] += arguments or ""

    def close(self, completed, pricing=None, rate_limit=None):
        yield from self.think.flush()
        if self.finish == "content_filter":
            raise ContentFilteredError()
        if self.finish is None and not completed:
            raise ProviderUnreachableError("La respuesta del proveedor se cortó.")
        if self.finish != "length":
            for number, call in enumerate(self.calls.values(), 1):
                yield ToolCallEvent(call=build_tool_call(call["id"] or f"call_{number}", call["name"], call["arguments"]))
        if self.usage or self.timings:
            yield self._metrics(pricing, rate_limit)
        # Algunos servidores indican `stop` aunque hayan pedido herramientas.
        reason = "tool_calls" if self.calls and self.finish != "length" else _FINISH.get(self.finish, "stop")
        yield StreamEnd(finish_reason=reason)

    def _metrics(self, pricing, rate_limit):
        prompt = self.usage.get("prompt_tokens") or self.timings.get("prompt_n") or 0
        completion = self.usage.get("completion_tokens") or self.timings.get("predicted_n") or 0
        ttft = speed = None
        if self.first_token is not None:
            ttft = (self.first_token - self.started) * 1000
            elapsed = time.monotonic() - self.first_token
            speed = completion / elapsed if elapsed > 0.01 else None
        return UsageMetrics(
            prompt_tokens=prompt, completion_tokens=completion, ttft_ms=ttft,
            tokens_per_second=self.timings.get("predicted_per_second") or speed,
            estimated_cost_usd=pricing.estimate(prompt, completion) if pricing else None, rate_limit=rate_limit,
        )


class OpenAICompatibleAdapter(EventBackend):
    """Cliente de un modelo en un proveedor. `credential` se consulta en cada petición."""

    def __init__(self, profile="custom", model="", *, base_url="", credential=None, api_version="",
                 capabilities=None, pricing=None, transport=None):
        self.profile_name = profile
        self.profile = PROFILES[profile]
        self.base_url = parse_endpoint(base_url or self.profile.base_url)
        self.model = model
        self.credential = credential or (lambda: None)
        self.api_version = api_version
        self.pricing = pricing
        self.transport = transport
        self._capabilities = capabilities

    @property
    def is_local(self):
        # Ollama reenvía a su nube los modelos con la etiqueta `cloud`, aunque el servidor sea local.
        in_cloud = self.profile_name == "ollama" and re.search(r"[:-]cloud$", self.model, re.IGNORECASE)
        return is_loopback_url(self.base_url) and not in_cloud

    def capabilities(self):
        if self._capabilities is None:
            if self.profile_name == "ollama":
                self._capabilities = ollama_discovery.inspect(self.base_url, self.model, transport=self.transport)
            else:
                self._capabilities = self.profile.capabilities
        return self._capabilities

    def _url(self, path):
        if self.profile_name != "azure":
            return self.base_url + path
        query = urlencode({"api-version": self.api_version or "2024-10-21"})
        return f"{self.base_url}/openai/deployments/{quote(self.model, safe='')}{path}?{query}"

    def _auth(self):
        """Devolver las cabeceras y los secretos que no deben aparecer en errores."""
        key = self.credential()
        if not key:
            if self.profile.requires_key:
                raise provider_error(401, "Falta la clave del proveedor.")
            return {}, ()
        return ({"api-key": key} if self.profile.auth == "api-key" else {"Authorization": f"Bearer {key}"}), (key,)

    def _events(self, request, token):
        payload = build_payload(request, self.model, self.profile.max_tokens_field)
        yield from with_retries(lambda: self._stream(payload, token), token)

    def _stream(self, payload, token):
        for remaining in (3, 2, 1, 0):
            try:
                with closing(self._attempt(payload, token)) as events:
                    yield from events
                return
            except InferenceError as error:
                # El servidor rechazó la petición completa, así que aún no se emitió nada.
                if error.status not in {400, 422} or not remaining or not degrade(payload, error.message):
                    raise

    def _attempt(self, payload, token):
        headers, secrets = self._auth()
        assembler, completed = ChunkAssembler(), False
        with open_response(
            "POST", self._url("/chat/completions"), headers=headers, payload=payload,
            token=token, transport=self.transport, secrets=secrets,
        ) as response:
            for event, chunk in iter_sse_json(response):
                completed = completed or event == "[DONE]"
                if chunk.get("error"):
                    detail = chunk["error"] if isinstance(chunk["error"], dict) else {"message": chunk["error"]}
                    status = detail.get("code")
                    raise provider_error(
                        status if isinstance(status, int) and 400 <= status < 600 else 500,
                        str(detail.get("message") or ""), str(detail.get("type") or ""), secrets=secrets,
                    )
                yield from assembler.feed(chunk)
            yield from assembler.close(completed, self.pricing, rate_limit_status(response.headers))

    def embed(self, request):
        headers, secrets = self._auth()
        data = request_json(
            "POST", self._url("/embeddings"), headers=headers, secrets=secrets, transport=self.transport,
            payload={"model": self.model, "input": request.texts},
        )
        try:
            items = sorted(data["data"], key=lambda item: item["index"])
            if len(items) != len(request.texts):
                raise ValueError
            return EmbeddingResult.normalized(
                [item["embedding"] for item in items],
                prompt_tokens=(data.get("usage") or {}).get("prompt_tokens") or 0,
            )
        except (KeyError, TypeError, ValueError):
            raise InferenceError("El proveedor devolvió embeddings que no se pueden leer.") from None

    def list_models(self, timeout=10):
        headers, secrets = self._auth()
        data = request_json(
            "GET", self.base_url + "/models", headers=headers, secrets=secrets, timeout=timeout, transport=self.transport,
        )
        return [item["id"] for item in data.get("data") or [] if isinstance(item, dict) and item.get("id")]

    def health(self):
        if self.profile_name == "azure":
            return HealthResult(status="ok", model_name=self.model)
        try:
            self.list_models(timeout=3)
        except InferenceError as error:
            return HealthResult(status="error", model_name=self.model, error_message=error.message)
        return HealthResult(status="ok", model_name=self.model)
