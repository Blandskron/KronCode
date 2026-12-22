"""Authenticated Git operations for the workspace owner."""
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, RootModel, StrictBool

from .editor_api import _endpoint
from .git_manager import GitManager


class Operation(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    action: Literal["init", "status", "branches", "log"]


class FileAction(Operation):
    action: Literal["stage", "unstage"]
    path: str


class Diff(Operation):
    action: Literal["diff"]
    path: str
    staged: StrictBool = False


class Branch(Operation):
    action: Literal["switch"]
    name: str
    create: StrictBool = False


class Commit(Operation):
    action: Literal["commit"]
    message: str


class Clone(Operation):
    action: Literal["clone"]
    source: str
    destination: str


class Request(RootModel):
    root: Operation | FileAction | Diff | Branch | Commit | Clone = Field(discriminator="action")


@_endpoint(GET=None, POST=Request)
def git(request, workspace, body):
    manager = GitManager(workspace)
    if body is None:
        return manager.status()
    operation = body.root
    # Only the literal actions declared by Request can reach dispatch.
    execute = getattr(manager, operation.action)
    return {"result": execute(**operation.model_dump(exclude={"action"}))}
