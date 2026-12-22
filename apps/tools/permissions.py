"""Decisiones de herramientas. La sesión y el aislamiento proceden del servidor."""

from dataclasses import dataclass
from enum import Enum
from pathlib import Path
import re

from django.db import models
from pydantic import BaseModel, ConfigDict

from apps.projects.services import CanonicalPathGuard, FileSystemException
from apps.runtime.sandbox import SandboxLevel


class OperationMode(models.TextChoices):
    ASK = "ask", "Ask"
    PLAN = "plan", "Plan"
    AGENT = "agent", "Agent"
    AUTONOMOUS = "autonomous", "Autonomous"


class RiskLevel(str, Enum):
    R0 = "R0"
    R1 = "R1"
    R2 = "R2"
    R3 = "R3"
    R4 = "R4"
    R5 = "R5"


class PermissionDecision(str, Enum):
    ALLOW = "ALLOW"
    REQUIRE_APPROVAL = "REQUIRE_APPROVAL"
    DENY = "DENY"


class PermissionDeniedError(FileSystemException):
    def __init__(self):
        super().__init__("Operación bloqueada. Revisa el modo, la ruta y los permisos del proyecto.")


class ApprovalRequiredError(FileSystemException):
    def __init__(self, validated):
        super().__init__("La herramienta requiere aprobación humana.")
        self.validated = validated


class PermissionPolicy(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    denied_tools: frozenset[str] = frozenset()
    require_approval: frozenset[str] = frozenset()
    approved_test_runners: frozenset[str] = frozenset()
    autonomous_commands: tuple[tuple[str, ...], ...] = ()


@dataclass(frozen=True)
class Isolation:
    """Evidencia interna. Nunca se acepta desde el JSON del workspace o del modelo."""
    worktree: bool = False
    level: SandboxLevel = SandboxLevel.UNAVAILABLE  # Lo que observó `run_sandbox_selftest()`.


class PermissionEngine:
    @staticmethod
    def safe_paths(workspace, paths):
        from apps.projects.context_engine.scanner import PrivacyGuard

        try:
            root = CanonicalPathGuard.workspace_root(workspace)
            for raw in paths:
                if ":" in raw or ".." in raw.replace("\\", "/").split("/"):
                    return False
                target = CanonicalPathGuard.resolve_in_workspace(workspace, raw)
                for path in (Path(raw.replace("\\", "/")), target.relative_to(root)):
                    if any(part.rstrip(" .").casefold() == ".git" for part in path.parts):
                        return False
                    if path.parts and PrivacyGuard.check_path(path).blocked:
                        return False
        except (FileSystemException, OSError, ValueError):
            return False
        return True

    @classmethod
    def evaluate(cls, *, mode, policy, name, risk, workspace, paths=(), argv=(),
                 network=False, isolation=Isolation()):
        deny = PermissionDecision.DENY
        allow = PermissionDecision.ALLOW
        ask = PermissionDecision.REQUIRE_APPROVAL
        if not isinstance(risk, RiskLevel) or risk == RiskLevel.R5 or name in policy.denied_tools:
            return deny
        if mode not in OperationMode.values or network or not cls.safe_paths(workspace, paths):
            return deny
        if name.startswith("git_"):
            if name in {"git_stage", "git_commit", "git_create_branch"}:
                return ask if mode == OperationMode.AGENT and risk == RiskLevel.R4 and not argv else deny
            if name not in {"git_status", "git_diff", "git_log", "git_branches"} or risk != RiskLevel.R0:
                return deny
        # La única interfaz de comandos libres actual admite dos consultas exactas.
        if name == "run_command" or argv:
            if name != "run_command" or risk != RiskLevel.R4 or tuple(argv) not in (
                ("python", "--version"), ("git", "--version"),
            ):
                return deny
        if risk == RiskLevel.R1 and (name != "write_plan" or paths):
            return deny
        if mode == OperationMode.AUTONOMOUS:
            if not isolation.worktree or name in policy.require_approval:
                return deny
            if risk in (RiskLevel.R0, RiskLevel.R1):
                return allow
            listed = bool(argv) and tuple(argv) in policy.autonomous_commands
            if isolation.level == SandboxLevel.FULL:
                return allow if risk != RiskLevel.R4 or listed else deny
            if isolation.level == SandboxLevel.GUARD:
                # Los archivos los escribe KronCode dentro del worktree. Un comando, en cambio, conserva
                # los permisos de la persona: incluso unas pruebas preautorizadas ejecutan código recién editado.
                return allow if risk == RiskLevel.R2 or listed else ask
            return ask
        if mode in (OperationMode.ASK, OperationMode.PLAN):
            if risk != RiskLevel.R0 and not (mode == OperationMode.PLAN and risk == RiskLevel.R1):
                return deny
        if name in policy.require_approval:
            return ask
        if risk in (RiskLevel.R0, RiskLevel.R1):
            return allow
        if risk == RiskLevel.R3 and name == "run_tests" and name in policy.approved_test_runners:
            return allow
        return ask

    @staticmethod
    def inputs(name, args):
        paths = [args[key] for key in ("subpath", "filepath", "target") if key in args]
        paths.extend(args.get("files", []))
        if name == "install_dependencies":
            paths.extend(args["wheels"])
        if name == "run_tests":
            paths.append("manage.py")
            label = args["test_path"]
            if label:
                if not re.fullmatch(r"[\w][\w./\\]*", label):
                    raise PermissionDeniedError()
                paths.append(label)
                if re.fullmatch(r"\w+(?:\.\w+)*", label):
                    paths.append(label.replace(".", "/"))
        argv = (args["executable"], *args["args"]) if name == "run_command" else ()
        return paths, argv
