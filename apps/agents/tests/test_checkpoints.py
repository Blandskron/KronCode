"""CheckpointManager: reversión no destructiva de los cambios de archivo del agente (KC-07-T03)."""

import os
import shutil
import stat
import subprocess
import zlib
from datetime import timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import skipUnless
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.test import Client, TestCase
from django.urls import reverse
from django.utils import timezone

from apps.agents.checkpoints import BlobStore, CheckpointManager, create_worktree, remove_worktree, worktree_path
from apps.agents.models import AgentSession, AgentStep, SessionCheckpoint
from apps.agents.testing import inline_runner, script
from apps.inference.contracts import GenerationResult
from apps.audit.models import AuditEvent
from apps.core.process_env import clean_subprocess_env
from apps.projects.models import Workspace
from apps.projects.services import FileSystemException
from apps.tools.registry import registry

GIT = shutil.which("git")
USER_ORIGINAL = b"def usuario():\n    return 1\n"
USER_DIRTY = b"def usuario():\n    return 2  # sin commit\n"
AGENT_ORIGINAL = b"def uno():\n    return 1\n\n\ndef dos():\n    return 2\n"


def git(root, *args):
    env = {**clean_subprocess_env(), "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@t.invalid",
           "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@t.invalid"}
    return subprocess.run(
        [GIT, "-c", "core.hooksPath=" + os.devnull, "-c", "core.autocrlf=false", *args],
        cwd=root, env=env, shell=False, capture_output=True, text=True, check=True,
    )


