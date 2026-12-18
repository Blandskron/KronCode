from apps.agents.models import AgentSession, AgentStep
from apps.tools.permissions import ApprovalRequiredError
from apps.tools.registry import registry as tools_registry
from apps.inference.gateway import InferenceGateway
from apps.inference.contracts import ChatRequest
from apps.projects.services import FileSystemException
from apps.audit.utils import redact_secrets, redact_tool_args


def agent_context(task, history=""):
    from apps.projects.context_engine.repomap import count_tokens
    import json

    system_instruction = """Eres un Agente Autónomo de Código seguro.

Instrucciones: Si necesitas información o cambiar algo, usa una herramienta, una sola cada vez. Si has terminado, devuelve "TERMINADO: " seguido de tu conclusión. Si necesitas permiso para algo crítico, devuelve "ESPERANDO: " seguido de la explicación."""

    user_instruction = f"""Tarea del usuario: {task}

Historial:
{history if history else '(sin pasos previos)'}"""

    tools = [schema['function'] for schema in tools_registry.get_all_schemas()]
    options = {
        "system_prompt": system_instruction,
        "instructions_tokens": count_tokens(user_instruction.replace(task, "", 1)) if task else count_tokens(user_instruction),
        "tool_schemas_tokens": count_tokens(json.dumps(tools, ensure_ascii=False)),
        "reserved_output_tokens": 500,
    }
    return user_instruction, tools, options


class AgentOrchestrator:
    def __init__(self, session: AgentSession):
        self.session = session
        self.gateway = InferenceGateway(session.user, session.workspace)

    def run_step(self, *, context_options=None):
        """Ejecuta una iteración del agente."""
        if self.session.status != 'running':
            return
            
        if self.session.iterations >= self.session.budget:
            self.session.status = 'failed'
            self.session.save(update_fields=['status', 'updated_at'])
            AgentStep.objects.create(
                session=self.session,
                thought="He alcanzado el límite de iteraciones (budget). Me detengo por seguridad.",
                is_approved=True
            )
            return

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
        user_instruction, tools, options = agent_context(self.session.task_description, history)
        system_instruction = options["system_prompt"]
        if context_options is not None:
            from apps.projects.context_engine import assemble_context
            assembly = assemble_context(
                self.session.workspace, self.session.task_description,
                gateway=self.gateway, role="agent", **options, **context_options,
            )
            system_instruction += "\n\n" + assembly.context_text
        else:
            assembly = None

        req = ChatRequest(
            messages=[
                {'role': 'system', 'content': system_instruction},
                {'role': 'user', 'content': user_instruction},
            ],
            max_tokens=500,
            tools=tools,
        )
        def prepare(backend, request):
            from apps.inference.exceptions import ContextOverflowError, PrivacyPolicyViolationError
            from apps.inference.backends.base import estimate_tokens

            if assembly.destination_is_local and not getattr(backend, "is_local", True):
                raise PrivacyPolicyViolationError()
            window = backend.capabilities().context_window
            limit = window.effective if window else assembly.effective_n_ctx
            count = backend.count_tokens if getattr(backend, "is_local", True) else estimate_tokens
            used = sum(count(turn.text) + 8 for turn in request.messages)
            if used + options["tool_schemas_tokens"] + request.max_tokens > limit:
                raise ContextOverflowError()
            return request

        result = self.gateway.chat(req, role='agent', prepare=prepare if assembly else None)
        response_text = result.text.strip()
        
        step = AgentStep(session=self.session, thought=response_text or None)

        if result.finish_reason == 'error':
            self.session.status = 'failed'
            step.thought = f"No se pudo consultar el modelo. {result.error_message or ''}".strip()
        elif result.tool_calls:
            # Cada paso guarda y aprueba una sola acción. El modelo puede pedir las demás después.
            call = result.tool_calls[0]
            self.prepare_tool_step(step, call.name, call.arguments)
        elif response_text.startswith("TERMINADO:"):
            self.session.status = 'completed'
        elif response_text.startswith("ESPERANDO:"):
            self.session.status = 'waiting_approval'
            step.is_approved = False

        self.session.iterations += 1
        step.save()
        self.session.save(update_fields=['status', 'iterations', 'updated_at'])

    def prepare_tool_step(self, step, name, args):
        workspace = self.session.workspace
        user = self.session.user
        step.tool_name = redact_secrets(name)[:100]
        try:
            preview = (tools_registry.get_tool(name) or {}).get("file_change", False)
            result = tools_registry.execute_tool(
                name, args, workspace=workspace, user=user, session=self.session, preview=preview,
            )
            step.tool_args = tools_registry.prepare_args(name, args)
            if not preview:
                step.tool_result = result
                return
            step.tool_result, digest = result
            step.tool_args["_expected_digest"] = digest
        except ApprovalRequiredError as exc:
            step.tool_args = exc.validated
            step.tool_result = str(exc)
        except (FileSystemException, OSError, ValueError) as exc:
            step.tool_result = redact_secrets(f"Error: {exc}")
            return
        self.session.status = "waiting_approval"
        step.is_approved = False
