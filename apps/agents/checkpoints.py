"""Checkpoints no destructivos de los cambios de archivo del agente.

Antes de crear, editar o eliminar un archivo, el agente guarda el contenido previo y el nuevo en un
almacén comprimido y direccionado por SHA-256 (`<datos>/checkpoints/<workspace>/`). Revertir sólo
toca las rutas que cambió el agente y sólo si siguen como el agente las dejó. Si una persona las
editó después, la reversión se detiene y lo indica, salvo que confirme sobrescribir. Su versión se
guarda antes en el almacén. No usa Git y funciona en carpetas sin repositorio.

También crea y elimina un `git worktree` aislado por sesión, reservado para `Autonomous`.
"""

import difflib
import hashlib
import os
import shutil
import zlib
from copy import copy
from dataclasses import dataclass, field
from datetime import timedelta
from pathlib import Path
from tempfile import NamedTemporaryFile

from django.conf import settings
from django.db import transaction
from django.utils import timezone

from apps.audit.models import AuditEvent
from apps.audit.utils import redact_secrets
from apps.core.paths import local_paths
from apps.projects import files
from apps.projects.services import WRITE_LOCK, CanonicalPathGuard, FileSystemException, replace_file
from apps.tools.permissions import OperationMode

from .models import AgentSession, SessionCheckpoint

DEFAULT_RETENTION_DAYS = 30
_MAX_CONFLICT_DIFF = 4000


def _sha(data):
    return None if data is None else hashlib.sha256(data).hexdigest()


def _private_dir(path):
    path.mkdir(mode=0o700, parents=True, exist_ok=True)
    if os.name != "nt":
        path.chmod(0o700)
    return path


class BlobStore:
    """Contenido comprimido con zlib. El nombre es el SHA-256 del contenido original."""

    def __init__(self, workspace):
        self.root = local_paths().data / "checkpoints" / str(workspace.pk)

    def _path(self, digest):
        if len(digest) != 64 or any(char not in "0123456789abcdef" for char in digest):
            raise FileSystemException("Identificador de checkpoint inválido.")
        return self.root / digest[:2] / digest

    def put(self, data):
        digest = _sha(data)
        target = self._path(digest)
        if target.is_file():
            return digest
        _private_dir(target.parent)
        temporary = None
        try:
            with NamedTemporaryFile(dir=target.parent, prefix=".tmp-", delete=False) as handle:
                temporary = Path(handle.name)
                handle.write(zlib.compress(data, 6))
                handle.flush()
                os.fsync(handle.fileno())
            os.replace(temporary, target)
            temporary = None
        finally:
            if temporary is not None:
                temporary.unlink(missing_ok=True)
        return digest

    def get(self, digest):
        try:
            data = zlib.decompress(self._path(digest).read_bytes())
        except (OSError, zlib.error) as exc:
            raise FileSystemException("El checkpoint no está disponible o está dañado.") from exc
        if _sha(data) != digest:
            raise FileSystemException("El checkpoint no está disponible o está dañado.")
        return data

    def purge(self, keep):
        if not self.root.is_dir():
            return 0
        removed = 0
        for blob in self.root.glob("??/*"):
            if blob.is_file() and blob.name not in keep:
                blob.unlink(missing_ok=True)
                removed += 1
        for folder in self.root.iterdir():
            if folder.is_dir() and not any(folder.iterdir()):
                folder.rmdir()
        return removed


@dataclass
class Conflict:
    relative_path: str
    reason: str
    diff: str = ""


@dataclass
class RollbackResult:
    restored: list = field(default_factory=list)
    conflicts: list = field(default_factory=list)
    preserved: dict = field(default_factory=dict)

    @property
    def ok(self):
        return not self.conflicts


def _read_current(workspace, relative):
    """Ruta y contenido actual de un archivo del workspace, o None si no existe."""
    path, _ = files._entry(workspace, relative, False)
    if not path.exists():
        return path, None
    return path, files._read_bytes(path)


