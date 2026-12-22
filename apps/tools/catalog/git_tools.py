"""Session-scoped Git operations. Only the registry supplies the session."""
import hashlib
import json
import os
import re

from pydantic import Field

from apps.core.process_env import clean_subprocess_env
from apps.projects.git_manager import GitManager
from apps.projects.models import GitPreferences
from apps.projects.services import WRITE_LOCK, FileSystemException
from apps.runtime.sandbox import run_tool
from apps.tools.permissions import PermissionDeniedError, RiskLevel
from .common import ToolArgs
from .execution import _git_executable


class DiffArgs(ToolArgs):
    filepath: str = Field(min_length=1, max_length=512)
    staged: bool = False


class LogArgs(ToolArgs):
    limit: int = Field(default=20, ge=1, le=100)


class BranchArgs(ToolArgs):
    name: str = Field(min_length=1, max_length=200)


class StageArgs(ToolArgs):
    files: list[str] = Field(min_length=1, max_length=32)


class CommitArgs(StageArgs):
    message: str = Field(min_length=1, max_length=4096)


def supervised(argv, root, env):
    # No user filters, external helpers or optional index refresh on reads.
    env = {key: value for key, value in env.items() if key.startswith("GIT_")}
    env.update(clean_subprocess_env(), GIT_CONFIG_GLOBAL=os.devnull, GIT_OPTIONAL_LOCKS="0")
    result = run_tool(argv, cwd=root, env=env, timeout=30, shell=False)
    if result.returncode or "bytes omitidos) …" in result.stdout:
        raise FileSystemException("git_failed")
    return result.stdout


def manager(workspace):
    git = GitManager(workspace, runner=supervised)
    if git.git and git.metadata.is_dir():
        git.git = _git_executable()
        keys = git._run("config", "--local", "--no-includes", "--name-only", "--list", "-z")
        for key in keys.lower().split("\0"):
            if key.startswith(("filter.", "include.", "includeif.", "diff.", "submodule.",
                               "extensions.worktreeconfig", "core.sshcommand")):
                raise PermissionDeniedError()
    return git


def git_status(args, workspace, *, session):
    try:
        return json.dumps(manager(workspace).status(), ensure_ascii=False)
    except (KeyError, IndexError, StopIteration, ValueError):
        raise FileSystemException("git_status_failed") from None


def git_diff(args, workspace, *, session):
    return manager(workspace).diff(args["filepath"], staged=args["staged"])


def git_log(args, workspace, *, session):
    try:
        return json.dumps(manager(workspace).log(args["limit"]), ensure_ascii=False)
    except (KeyError, IndexError, StopIteration, ValueError):
        raise FileSystemException("git_log_failed") from None


def git_branches(args, workspace, *, session):
    return json.dumps(manager(workspace).branches(), ensure_ascii=False)


def preferences(workspace):
    try:
        return GitPreferences.model_validate(workspace.git_preferences)
    except ValueError:
        raise PermissionDeniedError() from None


def git_create_branch(args, workspace, *, session):
    name = args["name"]
    if preferences(workspace).gitflow and not re.fullmatch(r"(feature|hotfix)/.+|develop|main", name):
        raise PermissionDeniedError()
    with WRITE_LOCK:
        manager(workspace).switch(name, create=True)
    return name


def commit_message(message, prefs):
    message = message.strip()
    if not message or "\0" in message or re.search(r"(?im)^\s*co-authored-by\s*:", message):
        raise PermissionDeniedError()
    if prefs.conventional_commits and not re.fullmatch(
        r"(feat|fix|docs|style|refactor|perf|test|build|ci|chore|revert)(\([\w./-]+\))?!?: \S.*",
        message.splitlines()[0],
    ):
        raise PermissionDeniedError()
    if prefs.coauthors:
        message += "\n\n" + "\n".join(f"Co-authored-by: {name}" for name in prefs.coauthors)
    return message


def matches_blob(oid, data):
    if oid is None or data is None:
        return oid is None and data is None
    # Git for Windows may normalize CRLF on add.
    for raw in (data, data.replace(b"\r\n", b"\n")):
        blob = f"blob {len(raw)}\0".encode() + raw
        if hashlib.new("sha256" if len(oid) == 64 else "sha1", blob).hexdigest() == oid:
            return True
    return False


def checked_files(git, workspace, session, files):
    from apps.agents.checkpoints import BlobStore

    if session is None or len(set(files)) != len(files):
        raise PermissionDeniedError()
    blobs = BlobStore(workspace)
    unborn = git._run("rev-list", "--all", "--max-count=1").strip() == ""
    for path in files:
        if git._path(path) != path or git.root.joinpath(path).is_symlink():
            raise PermissionDeniedError()
        history = list(session.checkpoints.filter(relative_path=path, restored_at__isnull=True).order_by("pk"))
        if not history or any(a.sha256_after != b.sha256_before for a, b in zip(history, history[1:])):
            raise PermissionDeniedError()
        first, last = history[0], history[-1]
        before = blobs.get(first.sha256_before) if first.sha256_before else None
        after = blobs.get(last.sha256_after) if last.sha256_after else None
        target = git.root / path
        head, index = git.file_versions(path, unborn=unborn)
        if not matches_blob(head, before) or (index != head and not matches_blob(index, after)):
            raise PermissionDeniedError()
        if (target.read_bytes() if target.exists() else None) != after:
            raise PermissionDeniedError()
    return files


def write_files(args, workspace, session, message=None):
    with WRITE_LOCK:
        git = manager(workspace)
        paths = checked_files(git, workspace, session, args["files"])
        git.stage_files(paths)
        if message is not None:
            git.commit_files(paths, message)
    return json.dumps(paths, ensure_ascii=False)


def git_stage(args, workspace, *, session):
    return write_files(args, workspace, session)


def git_commit(args, workspace, *, session):
    return write_files(args, workspace, session, commit_message(args["message"], preferences(workspace)))


def register_git_tools(registry):
    for function, schema, description in (
        (git_status, ToolArgs, "Consulta el estado del repositorio."),
        (git_diff, DiffArgs, "Consulta las diferencias de un archivo."),
        (git_log, LogArgs, "Consulta el historial de commits."),
        (git_branches, ToolArgs, "Lista las ramas locales."),
    ):
        registry.register(function.__name__, function, schema, description, risk_level=RiskLevel.R0)
    for function, schema, description in (
        (git_create_branch, BranchArgs, "Crea una rama y cambia a ella con aprobación."),
        (git_stage, StageArgs, "Prepara archivos explícitos modificados por la sesión."),
        (git_commit, CommitArgs, "Confirma sólo archivos explícitos de la sesión."),
    ):
        registry.register(function.__name__, function, schema, description, risk_level=RiskLevel.R4, mutating=True)
