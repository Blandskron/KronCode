"""Aislamiento de procesos por sistema (KC-07-T06).

Las pruebas del autotest lanzan procesos reales. El bloqueo completo sólo se comprueba donde existe:
Linux con `bubblewrap` o macOS. `KRONCODE_REQUIRE_SANDBOX=1` convierte su ausencia en un fallo.
"""

import os
import subprocess
import sys
from contextlib import contextmanager
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import skipUnless
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.test import SimpleTestCase, TestCase
from django.urls import reverse

from apps.agents.checkpoints import CheckpointManager, create_worktree, session_worktree, worktree_path
from apps.agents.models import AgentSession
from apps.core.process_env import clean_subprocess_env
from apps.projects.models import Workspace
from apps.projects.services import FileSystemException
from apps.runtime import sandbox
from apps.runtime.sandbox import (
    BwrapLinuxSandbox, SandboxLevel, SandboxReport, SandboxUnavailable, SeatbeltMacOSSandbox, run_sandbox_selftest,
)
from apps.tools.catalog.execution import _git_executable
from apps.tools.permissions import (
    ApprovalRequiredError, Isolation, PermissionDecision, PermissionDeniedError, PermissionEngine, PermissionPolicy,
    RiskLevel,
)
from apps.tools.registry import registry

REAL = run_sandbox_selftest


class NoSandbox:
    """Un adaptador que promete aislar y no aísla."""
    mechanism = "falso"
    level = SandboxLevel.FULL
    failure = "No aisló."

    @contextmanager
    def prepare(self, argv, worktree, env):
        yield argv, env


class DataDirMixin:
    def setUp(self):
        super().setUp()
        self.temp = Path(self.enterContext(TemporaryDirectory(ignore_cleanup_errors=True))).resolve()
        self.enterContext(patch.dict(os.environ, {"KRONCODE_DATA_DIR": str(self.temp / "data")}))


class SelfTestTests(DataDirMixin, SimpleTestCase):
    def test_reports_the_level_observed_on_this_host(self):
        report = run_sandbox_selftest()
        if os.name == "nt":
            self.assertEqual(report.level, SandboxLevel.GUARD, report)
            # Lo que Windows no bloquea se informa como tal.
            for check in ("outside_writes_blocked", "private_reads_blocked", "network_blocked"):
                self.assertIs(report.checks[check], False, check)
            for check in ("process_tree_killed", "process_limit", "memory_limit"):
                self.assertIs(report.checks[check], True, check)
        elif report.level == SandboxLevel.FULL:
            self.assertTrue(all(report.checks.values()), report)
        else:
            self.assertEqual(report.level, SandboxLevel.UNAVAILABLE)
            self.assertTrue(report.reason)
        if os.environ.get("KRONCODE_REQUIRE_SANDBOX") == "1":
            self.assertEqual(report.level, SandboxLevel.FULL, report)
        self.assertEqual(report.sandbox_active, report.level == SandboxLevel.FULL)
        self.assertEqual(list((self.temp / "data").iterdir()), [], "El autotest dejó archivos.")

    def test_an_adapter_that_does_not_block_is_never_reported_as_active(self):
        report = run_sandbox_selftest(NoSandbox())
        self.assertEqual((report.level, report.sandbox_active), (SandboxLevel.UNAVAILABLE, False))
        self.assertTrue(report.checks["ran"])
        for check in ("outside_writes_blocked", "private_reads_blocked", "git_metadata_protected", "network_blocked"):
            self.assertIs(report.checks[check], False, check)

    def test_missing_mechanism_crash_or_timeout_degrade(self):
        with patch.object(sandbox, "_adapter", side_effect=SandboxUnavailable("Instala bubblewrap.")):
            self.assertEqual(run_sandbox_selftest(), SandboxReport(reason="Instala bubblewrap."))
        failed = subprocess.CompletedProcess([], 1, "bwrap: setting up uid map: Permission denied", "")
        for effect in ({"return_value": failed}, {"side_effect": subprocess.TimeoutExpired("x", 1)},
                       {"side_effect": OSError("x")}):
            with patch.object(sandbox, "_run_with", **effect), self.assertLogs("apps.runtime.sandbox", "WARNING"):
                report = run_sandbox_selftest(NoSandbox())
            self.assertEqual((report.level, report.reason), (SandboxLevel.UNAVAILABLE, "No aisló."))

    def test_each_required_check_is_necessary(self):
        for level, names in sandbox._REQUIRED.items():
            adapter = NoSandbox()
            adapter.level = level
            for missing in names:
                checks = {name: name != missing for name in names}
                with patch.object(sandbox, "_observe", return_value=checks):
                    self.assertEqual(run_sandbox_selftest(adapter).level, SandboxLevel.UNAVAILABLE, missing)

    def test_report_runs_once_per_start(self):
        report = SandboxReport(SandboxLevel.GUARD, "x")
        with patch.object(sandbox, "_report", None), patch.object(
            sandbox, "run_sandbox_selftest", return_value=report,
        ) as selftest:
            self.assertIs(sandbox.current_report(), report)
            self.assertIs(sandbox.current_report(), report)
        selftest.assert_called_once_with()


