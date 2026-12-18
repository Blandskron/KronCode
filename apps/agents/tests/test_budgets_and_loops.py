"""Presupuestos duros, timeouts, cancelación cooperativa y detector de bucles (KC-07-T05)."""

import os
import subprocess
import sys
import time
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.test import Client, TestCase, TransactionTestCase, override_settings
from django.urls import reverse

from apps.agents import budgets
from apps.agents.budgets import Limit
from apps.agents.models import AgentSession, AgentStep
from apps.agents.runner import AgentRunner
from apps.agents.testing import inline_runner
from apps.agents.tests.test_orchestrator_async import ORIGINAL, ScriptedAgentModel, patch_hunk, say, tool
from apps.core.process_env import clean_subprocess_env
from apps.inference.cancellation import CancellationToken
from apps.inference.contracts import ChatRequest, ModelPricing
from apps.inference.gateway import engine
from apps.inference.registry import registry as backends
from apps.projects.models import Workspace
from apps.runtime.tool_process import ToolCancelled, cancellation_scope, run as run_supervised
from apps.tools.registry import registry as tools

# Un hijo que deja un nieto escribiendo un latido: si sólo muriese el hijo, el latido seguiría.
TREE = """
import subprocess, sys, time
beat = sys.argv[1]
code = "import sys, time\\nwhile True:\\n    open(sys.argv[1], 'a').write('.')\\n    time.sleep(0.05)"
subprocess.Popen([sys.executable, "-c", code, beat])
time.sleep(60)
"""


def beat_size(path):
    return path.stat().st_size if path.exists() else 0


def assert_tree_stopped(case, beat):
    time.sleep(0.3)
    size = beat_size(beat)
    time.sleep(0.4)
    case.assertEqual(beat_size(beat), size, "El nieto siguió vivo.")


def wait_for(path, timeout=10):
    deadline = time.monotonic() + timeout
    while beat_size(path) == 0:
        if time.monotonic() > deadline:
            raise AssertionError("El proceso no arrancó.")
        time.sleep(0.02)


class ToolProcessTests(TestCase):
    def setUp(self):
        self.dir = Path(self.enterContext(TemporaryDirectory())).resolve()
        self.env = clean_subprocess_env()

    def test_exit_code_and_combined_output(self):
        result = run_supervised([sys.executable, "-c", "import sys; print('salida'); sys.exit(3)"],
                                cwd=self.dir, env=self.env, timeout=20)
        self.assertEqual(result.returncode, 3)
        self.assertIn("salida", result.stdout)
        with self.assertRaises(ValueError):
            run_supervised(["python", "--version"], cwd=self.dir, env=self.env, timeout=5)
        with self.assertRaises(ValueError):
            run_supervised([sys.executable], cwd=self.dir, env=self.env, timeout=5, shell=True)

    def test_huge_output_keeps_head_and_tail(self):
        code = "print('inicio'); print('x' * 400000); print('final')"
        result = run_supervised([sys.executable, "-c", code], cwd=self.dir, env=self.env, timeout=20)
        self.assertTrue(result.stdout.startswith("inicio"))
        self.assertIn("final", result.stdout)
        self.assertIn("bytes omitidos", result.stdout)
        self.assertLess(len(result.stdout), 140_000)

    def test_timeout_kills_the_whole_tree(self):
        beat = self.dir / "beat"
        started = time.monotonic()
        with self.assertRaises(subprocess.TimeoutExpired):
            run_supervised([sys.executable, "-c", TREE, str(beat)], cwd=self.dir, env=self.env, timeout=1.5)
        self.assertLess(time.monotonic() - started, 4)
        self.assertGreater(beat_size(beat), 0)
        assert_tree_stopped(self, beat)

    def test_cancellation_scope_stops_the_tree_quickly(self):
        import threading

        beat = self.dir / "beat"
        token = CancellationToken()
        stopped = {}

        def cancel_when_running():
            wait_for(beat)
            stopped["at"] = time.monotonic()
            token.cancel()

        threading.Thread(target=cancel_when_running, daemon=True).start()
        with cancellation_scope(token), self.assertRaises(ToolCancelled):
            run_supervised([sys.executable, "-c", TREE, str(beat)], cwd=self.dir, env=self.env, timeout=30)
        self.assertLess(time.monotonic() - stopped["at"], 0.5)
        assert_tree_stopped(self, beat)


