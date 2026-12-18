"""Presupuestos duros de una sesión del agente y detector de bucles.

Antes de cada paso se comprueban iteraciones, tokens, costo y tiempo activo. Antes de cada
llamada al modelo se estiman sus tokens y su costo, y la sesión se pausa si la llamada podría
superar el límite: el presupuesto se detiene antes de gastarse, no después. El tiempo activo
cuenta el modelo y las herramientas, no la espera de una aprobación.

El costo se calcula con los precios por millón de tokens de la tarea `agent` (editables en
Modelos → Tareas) o con el que informe el proveedor. Un modelo local cuesta 0. Si un modelo
remoto no tiene precio, sólo lo frenan los tokens.
"""

import hashlib
import json

from django.db import models
from django.db.models import F

from apps.inference.backends.base import estimate_tokens
from apps.inference.contracts import ModelPricing
from apps.models_registry.models import ModelRoleAssignment

from .models import AgentSession, DEFAULT_LIMITS

LOOP_THRESHOLD = 3
_LOOP_WINDOW = 12


class Limit(models.TextChoices):
    ITERATIONS = "iterations", "Iteraciones"
    TOKENS = "tokens", "Tokens"
    COST = "cost", "Costo"
    TIMEOUT = "timeout", "Tiempo"
    LOOP = "loop", "Repetición"


def check_before_step(session):
    """Límite ya alcanzado, o None."""
    if session.iterations >= session.budget:
        return Limit.ITERATIONS
    if session.tokens_used >= session.max_tokens_budget:
        return Limit.TOKENS
    if session.max_cost_usd is not None and session.cost_usd >= session.max_cost_usd:
        return Limit.COST
    if session.active_ms >= session.session_timeout_sec * 1000:
        return Limit.TIMEOUT
    return None


def pricing(session, route):
    """Precio de la tarea `agent`, o None si es local o se desconoce."""
    if route is None or route.is_local:
        return None
    assignment = ModelRoleAssignment.objects.filter(user=session.user, role="agent").first()
    if assignment is None or None in (assignment.input_price, assignment.output_price):
        return None
    return ModelPricing(input_per_million=assignment.input_price, output_per_million=assignment.output_price)


def estimate_request(request, extra_tokens=0):
    """Tokens que podría consumir una petición: entrada estimada más el máximo de salida."""
    prompt = sum(estimate_tokens(turn.text) + 8 for turn in request.messages) + extra_tokens
    return prompt, request.max_tokens or 0


def check_before_call(session, prompt_tokens, completion_tokens, price):
    """Pausa antes de una llamada que podría superar tokens o costo."""
    if session.tokens_used + prompt_tokens + completion_tokens > session.max_tokens_budget:
        return Limit.TOKENS
    if session.max_cost_usd is not None and price is not None:
        if session.cost_usd + price.estimate(prompt_tokens, completion_tokens) > session.max_cost_usd:
            return Limit.COST
    return None


def remaining_seconds(session):
    return max(0.0, session.session_timeout_sec - session.active_ms / 1000)


def record(session, *, tokens=0, cost=0.0, elapsed_ms=0):
    AgentSession.objects.filter(pk=session.pk).update(
        tokens_used=F("tokens_used") + tokens, cost_usd=F("cost_usd") + cost, active_ms=F("active_ms") + elapsed_ms,
    )
    session.refresh_from_db(fields=["tokens_used", "cost_usd", "active_ms"])


def usage(session):
    """Consumo frente a cada límite, para mostrarlo y para los eventos."""
    return {
        "iterations": [session.iterations, session.budget],
        "tokens": [session.tokens_used, session.max_tokens_budget],
        "cost_usd": [round(session.cost_usd, 6), session.max_cost_usd],
        "seconds": [round(session.active_ms / 1000, 1), session.session_timeout_sec],
    }


def extend(session):
    """Amplía el límite que pausó la sesión en su valor por defecto y la deja en cola."""
    reason = session.pause_reason
    changes = {"status": "queued", "pause_reason": ""}
    if reason == Limit.ITERATIONS:
        changes["budget"] = max(session.budget, session.iterations) + DEFAULT_LIMITS["iterations"]
    elif reason == Limit.TOKENS:
        changes["max_tokens_budget"] = max(session.max_tokens_budget, session.tokens_used) + DEFAULT_LIMITS["tokens"]
    elif reason == Limit.COST:
        changes["max_cost_usd"] = max(session.max_cost_usd or 0, session.cost_usd) + DEFAULT_LIMITS["cost_usd"]
    elif reason == Limit.TIMEOUT:
        changes["session_timeout_sec"] = session.active_ms // 1000 + DEFAULT_LIMITS["timeout_sec"]
    elif reason == Limit.LOOP:
        # Las repeticiones anteriores ya no cuentan: la persona decidió continuar.
        changes["loop_reset_step"] = session.steps.order_by("-pk").values_list("pk", flat=True).first() or 0
    if not AgentSession.objects.filter(pk=session.pk, status="paused_budget").update(**changes):
        return False
    session.refresh_from_db()
    return True


# Detector de bucles ---------------------------------------------------------------------------


def _signature(name, args):
    if isinstance(args, dict):
        args = {key: value for key, value in args.items() if key not in {"_expected_digest", "dry_run", "workspace_id"}}
    try:
        encoded = json.dumps([name, args], sort_keys=True, ensure_ascii=False, default=str)
    except (TypeError, ValueError):
        encoded = repr((name, args))
    return hashlib.sha256(encoded.encode()).hexdigest()


def _recent(session):
    steps = session.steps.filter(pk__gt=session.loop_reset_step).exclude(
        error_code__startswith="limit_",
    ).order_by("-pk")[:_LOOP_WINDOW]
    return list(steps)


def repeats_call(session, name, args):
    """True si esta sería la 3.ª llamada idéntica con el mismo resultado: repetirla no aporta nada."""
    signature = _signature(name, args)
    same = [step for step in _recent(session) if step.tool_name and _signature(step.tool_name, step.tool_args) == signature]
    if len(same) < LOOP_THRESHOLD - 1:
        return False
    outcomes = {(step.status, step.tool_result) for step in same}
    return len(outcomes) == 1


def repeats_text(session, text):
    """True si el modelo devuelve por 3.ª vez seguida el mismo texto sin actuar."""
    if not text:
        return False
    previous = _recent(session)[:LOOP_THRESHOLD - 1]
    return len(previous) == LOOP_THRESHOLD - 1 and all(
        not step.tool_name and (step.thought or "").strip() == text for step in previous
    )


__all__ = [
    "Limit", "LOOP_THRESHOLD", "check_before_call", "check_before_step", "estimate_request",
    "extend", "pricing", "record", "remaining_seconds", "repeats_call", "repeats_text", "usage",
]
