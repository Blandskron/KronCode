"""Adaptador de la API Messages de Anthropic."""

import time
from contextlib import closing

from ..contracts import (
    ContextWindowSpec, HealthResult, ModelCapabilities, NamedToolChoice, ReasoningDelta,
    StreamEnd, TextDelta, ToolCallEvent, UsageMetrics,
)
from ..exceptions import ContentFilteredError, InferenceError, ProviderUnreachableError
from ..http import (
    iter_sse_json, open_response, parse_endpoint, provider_error, rate_limit_status, request_json, with_retries,
)
from .base import EventBackend, build_tool_call, merge_turns


API_VERSION = "2026-10-21"
_FINISH = {
    "end_turn": "stop", "stop_sequence": "stop", "tool_use": "tool_calls",
    "max_tokens": "length", "model_context_window_exceeded": "length",
}


def _blocks(turn):
    if turn.role == "tool":
        return [{"type": "tool_result", "tool_use_id": turn.tool_call_id, "content": turn.text}]
    if turn.images:
        return [
            {"type": "text", "text": part.text} if part.type == "text" else
            {"type": "image", "source": {"type": "base64", "media_type": part.media_type, "data": part.data}}
            for part in turn.content
        ]
    # La API rechaza los bloques de texto vacíos.
    blocks = [{"type": "text", "text": turn.text}] if turn.text.strip() else []
    return blocks + [
        {"type": "tool_use", "id": call.id, "name": call.name, "input": call.arguments} for call in turn.tool_calls
    ]


def build_payload(request, model, thinking=False):
    """Traducir la petición. `temperature` no se envía: esta versión de la API la rechaza."""
    system = "\n\n".join(turn.text for turn in request.messages if turn.role == "system" and turn.text)
    payload = {
        "model": model,
        "max_tokens": request.max_tokens,
        "messages": [
            {"role": role, "content": blocks}
            for role, blocks in merge_turns(request.messages, _blocks, {"user": "user", "tool": "user", "assistant": "assistant"})
        ],
        "cache_control": {"type": "ephemeral"},
        "stream": True,
    }
    if system:
        payload["system"] = system
    if request.stop_sequences:
        payload["stop_sequences"] = request.stop_sequences
    if thinking:
        payload["thinking"] = {"type": "adaptive", "display": "summarized"}
    if request.tools:
        payload["tools"] = [
            {"name": tool.name, "description": tool.description, "input_schema": tool.parameters} for tool in request.tools
        ]
        choice = request.tool_choice
        payload["tool_choice"] = (
            {"type": "tool", "name": choice.name} if isinstance(choice, NamedToolChoice)
            else {"type": {"required": "any"}.get(choice, choice)}
        )
    if request.response_schema:
        payload["output_config"] = {"format": {"type": "json_schema", "schema": request.response_schema.json_schema}}
    return payload


def relax_tool_choice(payload):
    """Sustituir la herramienta forzada, que los modelos recientes rechazan, por una instrucción."""
    choice = payload.get("tool_choice") or {}
    if choice.get("type") not in {"tool", "any"}:
        return False
    target = f"la herramienta `{choice['name']}`" if choice["type"] == "tool" else "una de las herramientas disponibles"
    payload["tool_choice"] = {"type": "auto"}
    payload["system"] = f"{payload.get('system', '')}\n\nResponde siempre llamando a {target}.".strip()
    return True