class BudgetUnitTests(TestCase):
    def setUp(self):
        user = get_user_model().objects.create_user(username="u")
        ws = Workspace.objects.create(name="W", root_path=str(Path.cwd()), user=user)
        self.session = AgentSession.objects.create(user=user, workspace=ws, task_description="t")

    def test_limits_before_step_and_before_call(self):
        session = self.session
        self.assertIsNone(budgets.check_before_step(session))
        session.iterations = session.budget
        self.assertEqual(budgets.check_before_step(session), Limit.ITERATIONS)
        session.iterations, session.active_ms = 0, session.session_timeout_sec * 1000
        self.assertEqual(budgets.check_before_step(session), Limit.TIMEOUT)
        session.active_ms, session.tokens_used = 0, 1000
        session.max_tokens_budget = 1500
        self.assertEqual(budgets.check_before_call(session, 400, 101, None), Limit.TOKENS)
        self.assertIsNone(budgets.check_before_call(session, 400, 100, None))
        price = ModelPricing(input_per_million=10, output_per_million=30)
        session.max_tokens_budget, session.cost_usd, session.max_cost_usd = 10**6, 0.99, 1.0
        self.assertEqual(budgets.check_before_call(session, 1000, 500, price), Limit.COST)  # 0.025 > 0.01
        self.assertIsNone(budgets.check_before_call(session, 100, 100, price))
        session.max_cost_usd = None
        self.assertIsNone(budgets.check_before_call(session, 10**5, 500, price))

    def test_estimate_counts_messages_tools_and_output(self):
        request = ChatRequest(messages=[{"role": "user", "content": "x" * 300}], max_tokens=500)
        prompt, completion = budgets.estimate_request(request, 200)
        self.assertEqual((prompt, completion), (100 + 8 + 200, 500))

    def test_extend_raises_only_the_reached_limit(self):
        session = self.session
        AgentSession.objects.filter(pk=session.pk).update(
            status="paused_budget", pause_reason="tokens", tokens_used=250_000, max_tokens_budget=200_000,
        )
        session.refresh_from_db()
        self.assertTrue(budgets.extend(session))
        self.assertEqual((session.status, session.pause_reason, session.max_tokens_budget), ("queued", "", 450_000))
        self.assertEqual(session.budget, 10)
        self.assertFalse(budgets.extend(session))