class ProfileTests(DataDirMixin, SimpleTestCase):
    def setUp(self):
        super().setUp()
        self.worktree = self.temp / "data" / "worktrees" / "1" / "2"
        self.worktree.mkdir(parents=True)
        (self.worktree / ".git").write_text("gitdir: x")

    def test_bwrap_command(self):
        with patch.object(sandbox.os, "access", return_value=True):
            adapter = BwrapLinuxSandbox()
        command = adapter.command(["/usr/bin/python3", "-V"], self.worktree)
        self.assertEqual(command[0], "/usr/bin/bwrap")
        self.assertEqual(command[-3:], ["--", "/usr/bin/python3", "-V"])
        self.assertIn("--unshare-net", command)
        joined = "\0".join(command)
        root, data, tree = "/", str(self.temp / "data"), str(self.worktree)
        order = [joined.index("\0".join(part)) for part in (
            ("--ro-bind", root, root), ("--tmpfs", data), ("--bind", tree, tree),
            ("--ro-bind", str(self.worktree / ".git")),
        )]
        self.assertEqual(order, sorted(order))
        self.assertEqual(command.count("--bind"), 1)

    def test_seatbelt_profile_never_interpolates_paths(self):
        with patch.object(sandbox.os, "access", return_value=True):
            adapter = SeatbeltMacOSSandbox()
        command = adapter.command(["/usr/bin/python3"], self.worktree, self.temp)
        profile = command[command.index("-p") + 1]
        self.assertTrue(profile.startswith("(version 1)\n(deny default)"))
        self.assertNotIn("network", profile)
        self.assertNotIn(str(self.temp), profile)
        self.assertIn(f"WORKTREE={self.worktree}", command)
        self.assertLess(profile.index("(deny file-read*"), profile.index('(param "WORKTREE")'))
        self.assertEqual(profile.splitlines()[-1], '(deny file-write* (subpath (param "GIT")))')

    def test_worktree_cannot_contain_private_folders(self):
        with patch.object(sandbox.os, "access", return_value=True):
            adapter = BwrapLinuxSandbox()
        for path in (self.temp, self.temp / "data"):
            with self.assertRaises(ValueError):
                adapter.command(["/bin/true"], path)


