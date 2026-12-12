"""Adaptador de la API de Google Gemini."""

import time
from urllib.parse import quote

from ..contracts import (
    ContextWindowSpec, EmbeddingResult, HealthResult, ModelCapabilities, NamedToolChoice,
    ReasoningDelta, StreamEnd, TextDelta, ToolCall, ToolCallEvent, UsageMetrics,
)
from ..exceptions import ContentFilteredError, InferenceError, InvalidToolCallError, ProviderUnreachableError
from ..http import iter_sse_json, open_response, parse_endpoint, provider_error, request_json, with_retries
from .base import EventBackend, merge_turns


_FINISH = {"STOP": "stop", "MAX_TOKENS": "length"}
_BLOCKED = {"SAFETY", "RECITATION", "BLOCKLIST", "PROHIBITED_CONTENT", "SPII", "IMAGE_SAFETY"}


def _parts(turn, names):
    if turn.role == "tool":
        return [{"functionResponse": {
            "id": turn.tool_call_id, "name": names.get(turn.tool_call_id, "tool"), "response": {"result": turn.text},
        }}]
    if turn.images:
        return [
            {"text": part.text} if part.type == "text" else
            {"inlineData": {"mimeType": part.media_type, "data": part.data}} for part in turn.content
        ]
    parts = [{"text": turn.text}] if turn.text else []
    for call in turn.tool_calls:
        part = {"functionCall": {"id": call.id, "name": call.name, "args": call.arguments}}
        if call.signature:
            part["thoughtSignature"] = call.signature
        parts.append(part)
    return parts


def build_payload(request, thinking=False):
    names = {call.id: call.name for turn in request.messages for call in turn.tool_calls}
    system = [{"text": turn.text} for turn in request.messages if turn.role == "system" and turn.text]
    config = {"maxOutputTokens": request.max_tokens, "temperature": request.temperature}
    if request.stop_sequences:
        config["stopSequences"] = request.stop_sequences
    if request.response_schema:
        config.update(responseMimeType="application/json", responseJsonSchema=request.response_schema.json_schema)
    if thinking:
        config["thinkingConfig"] = {"includeThoughts": True}
    payload = {
        "contents": [
            {"role": role, "parts": parts} for role, parts in merge_turns(
                request.messages, lambda turn: _parts(turn, names), {"user": "user", "tool": "user", "assistant": "model"})
        ],
        "generationConfig": config,
    }
    if system:
        payload["systemInstruction"] = {"parts": system}
    if request.tools:
        payload["tools"] = [{"functionDeclarations": [
            {"name": tool.name, "description": tool.description, "parametersJsonSchema": tool.parameters}
            for tool in request.tools
        ]}]
        choice = request.tool_choice
        calling = {"mode": "ANY", "allowedFunctionNames": [choice.name]} if isinstance(choice, NamedToolChoice) else {
            "mode": {"auto": "AUTO", "none": "NONE", "required": "ANY"}[choice]}
        payload["toolConfig"] = {"functionCallingConfig": calling}
    return payload


