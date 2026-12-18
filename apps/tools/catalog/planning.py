from pydantic import Field

from .common import ToolArgs


class PlanArgs(ToolArgs):
    objective: str = Field(min_length=1, max_length=4000)
    steps: list[str] = Field(min_length=1, max_length=100)


def write_plan(args, workspace, *, session):
    from apps.agents.models import AgentPlan

    AgentPlan.objects.update_or_create(session=session, defaults=args)
    return "Plan guardado en la sesión."