class CheckpointManager:
    def __init__(self, session: AgentSession):
        self.session = session
        self.workspace = session.workspace
        if session.mode == OperationMode.AUTONOMOUS:
            # Sus cambios están en el worktree: revertir nunca debe tocar la carpeta de la persona.
            self.workspace = copy(session.workspace)
            self.workspace.root_path = str(worktree_path(session))
        self.blobs = BlobStore(self.workspace)

    # Captura -------------------------------------------------------------------------------

    def recorder(self, step=None):
        """Función que la herramienta llama antes de escribir. Devuelve cómo deshacer el registro."""

        def record(relative, path, original, data):
            mode = None
            if original is not None:
                mode = path.stat().st_mode & 0o7777
                self.blobs.put(original)
            if data is not None:
                self.blobs.put(data)
            checkpoint = SessionCheckpoint.objects.create(
                session=self.session, step=step, relative_path=relative,
                existed_before=original is not None, sha256_before=_sha(original),
                mode_before=mode, sha256_after=_sha(data),
            )
            return checkpoint.delete

        return record

    # Reversión -----------------------------------------------------------------------------

    def rollback_session(self, *, since_step=None, force=False):
        """Revierte toda la sesión, o desde `since_step` (incluido) hasta el final."""
        pending = self.session.checkpoints.filter(restored_at__isnull=True)
        if since_step is not None:
            pending = pending.filter(step__isnull=False, step__pk__gte=since_step.pk)
        return self._rollback(list(pending.order_by("pk")), force)

    def rollback_step(self, step, *, force=False):
        """Revierte un único paso. Si un paso posterior cambió el mismo archivo, se informa conflicto."""
        pending = self.session.checkpoints.filter(step=step, restored_at__isnull=True)
        return self._rollback(list(pending.order_by("pk")), force)

    def _rollback(self, checkpoints, force):
        result = RollbackResult()
        if not checkpoints:
            return result
        # 1. Comprobar todo antes de escribir nada, simulando la reversión en orden inverso.
        state, plan = {}, []
        for checkpoint in reversed(checkpoints):
            relative = checkpoint.relative_path
            if relative not in state:
                state[relative] = _read_current(self.workspace, relative)[1]
            current = state[relative]
            if _sha(current) == checkpoint.sha256_before:
                # Ya está como antes del cambio: nada que escribir.
                plan.append((checkpoint, None))
                continue
            if _sha(current) != checkpoint.sha256_after:
                conflict = self._conflict(checkpoint, current)
                if not force:
                    result.conflicts.append(conflict)
                    continue
                result.preserved[relative] = self.blobs.put(current) if current is not None else None
            target = self.blobs.get(checkpoint.sha256_before) if checkpoint.existed_before else None
            plan.append((checkpoint, (current, target)))
            state[relative] = target
        if result.conflicts:
            return result

        # 2. Aplicar. Si algo falla, devolver a su estado los archivos ya escritos.
        applied = []
        try:
            for checkpoint, change in plan:
                if change is not None:
                    current, target = change
                    self._put(checkpoint.relative_path, current, target, checkpoint.mode_before)
                    applied.append((checkpoint.relative_path, target, current))
        except Exception:
            for relative, written, previous in reversed(applied):
                try:
                    self._put(relative, written, previous, None)
                except (FileSystemException, OSError):
                    pass
            raise
        now = timezone.now()
        with transaction.atomic():
            SessionCheckpoint.objects.filter(pk__in=[item.pk for item, _ in plan]).update(restored_at=now)
        result.restored = [item.relative_path for item, change in plan if change is not None]
        AuditEvent.objects.create(
            user=self.session.user, action="agent_action",
            description=(
                f"Checkpoint revertido · session={self.session.pk} · archivos={len(result.restored)}"
                + (" · sobrescritura confirmada" if result.preserved else "")
            ),
        )
        return result

    def _conflict(self, checkpoint, current):
        reason = "La persona editó el archivo después del cambio del agente."
        if current is None:
            reason = "El archivo ya no existe."
        elif checkpoint.sha256_after is None:
            reason = "Se volvió a crear un archivo que el agente había eliminado."
        diff = ""
        if current is not None:
            agent = self.blobs.get(checkpoint.sha256_after) if checkpoint.sha256_after else b""
            try:
                before, after = files._decode(agent)[0], files._decode(current)[0]
            except FileSystemException:
                before = after = None
            if before is not None:
                lines = difflib.unified_diff(
                    before.splitlines(True), after.splitlines(True), "agente", "actual", n=1,
                )
                diff = redact_secrets("".join(lines))[:_MAX_CONFLICT_DIFF]
        return Conflict(checkpoint.relative_path, reason, diff)

    def _put(self, relative, current, target, mode):
        """Lleva un archivo de `current` a `target` (None significa ausente) de forma atómica."""
        if target is None:
            with WRITE_LOCK:
                path, now = _read_current(self.workspace, relative)
                if now != current:
                    raise FileSystemException("El archivo cambió durante la reversión.")
                if now is not None:
                    path.unlink()
            return
        if current is None:
            from apps.tools.catalog.filesystem import _create

            path, _ = files._new_entry(self.workspace, relative, False)
            _create(self.workspace, relative, path, target)
        else:
            path, _ = files._entry(self.workspace, relative, False)
            if not replace_file(self.workspace, relative, path, current, target):
                raise FileSystemException("El archivo cambió durante la reversión.")
        if mode is not None:
            path.chmod(mode)

    # Retención -----------------------------------------------------------------------------

    @staticmethod
    def purge(workspace, *, days=None):
        """Elimina checkpoints más antiguos que la retención y los blobs sin referencias."""
        days = getattr(settings, "KRONCODE_CHECKPOINT_RETENTION_DAYS", DEFAULT_RETENTION_DAYS) if days is None else days
        records = SessionCheckpoint.objects.filter(session__workspace=workspace)
        deleted, _ = records.filter(created_at__lt=timezone.now() - timedelta(days=days)).delete()
        keep = set()
        for before, after in records.values_list("sha256_before", "sha256_after"):
            keep.update(filter(None, (before, after)))
        BlobStore(workspace).purge(keep)
        return deleted


