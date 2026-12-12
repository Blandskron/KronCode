"""Medición breve y repetible de un modelo local: misma petición, misma semilla, 128 tokens."""

import time

from django.utils import timezone

from apps.inference.contracts import ChatRequest


SEED = 42
TOKENS = 128
_WARM_UP = "Di hola."
_PROMPT = (
    "Explica paso a paso y con detalle cómo funciona una tabla hash, qué es una colisión y qué "
    "estrategias existen para resolverla. Incluye un ejemplo en Python."
)


class BenchmarkError(Exception):
    """El mensaje se puede mostrar tal cual."""


def _ask(backend, prompt, tokens, cancellation):
    request = ChatRequest(
        messages=[{"role": "user", "content": prompt}], max_tokens=tokens, temperature=0, seed=SEED, stream=True)
    started, first, usage = time.monotonic(), None, None
    for event in backend.stream_events(request, cancellation):
        if event.type in {"text_delta", "reasoning_delta"}:
            first = first or time.monotonic()
        elif event.type == "usage":
            usage = event
        elif event.type == "error":
            raise BenchmarkError(event.message)
        elif event.type == "end" and event.finish_reason == "cancelled":
            raise BenchmarkError("La medición se canceló.")
    return started, first, time.monotonic(), usage


def run(backend, cancellation=None):
    """Medir un modelo ya cargado."""
    # La primera respuesta incluye preparativos del motor. Su texto es distinto para que la
    # caché del prompt no acorte la medición.
    _ask(backend, _WARM_UP, 1, cancellation)
    started, first, ended, usage = _ask(backend, _PROMPT, TOKENS, cancellation)
    if first is None:
        raise BenchmarkError("El modelo no generó ninguna respuesta.")
    speed = usage.tokens_per_second if usage else None
    completion = usage.completion_tokens if usage else 0
    if speed is None and completion > 1 and ended > first:
        speed = (completion - 1) / (ended - first)
    plan = getattr(backend, "plan", None)
    return {
        "ttft_ms": round((first - started) * 1000, 1), "tokens_per_second": round(speed, 2) if speed else None,
        "prompt_tokens": usage.prompt_tokens if usage else 0, "completion_tokens": completion, "seed": SEED,
        "n_ctx": plan.n_ctx if plan else None, "n_gpu_layers": plan.n_gpu_layers if plan else None,
        "measured_at": timezone.now().isoformat(timespec="seconds"),
    }
