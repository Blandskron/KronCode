"""Git CLI for a single registered, trusted working tree."""
import os
import re
import shutil
import subprocess
from pathlib import Path

from .files import FileOperationError
from .services import CanonicalPathGuard as Guard


def invalid():
    return FileOperationError("invalid_git_argument", "invalid_git_argument", 400)


def parse_status(raw: str) -> dict:
    records = iter(raw.split("\0"))
    result = {"branch": {}, "files": []}
    for record in records:
        if not record:
            continue
        kind = record[0]
        if kind == "#":
            key, value = record[2:].split(" ", 1)
            result["branch"][key.removeprefix("branch.")] = value
        elif kind == "?":
            result["files"].append({"xy": "??", "path": record[2:]})
        else:
            fields = record.split(" ", {"1": 8, "2": 9, "u": 10}[kind])
            item = {"xy": fields[1], "path": fields[-1]}
            if kind == "2":
                item["original"] = next(records)
            result["files"].append(item)
    return result


class GitManager:
    def __init__(self, workspace, *, runner=None):
        self.runner = runner
        self.root = Guard.workspace_root(workspace)
        self.git = shutil.which("git")
        self.metadata = self.root / ".git"

    def _run(self, *args: str, standalone=False, protocol=None) -> str:
        if not self.git:
            raise FileOperationError("git_missing", "git_missing", 503)
        if not standalone:
            if not self.metadata.is_dir() or self.metadata.resolve() != self.metadata:
                raise FileOperationError("not_repository", "not_repository", 409)
        allowed = {"PATH", "HOME", "USERPROFILE", "SYSTEMROOT", "WINDIR", "TEMP",
                   "TMP", "TMPDIR", "LOCALAPPDATA", "APPDATA", "LANG", "LC_ALL"}
        env = {k: v for k, v in os.environ.items() if k.upper() in allowed}
        env.update(GIT_TERMINAL_PROMPT="0", GIT_CONFIG_NOSYSTEM="1",
                   GIT_LITERAL_PATHSPECS="1", GIT_ALLOW_PROTOCOL=protocol or "",
                   GIT_CEILING_DIRECTORIES=str(self.root.parent))
        command = [self.git, "--no-pager", "-c", "core.hooksPath=" + os.devnull,
                   "-c", "core.fsmonitor=false", "-c", "credential.helper=",
                   "-c", "commit.gpgSign=false"]
        if not standalone:
            command.extend([f"--git-dir={self.metadata}", f"--work-tree={self.root}"])
        try:
            if self.runner:
                return self.runner([*command, *args], self.root, env)
            proc = subprocess.run(
                [*command, *args], cwd=self.root, env=env, shell=False,
                stdin=subprocess.DEVNULL, capture_output=True, check=True,
                timeout=120 if protocol else 30,
            )
        except subprocess.TimeoutExpired:
            raise FileOperationError("git_timeout", "git_timeout", 504) from None
        except (OSError, subprocess.CalledProcessError):
            raise FileOperationError("git_failed", "git_failed", 422) from None
        return proc.stdout.decode("utf-8", "replace")

    def status(self) -> dict:
        if not self.git:
            return {"state": "git_missing"}
        if not os.path.lexists(self.metadata):
            return {"state": "not_repository", "can_init": True}
        raw = self._run("status", "--porcelain=v2", "-b", "-z", "-uall")
        return {"state": "ready", **parse_status(raw)}

    def init(self) -> None:
        if os.path.lexists(self.metadata):
            raise invalid()
        self._run("init", "--", ".", standalone=True)

    def branches(self) -> list[str]:
        return self._run("branch", "--list", "--format=%(refname:short)").splitlines()

    def switch(self, name: str, *, create=False) -> None:
        if not name or name.startswith("-") or "@{" in name or "\0" in name:
            raise invalid()
        self._run("check-ref-format", "--branch", name)
        self._run("switch", "-c" if create else "--no-guess", name)

    def _path(self, path: str) -> str:
        relative = Path(path)
        if not relative.parts or "\0" in path or any(
            part.rstrip(" .").casefold() == ".git" for part in relative.parts
        ):
            raise invalid()
        target = Guard.resolve_in_directory(self.root, path)
        if target != self.root / relative or target.is_dir():
            raise invalid()
        return relative.as_posix()

    def stage(self, path: str) -> None:
        self.stage_files([path])

    def stage_files(self, paths: list[str]) -> None:
        if not paths:
            raise invalid()
        self._run("add", "--", *map(self._path, paths))

    def commit_files(self, paths: list[str], message: str) -> None:
        if not paths or not message.strip() or "\0" in message:
            raise invalid()
        self._run("commit", "--only", "-m", message, "--", *map(self._path, paths))

    def file_versions(self, path: str, *, unborn: bool):
        """Object IDs in HEAD and the index. Reject conflicts, links and submodules."""
        path = self._path(path)
        head = "" if unborn else self._run("ls-tree", "-z", "HEAD", "--", path)
        index = self._run("ls-files", "--stage", "-z", "--", path)
        if any(row and (row.count("\0") != 1 or not row.startswith("100")) for row in (head, index)):
            raise invalid()
        return (head.split(" ", 2)[2].split("\t")[0] if head else None,
                index.split(" ", 2)[1] if index else None)

    def unstage(self, path: str) -> None:
        path = self._path(path)
        if self.status()["branch"]["oid"] == "(initial)":
            self._run("rm", "--cached", "--", path)
        else:
            self._run("restore", "--staged", "--", path)

    def commit(self, message: str) -> None:
        if not message.strip() or "\0" in message:
            raise invalid()
        self._run("commit", "-m", message)

    def log(self, limit: int = 50) -> list[dict]:
        if not 1 <= limit <= 200:
            raise invalid()
        if self.status()["branch"]["oid"] == "(initial)":
            return []
        raw = self._run("log", "-z", f"-{limit}", "--format=%H%x00%an%x00%aI%x00%s", "--")
        fields = raw.removesuffix("\0").split("\0")
        return [dict(zip(("oid", "author", "date", "subject"), row))
                for row in zip(*[iter(fields)] * 4, strict=True)]

    def diff(self, path: str, *, staged=False) -> str:
        options = ["--cached"] if staged else []
        return self._run("diff", "--no-ext-diff", "--no-textconv", "--no-color",
                         *options, "--", self._path(path))

    def clone(self, source: str, destination: str) -> None:
        if not re.fullmatch(r"[\w][\w .-]*", destination) or destination.endswith((" ", ".")):
            raise invalid()
        target = Guard.resolve_in_directory(self.root, destination)
        if os.path.lexists(self.root / destination) or target.is_reserved():
            raise invalid()
        if re.fullmatch(r"https://[a-zA-Z0-9.-]+/[\w./-]+", source):
            protocol = "https"
        elif re.fullmatch(r"[\w][\w .-]*", source):
            repo = Guard.resolve_in_directory(self.root, source)
            metadata = repo / ".git"
            if repo != self.root / source or not metadata.is_dir() or metadata.resolve() != metadata:
                raise invalid()
            source = str(repo)
            protocol = "file"
        else:
            raise invalid()
        self._run("clone", "--no-local", "--", source, str(target),
                  standalone=True, protocol=protocol)
