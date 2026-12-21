"""Flujo completo del Panel Agéntico (KC-07-T07): Plan → Agent → revisión del cambio → aprobar → restaurar.

Recorre la API que usa `static/js/ide/agent-panel.js`, sin red y con el modelo de guion de
`DeterministicMockAdapter` servido por el `InferenceGateway` real.
"""

import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.test import Client, TestCase, override_settings
from django.urls import reverse

from apps.agents.models import AgentPlan, AgentSession
from apps.agents.testing import inline_runner
from apps.agents.tests.test_orchestrator_async import ORIGINAL, ScriptedAgentModel, patch_hunk, say, tool
from apps.inference.gateway import engine
from apps.inference.registry import registry as backends
from apps.projects.models import Workspace

FIXED = "def total(values):\n    return sum(values)\n"


@override_settings(INFERENCE_BACKEND="agent-script", LLM_MODEL_PATH="script.gguf")
class AgentIdeFlowTests(TestCase):
    def setUp(self):
        backends.register("agent-script", ScriptedAgentModel)
        temp = Path(self.enterContext(TemporaryDirectory())).resolve()
        self.enterContext(patch.dict(os.environ, {"KRONCODE_DATA_DIR": str(temp / "data")}))
        self.root = temp / "project"
        self.root.mkdir()
        (self.root / "calc.py").write_bytes(ORIGINAL.encode())
        self.user = get_user_model().objects.create_user(username="developer")
        self.ws = Workspace.objects.create(name="Demo", root_path=str(self.root), user=self.user)
        self.client = Client(headers={"host": "localhost", "origin": "http://localhost"})
        self.client.force_login(self.user)
        self.enterContext(inline_runner())
        ScriptedAgentModel.turns, ScriptedAgentModel.requests = [], []
        self.addCleanup(engine.unload)

    def text(self):
        return (self.root / "calc.py").read_bytes().decode()

    def api(self, name, *args, body=None, method="post", status=200):
        url = reverse(name, args=args)
        if method == "get":
            response = self.client.get(url)
        else:
            response = self.client.post(url, json.dumps(body or {}), content_type="application/json")
        self.assertEqual(response.status_code, status, response.content)
        return response.json()

    def test_plan_then_agent_review_approve_and_restore(self):
        # 1. Plan: el agente explora y guarda un plan. La sesión termina sin tocar archivos.
        ScriptedAgentModel.turns = [
            tool("read_file", filepath="calc.py"),
            tool("write_plan", objective="Corregir total()", steps=["Quitar el + 1", "Probar"]),
        ]
        plan = self.api("api_session_create", status=201, body={
            "workspace_id": self.ws.pk, "task_description": "Corrige total()", "mode": "plan",
        })["session"]
        plan = self.api("api_session_detail", plan["id"], method="get")["session"]
        self.assertEqual((plan["status"], plan["mode"]), ("completed", "plan"))
        self.assertEqual(plan["plan"], {"objective": "Corregir total()", "steps": ["Quitar el + 1", "Probar"]})
        self.assertTrue(plan["actions"]["execute_plan"])
        self.assertEqual([phase["value"] for phase in plan["phases"]][0], "comprender")
        self.assertEqual(self.text(), ORIGINAL)

        # 2. La persona edita el plan, comenta y lo ejecuta con Agent.
        ScriptedAgentModel.turns = [patch_hunk("    return sum(values) + 1", "    return sum(values)")]
        agent = self.api("api_session_execute_plan", plan["id"], status=201, body={
            "objective": "Corregir total()", "steps": ["Quitar el + 1 de total()", "Ejecutar las pruebas"],
            "comment": "No toques otros archivos.",
        })["session"]
        self.assertEqual(agent["mode"], "agent")
        self.assertEqual(agent["plan"]["steps"][0], "Quitar el + 1 de total()")
        prompt = ScriptedAgentModel.requests[-1].messages[-1].text
        self.assertIn("Plan vigente (revisado por la persona)", prompt)
        self.assertIn("1. Quitar el + 1 de total()", prompt)
        self.assertIn("No toques otros archivos.", prompt)
        self.assertEqual(AgentPlan.objects.get(session_id=plan["id"]).steps[0], "Quitar el + 1 de total()")

        # 3. Revisión del cambio propuesto en el Diff Editor: textos completos, sin escribir.
        self.assertEqual(agent["status"], "waiting_approval")
        step = agent["steps"][-1]
        self.assertTrue(step["approvable"] and step["reviewable"])
        self.assertEqual(step["path"], "calc.py")
        self.assertNotIn("_expected_digest", step["args"])
        change = self.api("api_step_change", agent["id"], step["id"], method="get")
        self.assertEqual((change["original"], change["modified"], change["applied"], change["stale"]),
                         (ORIGINAL, FIXED, False, False))
        self.assertEqual(self.text(), ORIGINAL)

        # 4. Aprobar: el cambio se aplica con checkpoint y el agente termina.
        ScriptedAgentModel.turns = [say("TERMINADO: total() ya suma bien.")]
        agent = self.api("api_session_approve", agent["id"], body={"step_id": step["id"]})["session"]
        agent = self.api("api_session_detail", agent["id"], method="get")["session"]
        self.assertEqual(agent["status"], "completed")
        self.assertEqual(self.text(), FIXED)
        applied = next(item for item in agent["steps"] if item["id"] == step["id"])
        self.assertTrue(applied["restorable"] and applied["reviewable"])
        self.assertEqual(agent["files"], ["calc.py"])
        change = self.api("api_step_change", agent["id"], step["id"], method="get")
        self.assertEqual((change["original"], change["modified"], change["applied"]), (ORIGINAL, FIXED, True))

        # 5. Restaurar hasta ese checkpoint: el archivo vuelve a su estado anterior.
        restored = self.api("api_session_rollback", agent["id"], body={"step_id": step["id"]})
        self.assertEqual(restored["restored"], ["calc.py"])
        self.assertEqual(self.text(), ORIGINAL)
        self.assertFalse(next(item for item in restored["session"]["steps"] if item["id"] == step["id"])["restorable"])
        events = AgentSession.objects.get(pk=agent["id"]).events.filter(kind="session_rolled_back")
        self.assertEqual(events.get().payload["files"], ["calc.py"])

    def test_reject_with_comment_and_stop_from_the_panel(self):
        ScriptedAgentModel.turns = [patch_hunk("    return sum(values) + 1", "    return sum(values)")]
        session = self.api("api_session_create", status=201, body={
            "workspace_id": self.ws.pk, "task_description": "Corrige total()", "mode": "agent",
        })["session"]
        session = self.api("api_session_detail", session["id"], method="get")["session"]
        step = session["steps"][-1]
        ScriptedAgentModel.turns = [tool("read_file", filepath="calc.py"), patch_hunk("    return sum(values) + 1", "    return sum(values)")]
        session = self.api("api_session_reject", session["id"], body={"step_id": step["id"], "feedback": "Primero lee el archivo."})["session"]
        session = self.api("api_session_detail", session["id"], method="get")["session"]
        rejected = next(item for item in session["steps"] if item["id"] == step["id"])
        self.assertEqual((rejected["status"], rejected["feedback"]), ("rejected", "Primero lee el archivo."))
        self.assertEqual(session["status"], "waiting_approval")
        # Un paso ya decidido no se vuelve a aprobar.
        self.assertIn("error", self.api("api_session_approve", session["id"], body={"step_id": step["id"]}, status=409))
        self.assertEqual(self.api("api_session_cancel", session["id"]), {"cancelled": True, "status": "cancelled"})
        session = self.api("api_session_detail", session["id"], method="get")["session"]
        self.assertEqual(session["status"], "cancelled")
        self.assertFalse(session["actions"]["stop"])
        self.assertEqual(self.text(), ORIGINAL)

    def test_restore_refuses_when_the_person_edited_later(self):
        ScriptedAgentModel.turns = [patch_hunk("    return sum(values) + 1", "    return sum(values)")]
        session = self.api("api_session_create", status=201, body={
            "workspace_id": self.ws.pk, "task_description": "Corrige total()",
        })["session"]
        step = self.api("api_session_detail", session["id"], method="get")["session"]["steps"][-1]
        ScriptedAgentModel.turns = [say("TERMINADO: listo.")]
        self.api("api_session_approve", session["id"], body={"step_id": step["id"]})
        (self.root / "calc.py").write_bytes(b"editado por la persona\n")
        refused = self.api("api_session_rollback", session["id"], body={"step_id": step["id"]}, status=409)
        self.assertEqual(refused["conflicts"][0]["path"], "calc.py")
        self.assertEqual(self.text(), "editado por la persona\n")

    def test_panel_rules(self):
        ScriptedAgentModel.turns = [patch_hunk("    return sum(values) + 1", "    return sum(values)")]
        session = self.api("api_session_create", status=201, body={
            "workspace_id": self.ws.pk, "task_description": "Corrige total()",
        })["session"]
        # Autonomous sigue cerrado e informa del aislamiento comprobado en el equipo.
        self.assertIn("aislamiento", self.api("api_session_create", status=400, body={
            "workspace_id": self.ws.pk, "task_description": "x", "mode": "autonomous",
        })["error"].lower())
        # No se restaura ni se edita el plan de una sesión que no se detuvo; ni se ejecuta un plan inexistente.
        step = self.api("api_session_detail", session["id"], method="get")["session"]["steps"][-1]
        self.assertEqual(self.api("api_session_plan", session["id"], status=409, body={"objective": "x", "steps": ["y"]})["error"],
                         "Esta sesión no tiene plan.")
        self.api("api_session_execute_plan", session["id"], status=409, body={"objective": "x", "steps": ["y"]})
        # Otra persona no ve ni cambia la sesión.
        other = Client(headers={"host": "localhost", "origin": "http://localhost"})
        other.force_login(get_user_model().objects.create_user(username="other"))
        self.assertEqual(other.get(reverse("api_session_detail", args=[session["id"]])).status_code, 404)
        self.assertEqual(other.get(reverse("api_step_change", args=[session["id"], step["id"]])).status_code, 404)
        self.assertEqual(other.post(reverse("api_session_approve", args=[session["id"]]), "{}",
                                    content_type="application/json").status_code, 404)
        # El IDE abre el panel con la última sesión sin terminar.
        page = self.client.get(reverse("project_detail", args=[self.ws.pk]))
        self.assertContains(page, f'data-session="{session["id"]}"')
        self.assertContains(page, "js/ide/agent-panel.js")
        self.assertContains(page, 'value="autonomous" disabled')