class GeminiAdapter(EventBackend):
    """La clave viaja siempre en `x-goog-api-key`, nunca en la dirección."""

    is_local = False

    def __init__(self, model="", *, base_url="", credential=None, capabilities=None, pricing=None, transport=None):
        self.base_url = parse_endpoint(base_url or "https://generativelanguage.googleapis.com/v1beta")
        self.model = model.removeprefix("models/")
        self.credential = credential or (lambda: None)
        self.pricing = pricing
        self.transport = transport
        self._capabilities = capabilities

    def _auth(self):
        key = self.credential()
        if not key:
            raise provider_error(401, "Falta la clave del proveedor.")
        return {"x-goog-api-key": key}, (key,)

    def _url(self, action=""):
        return f"{self.base_url}/models/{quote(self.model, safe='')}{action}"

    def _request(self, method, url, payload=None, timeout=20):
        headers, secrets = self._auth()
        return request_json(
            method, url, headers=headers, payload=payload, secrets=secrets, timeout=timeout, transport=self.transport)

    def capabilities(self):
        if self._capabilities is None:
            data = self._request("GET", self._url())
            methods = set(data.get("supportedGenerationMethods") or [])
            chat = "generateContent" in methods
            window = data.get("inputTokenLimit")
            self._capabilities = ModelCapabilities(
                supports_native_tools=chat, supports_structured_output=chat, supports_vision=chat,
                supports_reasoning=bool(data.get("thinking")),
                supports_embeddings=bool(methods & {"embedContent", "batchEmbedContents"}),
                context_window=ContextWindowSpec(trained=window) if window else None,
            )
        return self._capabilities

    def _events(self, request, token):
        payload = build_payload(request, self.capabilities().supports_reasoning)
        yield from with_retries(lambda: self._attempt(payload, token), token)

    def _attempt(self, payload, token):
        headers, secrets = self._auth()
        started, first, usage, reason, calls = time.monotonic(), None, {}, None, 0
        with open_response(
            "POST", self._url(":streamGenerateContent?alt=sse"), headers=headers, payload=payload,
            token=token, transport=self.transport, secrets=secrets,
        ) as response:
            for _, chunk in iter_sse_json(response):
                if chunk.get("error"):
                    detail = chunk["error"]
                    raise provider_error(detail.get("code") or 500, str(detail.get("message") or ""), secrets=secrets)
                if (chunk.get("promptFeedback") or {}).get("blockReason"):
                    raise ContentFilteredError()
                usage = chunk.get("usageMetadata") or usage
                for candidate in (chunk.get("candidates") or [])[:1]:
                    for part in (candidate.get("content") or {}).get("parts") or []:
                        if part.get("text") or part.get("functionCall"):
                            first = first or time.monotonic()
                        if part.get("text"):
                            yield (ReasoningDelta if part.get("thought") else TextDelta)(delta=part["text"])
                        if part.get("functionCall"):
                            calls += 1
                            yield ToolCallEvent(call=self._call(part, calls))
                    reason = candidate.get("finishReason") or reason
        if reason in _BLOCKED:
            raise ContentFilteredError()
        if reason == "MALFORMED_FUNCTION_CALL":
            raise InvalidToolCallError()
        if reason is None:
            raise ProviderUnreachableError("La respuesta del proveedor se cortó.")
        prompt = usage.get("promptTokenCount") or 0
        # El razonamiento se cobra como salida.
        completion = (usage.get("candidatesTokenCount") or 0) + (usage.get("thoughtsTokenCount") or 0)
        elapsed = time.monotonic() - first if first else 0
        yield UsageMetrics(
            prompt_tokens=prompt, completion_tokens=completion, ttft_ms=(first - started) * 1000 if first else None,
            tokens_per_second=completion / elapsed if elapsed > 0.01 else None,
            estimated_cost_usd=self.pricing.estimate(prompt, completion) if self.pricing else None,
        )
        yield StreamEnd(finish_reason="tool_calls" if calls else _FINISH.get(reason, "stop"))

    @staticmethod
    def _call(part, number):
        call = part["functionCall"]
        try:
            return ToolCall(
                id=call.get("id") or f"call_{number}", name=call.get("name"), arguments=call.get("args") or {},
                signature=part.get("thoughtSignature"),
            )
        except ValueError:
            raise InvalidToolCallError() from None

    def count_request_tokens(self, request):
        """Conteo exacto de una petición completa. Abre una conexión."""
        payload = build_payload(request)
        payload["model"] = f"models/{self.model}"
        return self._request(
            "POST", self._url(":countTokens"), {"generateContentRequest": payload}).get("totalTokens") or 0

    def embed(self, request):
        data = self._request("POST", self._url(":batchEmbedContents"), {"requests": [
            {"model": f"models/{self.model}", "content": {"parts": [{"text": text}]}} for text in request.texts
        ]}, timeout=120)
        try:
            vectors = [item["values"] for item in data["embeddings"]]
            if len(vectors) != len(request.texts):
                raise ValueError
            return EmbeddingResult.normalized(vectors)
        except (KeyError, TypeError, ValueError):
            raise InferenceError("El proveedor devolvió embeddings que no se pueden leer.") from None

    def list_models(self, timeout=10):
        data = self._request("GET", self.base_url + "/models?pageSize=1000", timeout=timeout)
        return [item["name"].removeprefix("models/") for item in data.get("models") or [] if item.get("name")]

    def health(self):
        try:
            self.list_models(timeout=3)
        except InferenceError as error:
            return HealthResult(status="error", model_name=self.model, error_message=error.message)
        return HealthResult(status="ok", model_name=self.model)