@override_settings(INFERENCE_BACKEND="agent-script", LLM_MODEL_PATH="script.gguf")
class BudgetFlowTests(TestCase):
    def setUp(self):
        backends.register("agent-script", ScriptedAgentModel)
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

    def session(self, *turns, **fields):
        ScriptedAgentModel.turns = list(turns)
        session = AgentSession.objects.create(
            user=self.user, workspace=self.ws, task_description="Corrige total()", status="queued", **fields,
        )
        self.runner.submit(session)
        session.refresh_from_db()
        return session

    def post(self, name, session, **data):
        return self.client.post(reverse(name, args=[session.pk]), data)

    def test_token_budget_pauses_before_the_call_and_extends(self):
        session = self.session(say("TERMINADO: listo."), max_tokens_budget=50)
        self.assertEqual((session.status, session.pause_reason), ("paused_budget", "tokens"))
        self.assertEqual(ScriptedAgentModel.requests, [])  # No se llegó a llamar al modelo.
        exceeded = session.events.get(kind="budget_exceeded").payload
        self.assertEqual(exceeded["limit"], "tokens")
        page = self.client.get(reverse("session_detail", args=[session.pk]))
        self.assertContains(page, "Ampliar presupuesto y reanudar")
        AgentSession.objects.filter(pk=session.pk).update(max_tokens_budget=10**6 - 200_000)
        self.post("session_extend", session)
        session.refresh_from_db()
        self.assertEqual(session.status, "completed")
        self.assertEqual(session.tokens_used, 48)  # El uso real que informó el modelo.

    def test_cost_is_accumulated_and_pauses_before_exceeding(self):
        price = ModelPricing(input_per_million=1000, output_per_million=1000)
        self.enterContext(patch("apps.agents.budgets.pricing", return_value=price))
        session = self.session(tool("read_file", filepath="calc.py"), say("TERMINADO: listo."), max_cost_usd=None)
        self.assertEqual(session.status, "completed")
        self.assertAlmostEqual(session.cost_usd, 2 * price.estimate(40, 8))
        poor = self.session(say("TERMINADO: listo."), max_cost_usd=0.0001)
        self.assertEqual((poor.status, poor.pause_reason, poor.cost_usd), ("paused_budget", "cost", 0))

    def test_repeated_identical_call_stops_on_the_third_attempt(self):
        read = tool("read_file", filepath="calc.py")
        session = self.session(read, read, read, say("TERMINADO: listo."))
        self.assertEqual((session.status, session.pause_reason), ("paused_budget", "loop"))
        steps = list(session.steps.exclude(error_code="limit_loop").order_by("pk"))
        self.assertEqual([step.error_code for step in steps], ["", "", "loop_detected"])
        self.assertEqual(session.iterations, 3)
        # La persona decide continuar: las repeticiones anteriores dejan de contar.
        self.post("session_extend", session)
        session.refresh_from_db()
        self.assertEqual(session.status, "completed")

    def test_different_results_are_not_a_loop(self):
        from unittest.mock import Mock

        reader = Mock(side_effect=["versión 1", "versión 2", "versión 3"])
        self.enterContext(patch.dict(tools.get_tool("read_file"), func=reader))
        read = tool("read_file", filepath="calc.py")
        session = self.session(read, read, read, say("TERMINADO: listo."))
        self.assertEqual(session.status, "completed")
        self.assertEqual(reader.call_count, 3)

    def test_repeated_text_without_action_is_a_loop(self):
        session = self.session(say("Voy a pensarlo."), say("Voy a pensarlo."), say("Voy a pensarlo."))
        self.assertEqual((session.status, session.pause_reason), ("paused_budget", "loop"))

    def test_session_timeout_stops_the_tool_tree(self):
        beat = self.root.parent / "beat"
        run_tests = lambda args, workspace: run_supervised(  # noqa: E731
            [sys.executable, "-c", TREE, str(beat)], cwd=self.root, env=clean_subprocess_env(), timeout=60,
        )
        self.enterContext(patch.dict(tools.get_tool("run_tests"), func=run_tests))
        session = self.session(tool("run_tests"), session_timeout_sec=2)
        step = session.steps.get(status=AgentStep.Status.PROPOSED)
        started = time.monotonic()
        self.post("session_approve", session, step_id=step.pk)
        self.assertLess(time.monotonic() - started, 4)
        session.refresh_from_db()
        step.refresh_from_db()
        self.assertEqual((session.status, session.pause_reason), ("paused_budget", "timeout"))
        self.assertEqual((step.status, step.error_code), ("failed", "timeout"))
        self.assertGreaterEqual(session.active_ms, 1000)
        assert_tree_stopped(self, beat)

    def test_cancel_while_waiting_for_approval(self):
        session = self.session(patch_hunk("    return sum(values) + 1", "    return sum(values)"))
        self.assertEqual(session.status, "waiting_approval")
        response = self.client.post(reverse("api_session_cancel", args=[session.pk]))
        self.assertEqual(response.json(), {"cancelled": True, "status": "cancelled"})
        step = session.steps.get()
        self.assertEqual((step.status, step.error_code), ("failed", "cancelled"))
        self.assertFalse(AgentStep.objects.filter(session=session, status="proposed").exists())
        self.assertEqual(self.client.post(reverse("api_session_cancel", args=[session.pk])).json()["cancelled"], False)
        other = Client(headers={"host": "localhost", "origin": "http://localhost"})
        other.force_login(get_user_model().objects.create_user(username="other"))
        self.assertEqual(other.post(reverse("api_session_cancel", args=[session.pk])).status_code, 404)
        self.assertEqual(self.client.get(reverse("api_session_cancel", args=[session.pk])).status_code, 405)

    def test_revert_and_close_after_a_limit(self):
        session = self.session(
            patch_hunk("    return sum(values) + 1", "    return sum(values)"), say("Sigo."), max_tokens_budget=10**6,
        )
        step = session.steps.get(status=AgentStep.Status.PROPOSED)
        AgentSession.objects.filter(pk=session.pk).update(budget=1)
        self.post("session_approve", session, step_id=step.pk)
        session.refresh_from_db()
        self.assertEqual((session.status, session.pause_reason), ("paused_budget", "iterations"))
        self.assertNotEqual((self.root / "calc.py").read_text(), ORIGINAL)
        page = self.client.get(reverse("session_detail", args=[session.pk]))
        self.assertContains(page, "Revertir y cerrar")
        self.post("session_rollback", session)
        session.refresh_from_db()
        self.assertEqual(session.status, "cancelled")
        self.assertEqual((self.root / "calc.py").read_text(), ORIGINAL)

    def test_revert_refuses_when_a_person_edited_later(self):
        session = self.session(patch_hunk("    return sum(values) + 1", "    return sum(values)"), say("Sigo."))
        step = session.steps.get(status=AgentStep.Status.PROPOSED)
        AgentSession.objects.filter(pk=session.pk).update(budget=1)
        self.post("session_approve", session, step_id=step.pk)
        (self.root / "calc.py").write_text("editado por la persona\n")
        response = self.client.post(reverse("session_rollback", args=[session.pk]), follow=True)
        self.assertContains(response, "No se revirtió nada")
        session.refresh_from_db()
        self.assertEqual(session.status, "paused_budget")
        self.assertEqual((self.root / "calc.py").read_text(), "editado por la persona\n")