class AnthropicMessagesAdapter(EventBackend):
    is_local = False

    def __init__(self, model="", *, base_url="", credential=None, capabilities=None, pricing=None, transport=None):
        self.base_url = parse_endpoint(base_url or "https://api.anthropic.com")
        self.model = model
        self.credential = credential or (lambda: None)
        self.pricing = pricing
        self.transport = transport
        self._capabilities = capabilities

    def _auth(self):
        key = self.credential()
        if not key:
            raise provider_error(401, "Falta la clave del proveedor.")
        return {"x-api-key": key, "anthropic-version": API_VERSION}, (key,)

    def _request(self, method, path, payload=None, timeout=20):
        headers, secrets = self._auth()
        return request_json(
            method, self.base_url + path, headers=headers, payload=payload, secrets=secrets,
            timeout=timeout, transport=self.transport,
        )

    def capabilities(self):
        if self._capabilities is None:
            data = self._request("GET", f"/v1/models/{self.model}")
            tree = data.get("capabilities") or {}

            def supported(*path):
                node = tree
                for name in path:
                    node = node.get(name) if isinstance(node, dict) else None
                return bool(isinstance(node, dict) and node.get("supported"))

            window = data.get("max_input_tokens")
            self._capabilities = ModelCapabilities(
                supports_native_tools=True,
                supports_structured_output=supported("structured_outputs"),
                supports_vision=supported("image_input"),
                supports_reasoning=supported("thinking", "types", "adaptive"),
                context_window=ContextWindowSpec(trained=window) if window else None,
            )
        return self._capabilities

    def _events(self, request, token):
        payload = build_payload(request, self.model, self.capabilities().supports_reasoning)
        try:
            with closing(with_retries(lambda: self._attempt(payload, token), token)) as events:
                yield from events
        except InferenceError as error:
            if error.status != 400 or error.code != "inference_error" or not relax_tool_choice(payload):
                raise
            yield from with_retries(lambda: self._attempt(payload, token), token)

    def _attempt(self, payload, token):
        headers, secrets = self._auth()
        started, first, usage, blocks, reason, finished = time.monotonic(), None, {}, {}, None, False
        with open_response(
            "POST", self.base_url + "/v1/messages", headers=headers, payload=payload,
            token=token, transport=self.transport, secrets=secrets,
        ) as response:
            for _, event in iter_sse_json(response):
                kind = event.get("type")
                if kind == "error":
                    detail = event.get("error") or {}
                    status = {"rate_limit_error": 429, "authentication_error": 401, "billing_error": 402,
                              "invalid_request_error": 422}.get(detail.get("type"), 529)
                    raise provider_error(status, str(detail.get("message") or ""), secrets=secrets)
                if kind == "message_start":
                    usage.update((event.get("message") or {}).get("usage") or {})
                elif kind == "content_block_start" and (event.get("content_block") or {}).get("type") == "tool_use":
                    first = first or time.monotonic()
                    block = event["content_block"]
                    blocks[event.get("index")] = [block.get("id"), block.get("name"), ""]
                elif kind == "content_block_delta":
                    delta = event.get("delta") or {}
                    if delta.get("type") == "text_delta" and delta.get("text"):
                        first = first or time.monotonic()
                        yield TextDelta(delta=delta["text"])
                    elif delta.get("type") == "thinking_delta" and delta.get("thinking"):
                        first = first or time.monotonic()
                        yield ReasoningDelta(delta=delta["thinking"])
                    elif delta.get("type") == "input_json_delta" and event.get("index") in blocks:
                        blocks[event["index"]][2] += delta.get("partial_json") or ""
                elif kind == "message_delta":
                    reason = (event.get("delta") or {}).get("stop_reason") or reason
                    usage.update({key: value for key, value in (event.get("usage") or {}).items() if value is not None})
                elif kind == "message_stop":
                    finished = True
            limits = rate_limit_status(response.headers, "anthropic-ratelimit-", "requests-remaining", "tokens-remaining")
        if reason == "refusal":
            raise ContentFilteredError()
        if not finished:
            raise ProviderUnreachableError("La respuesta del proveedor se cortó.")
        # Una llamada cortada por `max_tokens` puede tener argumentos incompletos.
        if _FINISH.get(reason) == "tool_calls":
            for call_id, name, arguments in blocks.values():
                yield ToolCallEvent(call=build_tool_call(call_id, name, arguments))
        yield self._metrics(usage, started, first, limits)
        yield StreamEnd(finish_reason=_FINISH.get(reason, "stop"))

    def _metrics(self, usage, started, first, limits):
        fresh, written, read = (
            usage.get(key) or 0 for key in ("input_tokens", "cache_creation_input_tokens", "cache_read_input_tokens"))
        completion = usage.get("output_tokens") or 0
        elapsed = time.monotonic() - first if first else 0
        return UsageMetrics(
            prompt_tokens=fresh + written + read, completion_tokens=completion,
            ttft_ms=(first - started) * 1000 if first else None,
            tokens_per_second=completion / elapsed if elapsed > 0.01 else None,
            # La caché cuesta más al escribirla y mucho menos al leerla.
            estimated_cost_usd=(
                self.pricing.estimate(fresh + 1.25 * written + 0.1 * read, completion) if self.pricing else None),
            rate_limit=limits,
        )

    def count_request_tokens(self, request):
        """Conteo exacto de una petición completa. Abre una conexión."""
        payload = build_payload(request, self.model)
        relax_tool_choice(payload)
        for field in ("stream", "max_tokens", "stop_sequences"):
            payload.pop(field, None)
        return self._request("POST", "/v1/messages/count_tokens", payload).get("input_tokens") or 0

    def list_models(self, timeout=10):
        data = self._request("GET", "/v1/models?limit=1000", timeout=timeout)
        return [item["id"] for item in data.get("data") or [] if isinstance(item, dict) and item.get("id")]

    def health(self):
        try:
            self.list_models(timeout=3)
        except InferenceError as error:
            return HealthResult(status="error", model_name=self.model, error_message=error.message)
        return HealthResult(status="ok", model_name=self.model)