class CheckpointTests(TestCase):
    def setUp(self):
        temp = Path(self.enterContext(TemporaryDirectory())).resolve()
        self.enterContext(patch.dict(os.environ, {"KRONCODE_DATA_DIR": str(temp / "data")}))
        self.root = temp / "project"
        self.root.mkdir()
        (self.root / "archivo_usuario.py").write_bytes(USER_ORIGINAL)
        (self.root / "archivo_agente.py").write_bytes(AGENT_ORIGINAL)
        self.user = get_user_model().objects.create_user(username="developer")
        self.ws = Workspace.objects.create(name="Demo", root_path=str(self.root), user=self.user)
        self.session = AgentSession.objects.create(user=self.user, workspace=self.ws, task_description="Demo")
        self.manager = CheckpointManager(self.session)

    def apply(self, name, args):
        """Vista previa, paso pendiente y aprobación, como en el flujo real."""
        _, digest = registry.execute_tool(
            name, args, workspace=self.ws, user=self.user, session=self.session, preview=True,
        )
        step = AgentStep.objects.create(session=self.session, tool_name=name, tool_args=args, is_approved=True)
        registry.execute_tool(
            name, args, workspace=self.ws, user=self.user, session=self.session,
            approved=True, expected_digest=digest, step=step,
        )
        return step

    def edit_first(self):
        return self.apply("apply_patch", {"filepath": "archivo_agente.py", "hunks": [
            {"start_line": 2, "old": "    return 1", "new": "    return 10"}]})

    def create_new(self):
        return self.apply("create_file", {"filepath": "nuevo.py", "content": "print('nuevo')\n"})

    def edit_second(self):
        return self.apply("apply_patch", {"filepath": "archivo_agente.py", "hunks": [
            {"start_line": 6, "old": "    return 2", "new": "    return 20"}]})

    def run_acceptance(self):
        (self.root / "archivo_usuario.py").write_bytes(USER_DIRTY)
        self.edit_first()
        self.create_new()
        self.edit_second()
        self.assertEqual(self.session.checkpoints.count(), 3)
        result = self.manager.rollback_session()
        self.assertTrue(result.ok)
        self.assertEqual((self.root / "archivo_agente.py").read_bytes(), AGENT_ORIGINAL)
        self.assertFalse((self.root / "nuevo.py").exists())
        self.assertEqual((self.root / "archivo_usuario.py").read_bytes(), USER_DIRTY)
        self.assertFalse(self.session.checkpoints.filter(restored_at__isnull=True).exists())

    def test_session_rollback_without_git_keeps_human_changes(self):
        self.run_acceptance()
        self.assertFalse((self.root / ".git").exists())

    @skipUnless(GIT, "Git no está instalado")
    def test_session_rollback_on_dirty_git_tree(self):
        git(self.root, "init", "-q")
        git(self.root, "add", ".")
        git(self.root, "commit", "-q", "-m", "base")
        self.run_acceptance()
        status = git(self.root, "status", "--porcelain").stdout.splitlines()
        self.assertEqual(status, [" M archivo_usuario.py"])

    def test_capture_records_pre_and_post_images(self):
        step = self.edit_first()
        checkpoint = step.checkpoints.get()
        self.assertTrue(checkpoint.existed_before)
        self.assertEqual(self.manager.blobs.get(checkpoint.sha256_before), AGENT_ORIGINAL)
        self.assertEqual(self.manager.blobs.get(checkpoint.sha256_after), (self.root / "archivo_agente.py").read_bytes())
        self.assertEqual(checkpoint.mode_before, stat.S_IMODE((self.root / "archivo_agente.py").stat().st_mode))
        blob = self.manager.blobs._path(checkpoint.sha256_before)
        self.assertEqual(zlib.decompress(blob.read_bytes()), AGENT_ORIGINAL)
        self.assertNotIn(str(self.root), str(blob))
        if os.name != "nt":
            self.assertEqual(stat.S_IMODE(blob.parent.stat().st_mode), 0o700)
        created = self.create_new().checkpoints.get()
        self.assertFalse(created.existed_before)
        self.assertIsNone(created.sha256_before)

    def test_single_step_rollback(self):
        self.edit_first()
        created = self.create_new()
        self.edit_second()
        self.assertTrue(self.manager.rollback_step(created).ok)
        self.assertFalse((self.root / "nuevo.py").exists())
        self.assertIn(b"return 10", (self.root / "archivo_agente.py").read_bytes())
        self.assertIn(b"return 20", (self.root / "archivo_agente.py").read_bytes())

    def test_rollback_since_step(self):
        self.edit_first()
        created = self.create_new()
        self.edit_second()
        self.assertTrue(self.manager.rollback_session(since_step=created).ok)
        self.assertFalse((self.root / "nuevo.py").exists())
        content = (self.root / "archivo_agente.py").read_bytes()
        self.assertIn(b"return 10", content)
        self.assertNotIn(b"return 20", content)

    def test_step_superseded_by_later_step_is_a_conflict(self):
        first = self.edit_first()
        self.edit_second()
        before = (self.root / "archivo_agente.py").read_bytes()
        result = self.manager.rollback_step(first)
        self.assertFalse(result.ok)
        self.assertEqual((self.root / "archivo_agente.py").read_bytes(), before)

    def test_later_human_edit_blocks_whole_rollback_until_confirmed(self):
        self.edit_first()
        self.create_new()
        edited = (self.root / "archivo_agente.py").read_bytes().replace(b"def dos", b"def dos_humano")
        (self.root / "archivo_agente.py").write_bytes(edited)
        result = self.manager.rollback_session()
        self.assertFalse(result.ok)
        conflict = result.conflicts[0]
        self.assertEqual(conflict.relative_path, "archivo_agente.py")
        self.assertIn("+def dos_humano", conflict.diff)
        # Atómico: tampoco se tocó el archivo sin conflicto.
        self.assertTrue((self.root / "nuevo.py").exists())
        self.assertEqual((self.root / "archivo_agente.py").read_bytes(), edited)

        forced = self.manager.rollback_session(force=True)
        self.assertTrue(forced.ok)
        self.assertEqual((self.root / "archivo_agente.py").read_bytes(), AGENT_ORIGINAL)
        self.assertFalse((self.root / "nuevo.py").exists())
        preserved = forced.preserved["archivo_agente.py"]
        self.assertEqual(self.manager.blobs.get(preserved), edited)
        self.assertTrue(AuditEvent.objects.filter(description__contains="sobrescritura confirmada").exists())

    def test_created_file_edited_by_human_is_not_deleted(self):
        self.create_new()
        (self.root / "nuevo.py").write_text("trabajo humano\n")
        result = self.manager.rollback_session()
        self.assertFalse(result.ok)
        self.assertEqual((self.root / "nuevo.py").read_text(), "trabajo humano\n")

    def test_deleted_file_is_recreated(self):
        target = self.root / "archivo_agente.py"
        if os.name != "nt":
            target.chmod(0o640)
        self.apply("delete_file", {"filepath": "archivo_agente.py"})
        self.assertFalse(target.exists())
        self.assertTrue(self.manager.rollback_session().ok)
        self.assertEqual(target.read_bytes(), AGENT_ORIGINAL)
        if os.name != "nt":
            self.assertEqual(stat.S_IMODE(target.stat().st_mode), 0o640)

    def test_already_restored_rollback_is_idempotent(self):
        self.edit_first()
        self.assertTrue(self.manager.rollback_session().ok)
        again = self.manager.rollback_session()
        self.assertTrue(again.ok)
        self.assertEqual(again.restored, [])

    def test_failed_write_discards_checkpoint(self):
        args = {"filepath": "archivo_agente.py", "hunks": [{"start_line": 2, "old": "    return 1", "new": "    return 9"}]}
        _, digest = registry.execute_tool(
            "apply_patch", args, workspace=self.ws, user=self.user, session=self.session, preview=True,
        )
        with patch("apps.tools.catalog.filesystem.replace_file", return_value=False), self.assertRaises(FileSystemException):
            registry.execute_tool(
                "apply_patch", args, workspace=self.ws, user=self.user, session=self.session,
                approved=True, expected_digest=digest,
            )
        self.assertFalse(SessionCheckpoint.objects.exists())

    def test_partial_failure_restores_files_already_written(self):
        self.edit_first()
        self.create_new()
        original = CheckpointManager._put
        calls = []

        def flaky(manager, relative, current, target, mode):
            calls.append(relative)
            if len(calls) == 2:
                raise FileSystemException("fallo simulado")
            return original(manager, relative, current, target, mode)

        snapshot = (self.root / "archivo_agente.py").read_bytes()
        with patch.object(CheckpointManager, "_put", flaky), self.assertRaises(FileSystemException):
            self.manager.rollback_session()
        self.assertTrue((self.root / "nuevo.py").exists())
        self.assertEqual((self.root / "archivo_agente.py").read_bytes(), snapshot)
        self.assertFalse(self.session.checkpoints.filter(restored_at__isnull=False).exists())

    def test_step_from_other_session_is_rejected(self):
        other = AgentSession.objects.create(user=self.user, workspace=self.ws, task_description="Otra")
        foreign = AgentStep.objects.create(session=other, tool_name="create_file")
        args = {"filepath": "x.py", "content": "x\n"}
        _, digest = registry.execute_tool(
            "create_file", args, workspace=self.ws, user=self.user, session=self.session, preview=True,
        )
        with self.assertRaises(FileSystemException):
            registry.execute_tool(
                "create_file", args, workspace=self.ws, user=self.user, session=self.session,
                approved=True, expected_digest=digest, step=foreign,
            )
        self.assertFalse((self.root / "x.py").exists())

    def test_retention_purges_old_records_and_orphan_blobs(self):
        old = self.edit_first().checkpoints.get()
        self.create_new()
        SessionCheckpoint.objects.filter(pk=old.pk).update(created_at=timezone.now() - timedelta(days=40))
        self.assertEqual(CheckpointManager.purge(self.ws, days=30), 1)
        store = BlobStore(self.ws)
        with self.assertRaises(FileSystemException):
            store.get(old.sha256_before)
        remaining = self.session.checkpoints.get()
        self.assertEqual(store.get(remaining.sha256_after), b"print('nuevo')\n")

    def test_corrupt_blob_is_detected(self):
        checkpoint = self.edit_first().checkpoints.get()
        self.manager.blobs._path(checkpoint.sha256_before).write_bytes(zlib.compress(b"otro"))
        with self.assertRaises(FileSystemException):
            self.manager.rollback_session()
        with self.assertRaises(FileSystemException):
            self.manager.blobs.get("../../escape")

    def test_approval_view_links_checkpoint_to_step(self):
        client = Client(headers={"host": "localhost", "origin": "http://localhost"})
        client.force_login(self.user)
        args = {"filepath": "nuevo.py", "content": "x = 1\n"}
        _, digest = registry.execute_tool(
            "create_file", args, workspace=self.ws, user=self.user, session=self.session, preview=True,
        )
        step = AgentStep.objects.create(
            session=self.session, tool_name="create_file", tool_args={**args, "_expected_digest": digest},
            is_approved=False,
        )
        AgentSession.objects.filter(pk=self.session.pk).update(status="waiting_approval")
        step.status = AgentStep.Status.PROPOSED
        step.save()
        with inline_runner(), patch("apps.agents.orchestrator.InferenceGateway") as inference:
            script(inference, GenerationResult(text="TERMINADO: listo", finish_reason="stop"))
            client.post(reverse("session_approve", args=[self.session.pk]), {"step_id": step.pk})
        self.assertEqual(step.checkpoints.get().relative_path, "nuevo.py")


