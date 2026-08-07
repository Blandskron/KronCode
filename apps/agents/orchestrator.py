import json
from django.conf import settings
from apps.agents.models import AgentSession, AgentStep
from apps.tools.registry import registry as tools_registry
from apps.inference.registry import registry as inference_registry
from apps.inference.contracts import ChatRequest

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
                history += f"Pensamiento previo: {step.thought}\n"
            if step.tool_name:
                history += f"Acción previa: Llamada a {step.tool_name} con {step.tool_args}\n"
                history += f"Resultado previo: {step.tool_result}\n"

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
                if 'tool_name' in data and 'tool_args' in data:
                    step.tool_name = data['tool_name']
                    step.tool_args = data['tool_args']
                    
                    tool = tools_registry.get_tool(step.tool_name)
                    if tool:
                        args = step.tool_args
                        args['workspace_id'] = self.session.workspace.id
                        
                        # Manejo especial para replace_file_content (protección)
                        if step.tool_name == 'replace_file_content':
                            args['dry_run'] = True
                            self.session.status = 'waiting_approval'
                            step.is_approved = False
                            
                        step.tool_result = tool['func'](args)
                    else:
                        step.tool_result = "Error: Herramienta no existe."
            except json.JSONDecodeError:
                # No es un JSON, asumimos que es un pensamiento intermedio
                pass
                
        self.session.iterations += 1
        step.save()
        self.session.save()
