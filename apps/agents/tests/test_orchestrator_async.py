"""Ciclo asíncrono de 7 fases del agente (KC-07-T04).

El modelo es un `DeterministicMockAdapter` con guion, servido por el `InferenceGateway` real y el
motor local; las herramientas, permisos y checkpoints son los reales. Sólo se simula la salida de
`run_tests`, para provocar un fallo y su corrección sin ejecutar un proyecto.
"""

import asyncio
import json
import os
import threading
import time
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import Mock, patch

from django.contrib.auth import get_user_model
from django.http import Http404
from django.test import Client, TestCase, TransactionTestCase, override_settings
from django.urls import reverse

from apps.agents import views
from apps.agents.models import AgentEvent, AgentPlan, AgentSession, AgentStep
from apps.agents.orchestrator import AgentOrchestrator, validation_passed
from apps.agents.runner import AgentRunner
from apps.agents.state_machine import Phase, Signal, TransitionError, next_phase, transition
from apps.agents.testing import inline_runner
from apps.inference.backends.mock import DeterministicMockAdapter
from apps.inference.contracts import StreamEnd, TextDelta, ToolCall, ToolCallEvent, UsageMetrics
from apps.inference.gateway import engine
from apps.inference.registry import registry as backends
from apps.projects.models import Workspace
from apps.tools.registry import registry as tools

ORIGINAL = "def total(values):\n    return sum(values) + 1\n"


class ScriptedAgentModel(DeterministicMockAdapter):
    """Cada petición consume el siguiente turno del guion y guarda la petición recibida."""

    turns = []
    requests = []

    def _events(self, request, token):
        type(self).requests.append(request)
        kind, value, *rest = type(self).turns.pop(0)
        if kind == "tool":
            yield ToolCallEvent(call=ToolCall(id=f"c{len(self.requests)}", name=value, arguments=rest[0]))
        else:
            for word in value.split(" "):
                yield TextDelta(delta=word + " ")
        yield UsageMetrics(prompt_tokens=40, completion_tokens=8)
        yield StreamEnd(finish_reason="tool_calls" if kind == "tool" else "stop")


def tool(name, **args):
    return ("tool", name, args)


def say(text):
    return ("text", text)


def patch_hunk(old, new, line=2):
    return tool("apply_patch", filepath="calc.py", hunks=[{"start_line": line, "old": old, "new": new}])