@skipUnless(GIT, "Git no está instalado")
class WorktreeTests(TestCase):
    def setUp(self):
        temp = Path(self.enterContext(TemporaryDirectory())).resolve()
        self.enterContext(patch.dict(os.environ, {"KRONCODE_DATA_DIR": str(temp / "data")}))
        self.root = temp / "repo"
        self.root.mkdir()
        (self.root / "a.py").write_text("a = 1\n")
        git(self.root, "init", "-q")
        user = get_user_model().objects.create_user(username="developer")
        ws = Workspace.objects.create(name="Repo", root_path=str(self.root), user=user)
        self.session = AgentSession.objects.create(user=user, workspace=ws, task_description="Auto")

    def test_requires_a_commit(self):
        with self.assertRaises(FileSystemException):
            create_worktree(self.session)
        self.assertFalse(worktree_path(self.session).exists())

    def test_create_and_remove_isolated_worktree(self):
        git(self.root, "add", ".")
        git(self.root, "commit", "-q", "-m", "base")
        (self.root / "a.py").write_text("a = 2  # sin commit\n")
        target = create_worktree(self.session)
        self.assertFalse(target.is_relative_to(self.root))
        self.assertEqual(git(self.root, "worktree", "list", "--porcelain").stdout.count("worktree "), 2)
        self.assertEqual((target / "a.py").read_text(), "a = 1\n")
        (target / "a.py").write_text("a = 3\n")
        self.assertEqual((self.root / "a.py").read_text(), "a = 2  # sin commit\n")
        with self.assertRaises(FileSystemException):
            create_worktree(self.session)
        self.assertTrue(remove_worktree(self.session))
        self.assertFalse(target.exists())
        listing = git(self.root, "worktree", "list", "--porcelain").stdout
        self.assertEqual(listing.count("worktree "), 1)
        self.assertEqual((self.root / "a.py").read_text(), "a = 2  # sin commit\n")
