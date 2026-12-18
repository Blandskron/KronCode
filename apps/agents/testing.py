"""Ayudas de prueba del agente: respuestas del modelo como eventos y worker sin hilos."""

from contextlib import contextmanager
from unittest.mock import patch

from apps.inference.contracts import StreamEnd, TextDelta, ToolCallEvent, UsageMetrics


def events_for(result):
    """Convierte un `GenerationResult` en los eventos que emitiría el gateway."""
    events = [TextDelta(delta=result.text)] if result.text else []
    events += [ToolCallEvent(call=call) for call in result.tool_calls]
    events.append(UsageMetrics(prompt_tokens=result.prompt_tokens, completion_tokens=result.completion_tokens))
    events.append(StreamEnd(finish_reason=result.finish_reason))
    return events


def script(gateway, *results):
    """Cada llamada al modelo devuelve el siguiente resultado; la última se repite."""
    queue = list(results)

    def stream(*args, **kwargs):
        result = queue.pop(0) if len(queue) > 1 else queue[0]
        return iter(events_for(result))

    gateway.return_value.stream_events.side_effect = stream
    return gateway


@contextmanager
def use_runner(runner):
    """Sustituye el worker de las páginas y de la API del panel."""
    with patch("apps.agents.views.runner", runner), patch("apps.agents.api.runner", runner):
        yield runner


@contextmanager
def inline_runner():
    """Ejecuta el worker en el hilo de la prueba."""
    from apps.agents.runner import AgentRunner

    with use_runner(AgentRunner(threaded=False)) as runner:
        yield runner