@override_settings(INFERENCE_BACKEND="agent-script", LLM_MODEL_PATH="script.gguf")
class AsyncOrchestratorTests(TestCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        backends.register("agent-script", ScriptedAgentModel)

    def setUp(self):
        temp = Path(self.enterContext(TemporaryDirectory())).resolve()
        self.enterContext(patch.dict(os.environ, {"KRONCODE_DATA_DIR": str(temp / "data")}))
        self.root = temp / "project"
        self.root.mkdir()
        (self.root / "calc.py").write_text(ORIGINAL)
        self.user = get_user_model().objects.create_user(username="developer")
        self.ws = Workspace.objects.create(name="Demo", root_path=str(self.root), user=self.user)
        self.client = Client(headers={"host": "localhost", "origin": "http://localhost"})
        self.client.force_login(self.user)
        self.runner = self.enterContext(inline_runner())
        ScriptedAgentModel.turns, ScriptedAgentModel.requests = [], []
        self.addCleanup(engine.unload)

    def start(self, *turns, mode="agent", task="Corrige total() para que sume bien"):
        ScriptedAgentModel.turns = list(turns)
        response = self.client.post(reverse("session_create"), {
            "workspace_id": self.ws.pk, "task_description": task, "mode": mode,
        })
        self.assertEqual(response.status_code, 302)
        return AgentSession.objects.latest("pk")

    def pending(self, session):
        session.refresh_from_db()
        self.assertEqual(session.status, "waiting_approval")
        return session.steps.get(status=AgentStep.Status.PROPOSED)

    def approve(self, session):
        step = self.pending(session)
        self.client.post(reverse("session_approve", args=[session.pk]), {"step_id": step.pk})
        return step

    def kinds(self, session, kind):
        return [event.payload for event in session.events.filter(kind=kind)]

    def test_full_cycle_with_failed_validation_and_correction(self):
        run_tests = Mock(side_effect=["Exit code: 1\nSTDERR:\nAssertionError: 7 != 6", "Exit code: 0\nSTDOUT:\nOK"])
        self.enterContext(patch.dict(tools.get_tool("run_tests"), func=run_tests))
        session = self.start(
            tool("read_file", filepath="calc.py"),
            tool("write_plan", objective="Corregir total()", steps=["Quitar el +1", "Ejecutar pruebas"]),
            patch_hunk("    return sum(values) + 1", "    return sum(values) + 2"),
            tool("run_tests"),
            patch_hunk("    return sum(values) + 2", "    return sum(values)"),
            tool("run_tests"),
            say("TERMINADO: total() ya suma bien y las pruebas pasan."),
        )
        # El POST respondió con la sesión ya en curso: el worker sigue sin la petición HTTP.
        edit = self.approve(session)
        self.assertIn("+ 2", (self.root / "calc.py").read_text())
        self.approve(session)  # Primera ejecución de pruebas: falla.
        session.refresh_from_db()
        self.assertEqual((session.phase, session.corrections), (Phase.CORRECT, 1))
        fix = self.approve(session)
        self.approve(session)  # Segunda ejecución: pasa.

        session.refresh_from_db()
        self.assertEqual((session.status, session.phase, session.corrections), ("completed", Phase.PRESENT, 0))
        self.assertEqual((self.root / "calc.py").read_text(), "def total(values):\n    return sum(values)\n")
        phases = [(item["previous"], item["phase"]) for item in self.kinds(session, "phase_changed")]
        self.assertEqual(phases, [
            ("comprender", "explorar"), ("explorar", "planificar"), ("planificar", "ejecutar"),
            ("ejecutar", "validar"), ("validar", "corregir"), ("corregir", "validar"), ("validar", "presentar"),
        ])
        self.assertEqual([item["passed"] for item in self.kinds(session, "validation_result")], [False, True])
        self.assertEqual(self.kinds(session, "plan_updated")[0]["plan"]["objective"], "Corregir total()")
        completed = self.kinds(session, "session_completed")[0]
        self.assertEqual(completed["files"], ["calc.py"])
        self.assertIn("pruebas pasan", completed["summary"])
        self.assertEqual(list(session.checkpoints.values_list("step", flat=True)), [edit.pk, fix.pk])
        edit.refresh_from_db()
        self.assertEqual((edit.phase, edit.status, edit.tokens_used), (Phase.EXECUTE, "done", 48))
        self.assertIsNotNone(edit.duration_ms)
        self.assertEqual(run_tests.call_count, 2)
        # El modelo vio el fallo de la validación antes de corregir.
        self.assertIn("AssertionError: 7 != 6", ScriptedAgentModel.requests[4].messages[1].text)
        self.assertIn("Fase actual: Corregir", ScriptedAgentModel.requests[4].messages[0].text)
        kinds = set(session.events.values_list("kind", flat=True))
        self.assertLessEqual(
            {"phase_changed", "thought_delta", "plan_updated", "tool_proposed", "tool_executed",
             "validation_result", "session_completed"}, kinds,
        )

    def test_rejected_step_is_never_applied_and_replans_with_feedback(self):
        session = self.start(
            patch_hunk("    return sum(values) + 1", "    return 0"),
            patch_hunk("    return sum(values) + 1", "    return sum(values)"),
            say("TERMINADO: corregido sin romper la API."),
        )
        rejected = self.pending(session)
        self.client.post(reverse("session_reject", args=[session.pk]), {
            "step_id": rejected.pk, "feedback": "Eso rompe la API: conserva sum()",
        })
        rejected.refresh_from_db()
        self.assertEqual((rejected.status, rejected.rejection_feedback),
                         ("rejected", "Eso rompe la API: conserva sum()"))
        self.assertEqual((self.root / "calc.py").read_text(), ORIGINAL)
        self.assertFalse(rejected.checkpoints.exists())
        # Replanifica con el motivo y propone otro cambio.
        self.assertIn("Motivo: Eso rompe la API", ScriptedAgentModel.requests[1].messages[1].text)
        self.assertIn("Fase actual: Planificar", ScriptedAgentModel.requests[1].messages[0].text)
        self.approve(session)
        session.refresh_from_db()
        self.assertEqual(session.status, "completed")
        self.assertEqual((self.root / "calc.py").read_text(), "def total(values):\n    return sum(values)\n")
        self.assertEqual(self.kinds(session, "step_rejected")[0]["step"], rejected.pk)
        # Un segundo intento sobre el mismo paso no hace nada.
        self.assertFalse(AgentOrchestrator.reject(session, rejected.pk, "otra vez"))
        self.assertFalse(AgentOrchestrator.approve(session, rejected.pk))

    def test_restart_pauses_without_running_mutations_and_resumes(self):
        session = self.start(patch_hunk("    return sum(values) + 1", "    return sum(values)"))
        step = self.pending(session)
        # Simula un apagado súbito justo después de aprobar, antes de que el worker ejecute el paso.
        self.assertTrue(AgentOrchestrator.approve(session, step.pk))
        running = AgentStep.objects.create(
            session=session, tool_name="run_tests", tool_args={}, status=AgentStep.Status.EXECUTING,
        )
        AgentSession.objects.filter(pk=session.pk).update(status="running")

        restarted = AgentRunner(threaded=False)
        with patch("apps.agents.views.runner", restarted):
            self.client.get(reverse("session_detail", args=[session.pk]))
        session.refresh_from_db()
        step.refresh_from_db()
        running.refresh_from_db()
        self.assertEqual(session.status, "paused_recoverable")
        self.assertEqual((step.status, step.is_approved), ("proposed", False))
        self.assertEqual((running.status, running.error_code), ("failed", "interrupted"))
        self.assertEqual((self.root / "calc.py").read_text(), ORIGINAL)
        page = self.client.get(reverse("session_detail", args=[session.pk]))
        self.assertContains(page, "Reanudar la sesión")

        ScriptedAgentModel.turns = [say("TERMINADO: hecho.")]
        with patch("apps.agents.views.runner", restarted):
            self.client.post(reverse("session_resume", args=[session.pk]))
            session.refresh_from_db()
            # Pide de nuevo la aprobación en lugar de aplicar el cambio por su cuenta.
            self.assertEqual(session.status, "waiting_approval")
            self.assertEqual((self.root / "calc.py").read_text(), ORIGINAL)
            self.client.post(reverse("session_approve", args=[session.pk]), {"step_id": step.pk})
        session.refresh_from_db()
        self.assertEqual(session.status, "completed")
        self.assertEqual((self.root / "calc.py").read_text(), "def total(values):\n    return sum(values)\n")
        # La historia que ve el modelo explica la acción interrumpida.
        self.assertIn("KronCode se cerró durante la acción", ScriptedAgentModel.requests[-1].messages[1].text)

    def test_resume_without_pending_step_continues_in_worker(self):
        session = AgentSession.objects.create(
            user=self.user, workspace=self.ws, task_description="Revisa", status="paused_recoverable",
            phase=Phase.EXPLORE,
        )
        ScriptedAgentModel.turns = [say("TERMINADO: revisado.")]
        self.client.post(reverse("session_resume", args=[session.pk]))
        session.refresh_from_db()
        self.assertEqual(session.status, "completed")

    def test_plan_mode_stops_after_plan_without_touching_files(self):
        session = self.start(
            patch_hunk("    return sum(values) + 1", "    return sum(values)"),
            tool("write_plan", objective="Corregir total()", steps=["Quitar el +1"]),
            mode="plan",
        )
        session.refresh_from_db()
        self.assertEqual((session.status, session.phase), ("completed", Phase.PRESENT))
        denied = session.steps.order_by("pk").first()
        self.assertEqual((denied.status, denied.error_code), ("failed", "tool_error"))
        self.assertEqual((self.root / "calc.py").read_text(), ORIGINAL)
        self.assertEqual(AgentPlan.objects.get(session=session).steps, ["Quitar el +1"])
        self.assertEqual(self.kinds(session, "session_completed")[0]["plan"]["steps"], ["Quitar el +1"])

    def test_model_error_stops_the_session(self):
        broken = self.start(task="Sin respuesta del modelo")  # Guion vacío: el adaptador falla.
        broken.refresh_from_db()
        self.assertEqual(broken.status, "failed")
        self.assertEqual(broken.steps.get().error_code, "model_error")

    def test_iteration_budget(self):
        ScriptedAgentModel.turns = [tool("read_file", filepath="calc.py")] * 5
        session = AgentSession.objects.create(
            user=self.user, workspace=self.ws, task_description="Lee", status="queued", budget=2,
        )
        self.runner.submit(session)
        session.refresh_from_db()
        self.assertEqual((session.status, session.iterations, session.pause_reason), ("paused_budget", 2, "iterations"))
        self.assertEqual(session.steps.last().error_code, "limit_iterations")

    def test_one_mutating_session_per_workspace(self):
        runner = AgentRunner(threaded=False)
        lock = runner._workspaces[self.ws.pk]
        lock.acquire()
        self.addCleanup(lock.release)
        session = AgentSession.objects.create(
            user=self.user, workspace=self.ws, task_description="Espera", status="queued",
        )
        runner._recovered = True
        token_holder = {}
        original = runner._run

        def run(session_id, token):
            token_holder["token"] = token
            threading.Timer(0.5, token.cancel).start()
            return original(session_id, token)

        with patch.object(runner, "_run", run):
            runner.submit(session)
        session.refresh_from_db()
        self.assertEqual(session.status, "queued")
        self.assertEqual(self.kinds(session, "session_status")[-1]["reason"], "workspace_busy")
        # Una sesión de sólo lectura no espera al workspace.
        ScriptedAgentModel.turns = [say("TERMINADO: respondido.")]
        ask = AgentSession.objects.create(
            user=self.user, workspace=self.ws, task_description="Pregunta", status="queued", mode="ask",
        )
        runner.submit(ask)
        ask.refresh_from_db()
        self.assertEqual(ask.status, "completed")

    def test_thought_stream_is_redacted_and_events_replay_over_sse(self):
        secret = "hf_" + "Z" * 32
        session = self.start(say(("palabra " * 40) + f"token {secret} " + ("fin " * 40) + "TERMINADO: no"))
        deltas = "".join(item["delta"] for item in self.kinds(session, "thought_delta"))
        self.assertNotIn(secret, deltas)
        self.assertIn("[REDACTED_HF_TOKEN]", deltas)
        self.assertGreater(len(self.kinds(session, "thought_delta")), 1)

        def now(function):
            async def call(*args):
                return function(*args)
            return call

        async def collect(after):
            frames = []
            async for frame in views._events(session.pk, after):
                frames.append(frame)
            return frames

        # Dentro del bucle, Django abriría otra conexión a la base de pruebas: se leen antes.
        stored = list(session.events.order_by("pk"))
        status = AgentSession.objects.get(pk=session.pk).status

        def batch(session_id, after):
            return [event for event in stored if event.pk > after][:200], status

        with patch.object(views, "sync_to_async", now), patch.object(views, "_batch", batch):
            frames = asyncio.run(collect(0))
            replay = asyncio.run(collect(stored[2].pk))
        self.assertTrue(frames[0].startswith(f"id: {session.events.first().pk}\n"))
        self.assertIn('event: idle\ndata: {"status": "failed"}', frames[-1])
        self.assertEqual(len(replay), len(frames) - 3)
        from django.test import RequestFactory

        request = RequestFactory().get(reverse("session_events", args=[session.pk]), HTTP_LAST_EVENT_ID="7")
        request.user = self.user
        response = views.session_events(request, session.pk)
        self.assertEqual(response["Content-Type"], "text/event-stream")
        self.assertEqual(views._last_event_id(request), 7)
        request.user = get_user_model().objects.create_user(username="other")
        with self.assertRaises(Http404):
            views.session_events(request, session.pk)

    def test_view_returns_before_worker_finishes(self):
        """Con el worker en hilos, crear la sesión no espera al modelo."""
        release = threading.Event()
        submitted = []
        runner = AgentRunner()
        runner._recovered = True
        with patch.object(runner, "_thread", lambda session_id, token, close=True: submitted.append(session_id)), \
                patch("apps.agents.views.runner", runner), patch("apps.agents.runner.Thread") as thread:
            thread.return_value.start.side_effect = release.set
            response = self.client.post(reverse("session_create"), {
                "workspace_id": self.ws.pk, "task_description": "Tarea",
            })
        session = AgentSession.objects.latest("pk")
        self.assertEqual(response.status_code, 302)
        self.assertTrue(release.is_set())
        self.assertEqual(session.status, "queued")
        self.assertEqual(thread.call_args.kwargs["daemon"], True)


class StateMachineTests(TestCase):
    def test_transitions_follow_the_seven_phases(self):
        self.assertEqual(next_phase(Phase.UNDERSTAND, Signal.CONTEXT_READY), Phase.EXPLORE)
        self.assertEqual(next_phase(Phase.EXPLORE, Signal.PLAN_WRITTEN), Phase.PLAN)
        self.assertEqual(next_phase(Phase.PLAN, Signal.CHANGE_PROPOSED), Phase.EXECUTE)
        self.assertEqual(next_phase(Phase.EXECUTE, Signal.VALIDATION_STARTED), Phase.VALIDATE)
        self.assertEqual(next_phase(Phase.VALIDATE, Signal.VALIDATION_FAILED), Phase.CORRECT)
        self.assertEqual(next_phase(Phase.CORRECT, Signal.CHANGE_PROPOSED), Phase.CORRECT)
        self.assertEqual(next_phase(Phase.CORRECT, Signal.VALIDATION_STARTED), Phase.VALIDATE)
        self.assertEqual(next_phase(Phase.VALIDATE, Signal.FINISHED), Phase.PRESENT)
        self.assertEqual(next_phase(Phase.EXECUTE, Signal.REJECTED), Phase.PLAN)
        self.assertEqual(next_phase(Phase.PRESENT, Signal.CHANGE_PROPOSED), Phase.PRESENT)
        with self.assertRaises(TransitionError):
            next_phase(Phase.UNDERSTAND, Signal.VALIDATION_FAILED)
        with self.assertRaises(TransitionError):
            next_phase(Phase.EXPLORE, Signal.VALIDATION_FAILED)

    def test_transition_is_atomic(self):
        user = get_user_model().objects.create_user(username="u")
        ws = Workspace.objects.create(name="W", root_path=str(Path.cwd()), user=user)
        session = AgentSession.objects.create(user=user, workspace=ws, task_description="t", phase=Phase.EXPLORE)
        stale = AgentSession.objects.get(pk=session.pk)
        self.assertEqual(transition(session, Phase.PLAN), Phase.EXPLORE)
        with self.assertRaises(TransitionError):
            transition(stale, Phase.EXECUTE)
        with self.assertRaises(TransitionError):
            transition(session, Phase.CORRECT)
        session.refresh_from_db()
        self.assertEqual(session.phase, Phase.PLAN)

    def test_validation_result_parsing(self):
        self.assertTrue(validation_passed("run_tests", "Exit code: 0\nOK"))
        self.assertFalse(validation_passed("run_tests", "Exit code: 1"))
        self.assertFalse(validation_passed("run_tests", "Exit code: 10"))
        self.assertTrue(validation_passed("get_diagnostics", "Sin errores de sintaxis."))
        self.assertFalse(validation_passed("get_diagnostics", "calc.py:1:3 invalid syntax"))

    def test_events_never_store_digests_or_secrets(self):
        user = get_user_model().objects.create_user(username="u")
        ws = Workspace.objects.create(name="W", root_path=str(Path.cwd()), user=user)
        session = AgentSession.objects.create(user=user, workspace=ws, task_description="t")
        event = AgentEvent.objects.create(session=session, kind="tool_proposed", payload={
            "args": {"_expected_digest": "abc", "api_key": "x", "text": "sk-proj-" + "Q" * 32},
        })
        stored = json.dumps(AgentEvent.objects.get(pk=event.pk).payload)
        self.assertNotIn("_expected_digest", stored)
        self.assertNotIn("Q" * 32, stored)


@override_settings(INFERENCE_BACKEND="agent-script", LLM_MODEL_PATH="script.gguf")
class ThreadedWorkerTests(TransactionTestCase):
    """El worker real en un hilo: la vista responde y la sesión sigue hasta pedir aprobación."""

    def setUp(self):
        backends.register("agent-script", ScriptedAgentModel)
        temp = Path(self.enterContext(TemporaryDirectory())).resolve()
        self.enterContext(patch.dict(os.environ, {"KRONCODE_DATA_DIR": str(temp / "data")}))
        root = temp / "project"
        root.mkdir()
        (root / "calc.py").write_text(ORIGINAL)
        self.user = get_user_model().objects.create_user(username="developer")
        self.ws = Workspace.objects.create(name="Demo", root_path=str(root), user=self.user)
        self.client = Client(headers={"host": "localhost", "origin": "http://localhost"})
        self.client.force_login(self.user)
        self.runner = AgentRunner()
        self.enterContext(patch("apps.agents.views.runner", self.runner))
        self.addCleanup(engine.unload)

    def wait(self, session, status):
        # Sólo se mira el estado en memoria mientras el worker escribe: la base de pruebas
        # en memoria no admite lecturas y escrituras simultáneas como el archivo WAL real.
        deadline = time.monotonic() + 10
        while self.runner.is_active(session.pk) and time.monotonic() < deadline:
            time.sleep(0.05)
        session.refresh_from_db()
        self.assertEqual(session.status, status)

    def test_session_runs_in_background_thread(self):
        gate, entered = threading.Event(), threading.Event()

        class Slow(ScriptedAgentModel):
            def _events(self, request, token):
                entered.set()
                gate.wait(10)
                yield from super()._events(request, token)

        backends.register("agent-script", Slow)
        ScriptedAgentModel.turns = [
            patch_hunk("    return sum(values) + 1", "    return sum(values)"),
            say("TERMINADO: listo."),
        ]
        ScriptedAgentModel.requests = []
        response = self.client.post(reverse("session_create"), {
            "workspace_id": self.ws.pk, "task_description": "Corrige total()",
        })
        self.assertEqual(response.status_code, 302)
        self.assertTrue(entered.wait(10))
        session = AgentSession.objects.get()
        # La vista respondió mientras el modelo seguía bloqueado.
        self.assertIn(session.status, AgentSession.ACTIVE)
        self.assertTrue(self.runner.is_active(session.pk))
        gate.set()
        self.wait(session, "waiting_approval")
        step = session.steps.get(status=AgentStep.Status.PROPOSED)
        self.client.post(reverse("session_approve", args=[session.pk]), {"step_id": step.pk})
        self.wait(session, "completed")
        self.assertEqual(session.phase, Phase.PRESENT)
