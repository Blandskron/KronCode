import subprocess
from typing import Callable, Dict, Type

from pydantic import BaseModel
from apps.audit.models import AuditEvent
from apps.audit.utils import redact_secrets, redact_tool_args
from apps.projects.services import FileSystemException

class ToolRegistry:
    _tools: Dict[str, dict] = {}

    @classmethod
    def register(
        cls, name: str, func: Callable, schema: Type[BaseModel], description: str,
        *, requires_approval: bool = False, mutating: bool = False,
    ):
        cls._tools[name] = {
            'func': func,
            'schema': schema,
            'description': description,
            'requires_approval': requires_approval,
            'mutating': mutating,
        }

    @classmethod
    def get_tool(cls, name: str):
        return cls._tools.get(name)

    @classmethod
    def prepare_args(cls, name: str, args: dict) -> dict:
        tool = cls.get_tool(name)
        if not tool:
            raise ValueError("La herramienta solicitada no existe.")
        if not isinstance(args, dict):
            raise ValueError("Los argumentos deben ser un objeto JSON.")
        # Older steps include these fields. The server owns both decisions.
        args = {key: value for key, value in args.items() if key not in {"workspace_id", "dry_run"}}
        try:
            validated = tool["schema"].model_validate(args).model_dump()
        except ValueError as exc:
            raise ValueError("Argumentos inválidos para la herramienta.") from exc
        if redact_tool_args(validated) != validated:
            raise ValueError("Los argumentos contienen información sensible. Reformula la solicitud sin incluirla.")
        return validated

    @staticmethod
    def check_workspace(workspace, user):
        if workspace is None or user is None or user.pk is None or workspace.user_id != user.pk:
            raise FileSystemException("La sesión no tiene acceso al workspace.")

    @classmethod
    def execute_tool(
        cls, name, args, user=None, *, workspace=None, approved=False,
        preview=False, expected_digest=None,
    ):
        cls.check_workspace(workspace, user)
        args = cls.prepare_args(name, args)
        tool = cls.get_tool(name)
        if preview and name != "replace_file_content":
            raise ValueError("La herramienta no admite una vista previa.")
        if tool["requires_approval"] and not (approved or preview):
            raise FileSystemException("La herramienta requiere aprobación humana.")
        operation = "Vista previa" if preview else "Ejecución"
        event = AuditEvent.objects.create(
            user=user, action="agent_action", description=f"{operation} iniciada: {name}",
        )
        state = "interrumpida"
        try:
            if preview:
                from .builtins import preview_replacement

                diff, digest = preview_replacement(args, workspace)
                result = redact_secrets(diff), digest
            elif name == "replace_file_content":
                result = redact_secrets(tool["func"](args, workspace, expected_digest=expected_digest))
            else:
                result = redact_secrets(tool["func"](args, workspace))
            state = "finalizada"
            return result
        except subprocess.TimeoutExpired as exc:
            raise FileSystemException("Timeout expirado durante la ejecución.") from exc
        except (OSError, UnicodeError) as exc:
            raise FileSystemException("La operación no se pudo completar.") from exc
        finally:
            event.description = f"{operation} {state}: {name}"
            event.save(update_fields=["description"])

    @classmethod
    def get_all_schemas(cls) -> list:
        schemas = []
        for name, tool in cls._tools.items():
            schemas.append({
                "type": "function",
                "function": {
                    "name": name,
                    "description": tool['description'],
                    "parameters": tool['schema'].model_json_schema()
                }
            })
        return schemas

registry = ToolRegistry()
