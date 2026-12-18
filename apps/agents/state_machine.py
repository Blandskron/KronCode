"""Máquina de estados de 7 fases del agente.

COMPRENDER → EXPLORAR → PLANIFICAR → EJECUTAR → VALIDAR → CORREGIR → PRESENTAR

Las fases las decide el código a partir de lo que hace el agente, no el modelo: guardar un plan
lleva a PLANIFICAR, proponer un cambio a EJECUTAR, ejecutar pruebas o diagnósticos a VALIDAR,
una validación fallida a CORREGIR y terminar a PRESENTAR. Un rechazo humano vuelve a PLANIFICAR.
Cada transición es una actualización condicional en SQLite: si otro proceso cambió la fase antes,
la transición falla en lugar de pisarla.
"""

from django.db import models


class Phase(models.TextChoices):
    UNDERSTAND = "comprender", "Comprender"
    EXPLORE = "explorar", "Explorar"
    PLAN = "planificar", "Planificar"
    EXECUTE = "ejecutar", "Ejecutar"
    VALIDATE = "validar", "Validar"
    CORRECT = "corregir", "Corregir"
    PRESENT = "presentar", "Presentar"


class Signal(models.TextChoices):
    CONTEXT_READY = "context_ready"
    PLAN_WRITTEN = "plan_written"
    CHANGE_PROPOSED = "change_proposed"
    VALIDATION_STARTED = "validation_started"
    VALIDATION_FAILED = "validation_failed"
    REJECTED = "rejected"
    FINISHED = "finished"


TRANSITIONS = {
    Phase.UNDERSTAND: {Phase.EXPLORE, Phase.PRESENT},
    Phase.EXPLORE: {Phase.PLAN, Phase.EXECUTE, Phase.VALIDATE, Phase.PRESENT},
    Phase.PLAN: {Phase.PLAN, Phase.EXECUTE, Phase.VALIDATE, Phase.PRESENT},
    Phase.EXECUTE: {Phase.PLAN, Phase.VALIDATE, Phase.PRESENT},
    Phase.VALIDATE: {Phase.PLAN, Phase.EXECUTE, Phase.CORRECT, Phase.PRESENT},
    Phase.CORRECT: {Phase.PLAN, Phase.VALIDATE, Phase.PRESENT},
    Phase.PRESENT: set(),
}


class TransitionError(Exception):
    pass


def next_phase(current, signal):
    """Fase que corresponde a una señal. Devuelve `current` si la señal no la cambia."""
    current, signal = Phase(current), Signal(signal)
    if current == Phase.PRESENT:
        return current
    target = {
        Signal.CONTEXT_READY: Phase.EXPLORE if current == Phase.UNDERSTAND else current,
        Signal.PLAN_WRITTEN: Phase.PLAN,
        # Un cambio durante la corrección sigue siendo parte de la corrección.
        Signal.CHANGE_PROPOSED: current if current == Phase.CORRECT else Phase.EXECUTE,
        Signal.VALIDATION_STARTED: Phase.VALIDATE,
        Signal.VALIDATION_FAILED: Phase.CORRECT,
        Signal.REJECTED: Phase.PLAN,
        Signal.FINISHED: Phase.PRESENT,
    }[signal]
    if target != current and target not in TRANSITIONS[current]:
        raise TransitionError(f"Transición no permitida: {current.label} → {target.label}.")
    return target


def transition(session, target):
    """Cambia la fase de forma atómica. Devuelve la fase anterior o None si no cambió."""
    from .models import AgentSession

    current, target = Phase(session.phase), Phase(target)
    if current == target:
        return None
    if target not in TRANSITIONS[current]:
        raise TransitionError(f"Transición no permitida: {current.label} → {target.label}.")
    if not AgentSession.objects.filter(pk=session.pk, phase=current).update(phase=target):
        raise TransitionError("Otra operación cambió la fase de la sesión.")
    session.phase = target
    return current
