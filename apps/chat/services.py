"""Respuesta del asistente: historial que cabe en el modelo, stream y métricas."""

import math
import time
from contextlib import closing

from apps.inference.backends.base import estimate_tokens
from apps.inference.cancellation import cancellations
from apps.inference.contracts import ChatRequest, ChatTurn
from apps.inference.exceptions import ContextOverflowError, InferenceError
from apps.inference.gateway import InferenceGateway

from .models import ChatMessage, ChatThread


DEFAULT_SYSTEM = "Eres un asistente útil. Responde en español."
MAX_REPLY = 4096
MIN_REPLY = 256
# Tokens que la plantilla de chat añade a cada turno, con margen.
TURN_OVERHEAD = 8
# Ventana supuesta si el proveedor no la informa, según el modelo sea local o remoto.
UNKNOWN_WINDOW = {True: 4096, False: 32768}


def cancel_key(thread_id, request_id):
    """Clave de una petición en curso. Incluye el hilo para que nadie cancele la de otro."""
    return f"chat:{thread_id}:{request_id}"


def build_request(thread):
    turns = [ChatTurn(role="system", content=thread.system_prompt or DEFAULT_SYSTEM)]
    for role, content in thread.messages.order_by("created_at", "pk").values_list("role", "content"):
        if content:
            turns.append(ChatTurn(role=role, content=content))
    return ChatRequest(messages=turns, stream=True)


def _merge(turns):
    """Unir los turnos seguidos del mismo rol: muchas plantillas exigen que se alternen."""
    merged = []
    for turn in turns:
        if merged and merged[-1].role == turn.role:
            turn = ChatTurn(role=turn.role, content=f"{merged.pop().content}\n\n{turn.content}")
        merged.append(turn)
    return merged


def fit_history(backend, request):
    """Conservar los mensajes más recientes que caben en la ventana del modelo.

    Devuelve la petición ajustada, los tokens contados y cuántos mensajes quedaron fuera.
    """
    local = getattr(backend, "is_local", True)
    known = backend.capabilities().context_window
    window = known.effective if known else UNKNOWN_WINDOW[local]
    reply = min(MAX_REPLY, window // 2)
    # Contar con exactitud en un proveedor remoto costaría una petición por mensaje.
    count = backend.count_tokens if local else estimate_tokens

    system, *history = request.messages
    used = count(system.text) + TURN_OVERHEAD
    kept = []
    for turn in reversed(history):
        cost = count(turn.text) + TURN_OVERHEAD
        if kept and used + cost > window - reply:
            break
        kept.append((turn, cost))
        used += cost
    if known and used > window - min(MIN_REPLY, reply):
        raise ContextOverflowError("El mensaje no cabe en la ventana de contexto del modelo. Acórtalo o elige otro modelo.")
    kept.reverse()
    if len(kept) < len(history):
        # Una conversación recortada no debe empezar por una respuesta sin su pregunta.
        while len(kept) > 1 and kept[0][0].role == "assistant":
            used -= kept.pop(0)[1]
    ready = request.model_copy(update={
        "messages": _merge([system, *(turn for turn, _ in kept)]),
        "max_tokens": max(MIN_REPLY, min(reply, window - used)) if known else reply,
    })
    return ready, used, len(history) - len(kept)


class Reply:
    """Datos de una respuesta mientras se genera."""

    def __init__(self, thread):
        self.thread = thread
        self.text = self.notice = ""
        self.route = self.usage = self.error = None
        # Vale si el stream se abandona antes de su evento final.
        self.finish_reason = "cancelled"
        self.prompt_tokens = self.omitted = 0
        self.started = self.first = self.last = None

    def prepare(self, backend, request):
        self.notice = backend.take_notice()
        request, self.prompt_tokens, self.omitted = fit_history(backend, request)
        self.started = time.monotonic()
        return request

    def add(self, delta):
        self.last = time.monotonic()
        self.first = self.first or self.last
        self.text += delta

    def message(self):
        usage, route = self.usage, self.route
        if usage:
            prompt, completion, cost = usage.prompt_tokens, usage.completion_tokens, usage.estimated_cost_usd
        else:
            # Al cancelar, casi ningún motor informa el uso: se aproxima y se marca como tal.
            prompt, completion = self.prompt_tokens, math.ceil(len(self.text) / 4)
            pricing = getattr(route.client, "pricing", None) if route else None
            cost = pricing.estimate(prompt, completion) if pricing else None
        ttft = usage.ttft_ms if usage else None
        speed = usage.tokens_per_second if usage else None
        if self.first is not None:
            elapsed = self.last - self.first
            ttft = (self.first - self.started) * 1000 if ttft is None else ttft
            speed = completion / elapsed if speed is None and elapsed > 0.05 else speed
        return ChatMessage(
            thread=self.thread, role="assistant", content=self.text, finish_reason=self.finish_reason,
            model_name=route.model_name if route else "", provider_name=route.label if route else "",
            is_local=route.is_local if route else None, prompt_tokens=prompt, completion_tokens=completion,
            tokens_estimated=usage is None, ttft_ms=ttft, tokens_per_sec=speed, estimated_cost_usd=cost,
        )


def stream_reply(thread, request_id, first_frame):
    """Generar la respuesta como diccionarios listos para SSE y guardarla, aunque quede a medias."""
    reply = Reply(thread)
    gateway = InferenceGateway(thread.user)
    with cancellations.track(cancel_key(thread.pk, request_id)) as token:
        try:
            yield {"request_id": str(request_id), **first_frame}
            request = build_request(thread)
            try:
                reply.route = gateway.route("chat")
            except InferenceError:
                pass  # `stream_events` informa el mismo error como evento.
            with closing(gateway.stream_events(request, "chat", token, prepare=reply.prepare)) as events:
                for event in events:
                    if reply.notice:
                        yield {"notice": reply.notice}
                        reply.notice = ""
                    if event.type == "text_delta":
                        reply.add(event.delta)
                        yield {"token": event.delta}
                    elif event.type == "usage":
                        reply.usage = event
                    elif event.type == "error":
                        reply.error = event
                    elif event.type == "end":
                        reply.finish_reason = event.finish_reason
        finally:
            # También se llega aquí si se cierra la página a mitad de la respuesta.
            message = reply.message()
            if reply.text and ChatThread.objects.filter(pk=thread.pk).exists():
                message.save()
    if reply.error:
        yield {"error": reply.error.message, "code": reply.error.code, "retryable": reply.error.retryable}
    if reply.started is not None:
        yield {"metrics": {**message.metrics(), "omitted_messages": reply.omitted}}
    done = {"done": True, "finish_reason": reply.finish_reason}
    if message.pk:
        done["assistant_message_id"] = message.pk
    yield done