# Worktree aislado -----------------------------------------------------------------------------


def worktree_path(session):
    return local_paths().data / "worktrees" / str(session.workspace.pk) / str(session.pk)


def session_worktree(session):
    """Worktree vigente de la sesión, o None. No sigue enlaces: la ruta debe ser la que creó KronCode."""
    target = worktree_path(session)
    expected = local_paths().data.resolve() / "worktrees" / target.parent.name / target.name
    try:
        valid = target.resolve(strict=True) == expected and (target / ".git").is_file()
    except OSError:
        return None
    return expected if valid else None


def create_worktree(session):
    """Crea un `git worktree` desacoplado de HEAD fuera del workspace. Exige un commit previo."""
    from apps.tools.catalog.execution import _command_output, _git

    target = worktree_path(session)
    if target.exists():
        raise FileSystemException("La sesión ya tiene un worktree.")
    _private_dir(target.parent)
    result = _git(session.workspace, "worktree", "add", "--detach", str(target), "HEAD", timeout=120)
    if result.returncode:
        shutil.rmtree(target, ignore_errors=True)
        raise FileSystemException(redact_secrets(f"No se pudo crear el worktree.\n{_command_output(result)}"))
    return target


def remove_worktree(session):
    """Elimina el worktree de la sesión y su registro en el repositorio. Ignora si no existe."""
    from apps.tools.catalog.execution import _git

    target = worktree_path(session)
    if target.exists():
        _git(session.workspace, "worktree", "remove", "--force", str(target), timeout=120)
        if target.exists():
            CanonicalPathGuard.resolve_in_directory(target.parent, target.name)
            shutil.rmtree(target, ignore_errors=True)
    _git(session.workspace, "worktree", "prune", timeout=30)
    return not target.exists()
