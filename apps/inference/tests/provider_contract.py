"""Utilidades comunes de las pruebas de contrato de los proveedores."""

import json

import httpx

from apps.inference.contracts import ChatRequest


KEY = "clave-0123456789abcdef"
PNG = "iVBORw0KGgo="
TOOL = {"name": "read_file", "description": "Lee", "parameters": {"type": "object", "properties": {"path": {"type": "string"}}}}


def sse(*values, done=True, names=()):
    lines = []
    for position, value in enumerate(values):
        if position < len(names):
            lines.append(f"event: {names[position]}\n")
        lines.append(f"data: {json.dumps(value, ensure_ascii=False)}\n\n")
    return "".join(lines) + ("data: [DONE]\n\n" if done else "")


class Fragmented(httpx.SyncByteStream):
    """Entregar el cuerpo en trozos que cortan líneas y caracteres."""

    def __init__(self, body, size=7):
        self.body, self.size, self.closed = body.encode(), size, False

    def __iter__(self):
        for start in range(0, len(self.body), self.size):
            yield self.body[start:start + self.size]

    def close(self):
        self.closed = True


class Server:
    """Transporte que responde en orden y guarda las peticiones."""

    def __init__(self, *responses):
        self.responses = list(responses)
        self.requests = []

    def transport(self):
        return httpx.MockTransport(self._handle)

    def _handle(self, request):
        self.requests.append(request)
        answer = self.responses.pop(0)
        if isinstance(answer, Exception):
            raise answer
        if isinstance(answer, httpx.Response):
            return answer
        if isinstance(answer, str):
            return httpx.Response(200, headers={"content-type": "text/event-stream"}, stream=Fragmented(answer))
        return httpx.Response(200, json=answer)

    def body(self, number=-1):
        return json.loads(self.requests[number].content)


def chat(*messages, **fields):
    return ChatRequest(messages=list(messages) or [{"role": "user", "content": "hola"}], **fields)


def conversation(images=True):
    """Turnos que usan todo lo que debe traducir un adaptador."""
    return [
        {"role": "system", "content": "Sé breve"},
        {"role": "user", "content": [
            {"type": "text", "text": "mira"}, {"type": "image", "media_type": "image/png", "data": PNG},
        ] if images else "mira"},
        {"role": "assistant", "content": "", "tool_calls": [{"id": "c1", "name": "read_file", "arguments": {"path": "a"}}]},
        {"role": "tool", "content": "contenido", "tool_call_id": "c1"},
    ]


def text(events):
    return "".join(event.delta for event in events if event.type == "text_delta")
