import json
from django.conf import settings
from apps.agents.models import AgentSession, AgentStep
from apps.tools.registry import registry as tools_registry
from apps.inference.registry import registry as inference_registry
from apps.inference.contracts import ChatRequest
from apps.projects.services import FileSystemException
from apps.audit.utils import redact_secrets, redact_tool_args

class AgentOrchestrator:
    def __init__(self, session: AgentSession):
        self.session = session
        self.backend = inference_registry.get_backend(settings.INFERENCE_BACKEND)()
        if self.backend.health().status != 'ok':
            self.backend.load(settings.LLM_MODEL_PATH)

    def run_step(self):
        """Ejecuta una iteración del agente."""
        if self.session.status != 'running':
            return
            
        if self.session.iterations >= self.session.budget:
            self.session.status = 'failed'
            self.session.save()
            AgentStep.objects.create(
                session=self.session,
                thought="He alcanzado el límite de iteraciones (budget). Me detengo por seguridad.",
                is_approved=True
            )
            return

        # Construir el prompt inyectando el esquema de herramientas
        schemas = tools_registry.get_all_schemas()
        schemas_str = json.dumps(schemas, indent=2)
        
        # Historial de pasos anteriores
        history = ""
        for step in self.session.steps.filter(is_approved=True).order_by('created_at'):
            if step.thought:
                history += f"Pensamiento previo: {redact_secrets(step.thought)}\n"
            if step.tool_name:
                args = redact_tool_args(step.tool_args)
                if isinstance(args, dict):
                    args.pop("_expected_digest", None)
                history += f"Acción previa: Llamada a {redact_secrets(step.tool_name)} con {args}\n"
                history += f"Resultado previo: {redact_secrets(step.tool_result or '')}\n"

        # El rol y las herramientas van como mensaje de sistema, y la tarea con su
        # historial como turno de usuario: es el backend quien aplica la plantilla
        # de chat del modelo. Concatenar el diálogo a mano hacía que el modelo
        # continuase el guion en lugar de decidir el siguiente paso.
        system_instruction = f"""Eres un Agente Autónomo de Código seguro.

Herramientas disponibles:
{schemas_str}

Instrucciones: Si necesitas información, devuelve un bloque JSON exacto con "tool_name" y "tool_args". Si has terminado, devuelve "TERMINADO: " seguido de tu conclusión. Si necesitas permiso para algo crítico, devuelve "ESPERANDO: " seguido de la explicación."""

        user_instruction = f"""Tarea del usuario: {self.session.task_description}

Historial:
{history if history else '(sin pasos previos)'}"""

        req = ChatRequest(
            messages=[
                {'role': 'system', 'content': system_instruction},
                {'role': 'user', 'content': user_instruction},
            ],
            max_tokens=500,
        )
        result = self.backend.chat(req)
        response_text = result.text.strip()
        
        # Parsear respuesta simulada (el MockBackend no generará JSON real, pero orquestador lo intentará)
        # En un modelo real, aquí parsearíamos el JSON del Tool Call.
        
        step = AgentStep(session=self.session, thought=response_text)
        
        if response_text.startswith("TERMINADO:"):
            self.session.status = 'completed'
        elif response_text.startswith("ESPERANDO:"):
            self.session.status = 'waiting_approval'
            step.is_approved = False
        else:
            # Simulamos intentar parsear tool
            try:
                # Si el texto es JSON, es un tool call
                data = json.loads(response_text)
                if isinstance(data, dict) and isinstance(data.get('tool_name'), str) and 'tool_args' in data:
                    step.thought = None
                    self.prepare_tool_step(step, data['tool_name'], data['tool_args'])
            except json.JSONDecodeError:
                # No es un JSON, asumimos que es un pensamiento intermedio
                pass
                
        self.session.iterations += 1
        step.save()
        self.session.save()

    def prepare_tool_step(self, step, name, args):
        workspace = self.session.workspace
        user = self.session.user
        step.tool_name = redact_secrets(name)[:100]
        try:
            tools_registry.check_workspace(workspace, user)
            step.tool_args = tools_registry.prepare_args(name, args)
            if not tools_registry.get_tool(name)["requires_approval"]:
                step.tool_result = tools_registry.execute_tool(name, step.tool_args, workspace=workspace, user=user)
                return
            if name == "replace_file_content":
                step.tool_result, digest = tools_registry.execute_tool(
                    name, step.tool_args, workspace=workspace, user=user, preview=True,
                )
                step.tool_args["_expected_digest"] = digest
            else:
                step.tool_result = "La herramienta requiere aprobación humana."
            self.session.status = "waiting_approval"
            step.is_approved = False
        except (FileSystemException, OSError, ValueError) as exc:
            step.tool_result = f"Error: {exc}"