@override_settings(INFERENCE_BACKEND="agent-script", LLM_MODEL_PATH="script.gguf")
class LiveCancellationTests(TransactionTestCase):
    """Cancelación con el worker real en otro hilo y una herramienta en curso."""

    def setUp(self):
        backends.register("agent-script", ScriptedAgentModel)
        temp = Path(self.enterContext(TemporaryDirectory())).resolve()
        self.enterContext(patch.dict(os.environ, {"KRONCODE_DATA_DIR": str(temp / "data")}))
        self.root = temp / "project"
        self.root.mkdir()
        self.beat = temp / "beat"
        self.user = get_user_model().objects.create_user(username="developer")
        self.ws = Workspace.objects.create(name="Demo", root_path=str(self.root), user=self.user)
        self.client = Client(headers={"host": "localhost", "origin": "http://localhost"})
        self.client.force_login(self.user)
        self.runner = AgentRunner()
        self.runner._recovered = True
        self.enterContext(patch("apps.agents.views.runner", self.runner))
        self.addCleanup(engine.unload)

    def test_cancel_stops_running_tool_in_under_500_ms(self):
        beat = self.beat
        run_tests = lambda args, workspace: run_supervised(  # noqa: E731
            [sys.executable, "-c", TREE, str(beat)], cwd=self.root, env=clean_subprocess_env(), timeout=60,
        )
        self.enterContext(patch.dict(tools.get_tool("run_tests"), func=run_tests))
        ScriptedAgentModel.turns, ScriptedAgentModel.requests = [tool("run_tests")], []
        session = AgentSession.objects.create(
            user=self.user, workspace=self.ws, task_description="Pruebas", status="queued",
        )
        self.runner.submit(session)
        deadline = time.monotonic() + 10
        while self.runner.is_active(session.pk) and time.monotonic() < deadline:
            time.sleep(0.05)
        step = session.steps.get(status=AgentStep.Status.PROPOSED)
        self.client.post(reverse("session_approve", args=[session.pk]), {"step_id": step.pk})
        wait_for(beat)
        started = time.monotonic()
        response = self.client.post(reverse("api_session_cancel", args=[session.pk]))
        while self.runner.is_active(session.pk) and time.monotonic() - started < 5:
            time.sleep(0.01)
        elapsed = time.monotonic() - started
        self.assertEqual(response.json()["status"], "cancelled")
        self.assertLess(elapsed, 0.5)
        assert_tree_stopped(self, beat)
        step.refresh_from_db()
        session.refresh_from_db()
        self.assertEqual((session.status, step.status, step.error_code), ("cancelled", "failed", "cancelled"))
