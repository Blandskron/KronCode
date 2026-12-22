import subprocess
from contextlib import nullcontext
from typing import Callable, Dict, Type

from django.contrib.auth import get_user_model
from pydantic import BaseModel
from apps.audit.models import AuditEvent
from apps.audit.utils import redact_secrets, redact_tool_args
from apps.projects.services import FileSystemException
from apps.runtime.sandbox import current_report, sandbox_scope

from .permissions import (
    ApprovalRequiredError, Isolation, OperationMode, PermissionDecision, PermissionDeniedError,
    PermissionEngine, PermissionPolicy, RiskLevel,
)


class ToolRegistry:
    MAX_OUTPUT = 24000
    _tools: Dict[str, dict] = {}

    @classmethod
    def register(
        cls, name: str, func: Callable, schema: Type[BaseModel], description: str,
        *, risk_level: RiskLevel | None = None, mutating: bool = False, network: bool = False,
        file_change: bool = False,
    ):
        cls._tools[name] = {
            'func': func,
            'schema': schema,
            'description': description,
            'risk_level': risk_level,
            'network': network,
            'file_change': file_change,
            'requires_approval': risk_level in (RiskLevel.R2, RiskLevel.R3, RiskLevel.R4),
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
        if workspace is None or not isinstance(user, get_user_model()) or not user.pk or workspace.user_id != user.pk:
            raise FileSystemException("La sesión no tiene acceso al workspace.")

    @classmethod
    def execute_tool(
        cls, name, args, user=None, *, workspace=None, approved=False,
        preview=False, expected_digest=None, session=None, step=None,
    ):
        from apps.projects.models import Workspace

        tool = cls.get_tool(name) if isinstance(name, str) else None
        risk = tool.get("risk_level") if tool else None
        mode = OperationMode.AGENT
        isolation, scope = Isolation(), nullcontext()
        workspace_id = getattr(workspace, "pk", None)

        def audit(outcome):
            AuditEvent.objects.create(
                user=user if isinstance(user, get_user_model()) and user.pk else None, action="permission",
                description=(
                    f"{outcome} · {name if tool else 'unknown'} · "
                    f"{risk.value if isinstance(risk, RiskLevel) else 'unclassified'} · "
                    f"{mode if mode in OperationMode.values else 'invalid'} · workspace={workspace_id} · "
                    f"session={getattr(session, 'pk', None)}"
                ),
            )

        try:
            cls.check_workspace(workspace, user)
            if workspace_id is not None:
                workspace = Workspace.objects.filter(pk=workspace_id, user_id=user.pk).first()
                if workspace is None:
                    raise PermissionDeniedError()
            if session is not None:
                from apps.agents.models import AgentSession

                session = AgentSession.objects.filter(
                    pk=session.pk, user_id=user.pk, workspace_id=workspace_id,
                ).first()
                if session is None:
                    raise PermissionDeniedError()
                mode = session.mode
                if mode == OperationMode.AUTONOMOUS:
                    from apps.agents.checkpoints import session_worktree

                    worktree = session_worktree(session)
                    if worktree is not None:
                        # Sólo en memoria: las herramientas trabajan en la copia, no en la carpeta de la persona.
                        workspace.root_path = str(worktree)
                        report = current_report()
                        isolation = Isolation(worktree=True, level=report.level)
                        scope = sandbox_scope(worktree, report)
            if not isinstance(risk, RiskLevel) or (risk == RiskLevel.R1 and session is None):
                raise PermissionDeniedError()
            if name == "write_plan" and risk != RiskLevel.R1:
                raise PermissionDeniedError()
            if tool["mutating"] and risk in (RiskLevel.R0, RiskLevel.R1):
                raise PermissionDeniedError()
            if tool["file_change"] and isinstance(args, dict):
                if type(args.get("dry_run", False)) is not bool:
                    raise ValueError("dry_run debe ser booleano.")
                preview = preview or args.get("dry_run", False)
            args = cls.prepare_args(name, args)
            try:
                policy = PermissionPolicy.model_validate(getattr(workspace, "permission_policy", {}))
            except ValueError:
                raise PermissionDeniedError() from None
            paths, argv = PermissionEngine.inputs(name, args)
            decision = PermissionEngine.evaluate(
                mode=mode, policy=policy, name=name, risk=risk, workspace=workspace,
                paths=paths, argv=argv, network=tool["network"], isolation=isolation,
            )
            if decision == PermissionDecision.DENY or (preview and not tool["file_change"]):
                raise PermissionDeniedError()
        except (FileSystemException, ValueError):
            audit("DENIED")
            raise

        if decision == PermissionDecision.REQUIRE_APPROVAL and (approved is not True or preview):
            audit("APPROVAL_REQUESTED")
            if not preview:
                raise ApprovalRequiredError(args)
        else:
            audit("ALLOWED")
        operation = "Vista previa" if preview else "Ejecución"
        event = AuditEvent.objects.create(
            user=user, action="agent_action", description=f"{operation} iniciada: {name}",
        )
        state = "interrumpida"
        try:
            if preview:
                from .catalog.filesystem import preview_change

                diff, digest = preview_change(name, args, workspace)
                if len(diff) > cls.MAX_OUTPUT:
                    raise FileSystemException("El diff supera el límite. Divide el cambio en bloques menores.")
                result = redact_secrets(diff), digest
            elif name == "write_plan":
                result = tool["func"](args, workspace, session=session)
            elif tool["file_change"]:
                checkpoint = None
                if session is not None:
                    from apps.agents.checkpoints import CheckpointManager

                    if step is not None and step.session_id != session.pk:
                        raise PermissionDeniedError()
                    checkpoint = CheckpointManager(session).recorder(step)
                result = redact_secrets(tool["func"](
                    args, workspace, expected_digest=expected_digest, checkpoint=checkpoint,
                ))
            else:
                with scope:
                    context = {"session": session} if name.startswith("git_") else {}
                    result = redact_secrets(tool["func"](args, workspace, **context))
            if isinstance(result, str) and len(result) > cls.MAX_OUTPUT:
                result = result[:cls.MAX_OUTPUT - 20] + "\n… (truncado)"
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