class PolicyTests(DataDirMixin, TestCase):
    def setUp(self):
        super().setUp()
        self.root = self.temp / "project"
        self.root.mkdir()
        (self.root / "demo.py").write_bytes(b"x = 1\n")
        for args in (("init", "-q"), ("add", "."), ("-c", "user.name=t", "-c", "user.email=t@t.invalid",
                                                  "-c", "commit.gpgsign=false", "commit", "-q", "-m", "base")):
            subprocess.run([_git_executable(), "-c", f"core.hooksPath={os.devnull}", *args], cwd=self.root,
                           env=clean_subprocess_env(), shell=False, check=True, capture_output=True)
        self.user = get_user_model().objects.create_user(username="owner")
        self.ws = Workspace.objects.create(
            user=self.user, root_path=str(self.root), name="demo",
            permission_policy={"autonomous_commands": [["python", "--version"]], "approved_test_runners": ["run_tests"]},
        )
        self.session = AgentSession.objects.create(
            user=self.user, workspace=self.ws, task_description="demo", mode="autonomous",
        )

    def invoke(self, name, args, *, level, **options):
        with patch("apps.tools.registry.current_report", return_value=SandboxReport(level)):
            return registry.execute_tool(name, args, user=self.user, workspace=self.ws, session=self.session, **options)

    def test_policy_follows_the_verified_level(self):
        allow, ask, deny = PermissionDecision
        listed, other = ("python", "--version"), ("git", "--version")
        cases = (
            ("read_file", RiskLevel.R0, (), (allow, allow, allow)),
            ("write_plan", RiskLevel.R1, (), (allow, allow, allow)),
            ("apply_patch", RiskLevel.R2, (), (allow, allow, ask)),
            ("run_tests", RiskLevel.R3, (), (allow, ask, ask)),
            ("run_command", RiskLevel.R4, listed, (allow, allow, ask)),
            ("run_command", RiskLevel.R4, other, (deny, ask, ask)),
            ("delete_file", RiskLevel.R4, (), (deny, ask, ask)),
            ("unknown", RiskLevel.R5, (), (deny, deny, deny)),
        )
        policy = PermissionPolicy.model_validate(self.ws.permission_policy)
        for name, risk, argv, expected in cases:
            for level, decision in zip(SandboxLevel, expected, strict=True):
                with self.subTest(name=name, argv=argv, level=level):
                    options = dict(mode="autonomous", policy=policy, name=name, risk=risk, workspace=self.ws, argv=argv)
                    self.assertEqual(PermissionEngine.evaluate(**options, isolation=Isolation(True, level)), decision)
                    self.assertEqual(PermissionEngine.evaluate(**options, isolation=Isolation(False, level)), deny)

    def test_without_worktree_nothing_runs(self):
        self.assertIsNone(session_worktree(self.session))
        with self.assertRaises(PermissionDeniedError):
            self.invoke("read_file", {"filepath": "demo.py"}, level=SandboxLevel.FULL, approved=True)

    def test_tools_work_on_the_worktree_and_never_on_the_project(self):
        target = create_worktree(self.session)
        self.assertEqual(session_worktree(self.session), target.resolve())
        args = {"filepath": "demo.py", "target_content": "x = 1", "replacement_content": "x = 2"}
        _, digest = self.invoke("replace_file_content", args, level=SandboxLevel.GUARD, preview=True)
        self.invoke("replace_file_content", args, level=SandboxLevel.GUARD, expected_digest=digest)
        self.assertIn("x = 2", (target / "demo.py").read_text())
        self.assertEqual((self.root / "demo.py").read_bytes(), b"x = 1\n")
        self.ws.refresh_from_db()
        self.assertEqual(self.ws.root_path, str(self.root))
        self.assertTrue(CheckpointManager(self.session).rollback_session().ok)
        self.assertIn("x = 1", (target / "demo.py").read_text())

    def test_commands_ask_without_isolation(self):
        create_worktree(self.session)
        args = {"executable": "python", "args": ["--version"]}
        with patch("apps.runtime.sandbox.tool_process.run") as run:
            with self.assertRaises(ApprovalRequiredError):
                self.invoke("run_command", args, level=SandboxLevel.UNAVAILABLE)
            for level in (SandboxLevel.UNAVAILABLE, SandboxLevel.GUARD):
                with self.assertRaises(ApprovalRequiredError):
                    self.invoke("run_tests", {}, level=level)
            run.assert_not_called()

    def test_a_linked_worktree_is_rejected(self):
        outside = self.temp / "outside"
        outside.mkdir()
        (outside / ".git").write_text("gitdir: x")
        link = worktree_path(self.session)
        link.parent.mkdir(parents=True)
        if os.name == "nt":
            from _winapi import CreateJunction

            CreateJunction(str(outside), str(link))
        else:
            link.symlink_to(outside, target_is_directory=True)
        self.assertIsNone(session_worktree(self.session))

    @skipUnless(os.name == "nt", "Los límites del Job Object sólo existen en Windows.")
    def test_windows_commands_run_with_limits_in_the_worktree(self):
        create_worktree(self.session)
        real = sandbox.tool_process.run
        with patch("apps.runtime.sandbox.tool_process.run", side_effect=real) as run:
            result = self.invoke("run_command", {"executable": "python", "args": ["--version"]}, level=SandboxLevel.GUARD)
        self.assertIn("Python 3", result)
        self.assertEqual(run.call_args.kwargs["limits"],
                         {"memory": sandbox.MAX_MEMORY, "processes": sandbox.MAX_PROCESSES})

    def test_full_sandbox_contains_a_real_tool_command(self):
        report = REAL()
        if report.level != SandboxLevel.FULL:
            if os.environ.get("KRONCODE_REQUIRE_SANDBOX") == "1":
                self.fail(report)
            self.skipTest("Este equipo no ofrece aislamiento completo.")
        target = create_worktree(self.session).resolve()
        code = ("import pathlib,sys\npathlib.Path('dentro').write_text('1')\n"
                "try: pathlib.Path(sys.argv[1]).write_text('mal')\nexcept OSError as e: print('bloqueado')")
        with sandbox.sandbox_scope(target, report):
            result = sandbox.run_tool([sys.executable, "-c", code, str(self.root / "demo.py")],
                                      cwd=target, env=clean_subprocess_env(), timeout=20)
            self.assertEqual(result.returncode, 0, result.stdout)
            with self.assertRaises(FileSystemException):
                sandbox.run_tool([sys.executable, "-V"], cwd=self.root, env=clean_subprocess_env(), timeout=5)
        self.assertEqual((target / "dentro").read_text(), "1")
        self.assertEqual((self.root / "demo.py").read_bytes(), b"x = 1\n")


class InterfaceTests(DataDirMixin, TestCase):
    def test_interface_states_the_real_level_and_keeps_autonomous_closed(self):
        root = self.temp / "project"
        root.mkdir()
        user = get_user_model().objects.create_user(username="owner")
        ws = Workspace.objects.create(user=user, root_path=str(root), name="demo")
        self.client.force_login(user)
        for level, text in ((SandboxLevel.FULL, "Aislamiento comprobado con"),
                            (SandboxLevel.GUARD, "Aislamiento parcial"),
                            (SandboxLevel.UNAVAILABLE, "Sin aislamiento de procesos verificado")):
            with patch.object(sandbox, "_report", SandboxReport(level, "bubblewrap", "Instala bubblewrap.")):
                page = self.client.get(reverse("project_detail", args=[ws.pk]), headers={"host": "localhost"})
                self.assertContains(page, f"No disponible. {text}")
                self.assertContains(page, 'value="autonomous" disabled')
                response = self.client.post(
                    reverse("api_session_create"), {"workspace_id": ws.pk, "task_description": "x", "mode": "autonomous"},
                    content_type="application/json", headers={"host": "localhost", "origin": "http://localhost"},
                )
                self.assertContains(response, text, status_code=400)
        self.assertFalse(AgentSession.objects.exists())
