import ctypes
import json
import os
import secrets
import sqlite3
import subprocess
import sys
import time
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import skipIf, skipUnless
from unittest.mock import patch

import psutil
from django.conf import settings
from django.test import SimpleTestCase

from apps.core.paths import LocalPaths
from apps.runtime.local_worker import register_worker
from apps.runtime.supervisor import ProcessSupervisor


_SLEEP = [sys.executable, "-c", "import time; time.sleep(60)"]
_TASK = """
import json, os, subprocess, sys, time
from pathlib import Path

child = None
if sys.argv[2] == "tree":
    child = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"])
path = Path(sys.argv[1])
temporary = path.with_suffix(".tmp")
temporary.write_text(json.dumps([os.getpid()] + ([child.pid] if child else [])), encoding="utf-8")
temporary.replace(path)
time.sleep(60)
"""
_OWNER = """
import json, os, sys
from pathlib import Path
from apps.runtime.supervisor import ProcessSupervisor

root = Path(sys.argv[1])
with ProcessSupervisor() as supervisor:
    pids = [supervisor.start(str(index), [sys.executable, "-c", sys.argv[2],
              str(root / f"child-{index}.json"), "tree" if index == 0 else "solo"], cwd=root)
            for index in range(3)]
    (root / "parent.tmp").write_text(json.dumps([os.getpid(), *pids]), encoding="utf-8")
    (root / "parent.tmp").replace(root / "parent.json")
    sys.stdin.read()
"""


class ProcessSupervisorTests(SimpleTestCase):
    def setUp(self):
        temporary = TemporaryDirectory(prefix="kron-runtime-")
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name).resolve()

    def until(self, condition, timeout=8):
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            result = condition()
            if result:
                return result
            time.sleep(0.02)
        self.fail("Venció el plazo de la prueba de supervisión.")

    def _workload_processes(self, root_pids):
        files = [self.root / f"child-{index}.json" for index in range(3)]
        self.until(lambda: all(path.is_file() for path in files))
        pids = {*root_pids, *(pid for file in files for pid in json.loads(file.read_text(encoding="utf-8")))}
        self.assertGreaterEqual(len(pids), 4)
        return [psutil.Process(pid) for pid in pids]

    def _no_running_processes(self, processes):
        for process in processes:
            try:
                if process.is_running() and process.status() != psutil.STATUS_ZOMBIE:
                    return False
            except psutil.NoSuchProcess:
                continue
        return True

    def _check_cleanup(self, processes, started):
        self.until(lambda: self._no_running_processes(processes), timeout=2)
        self.assertLess(time.monotonic() - started, 2)

    def test_shutdown_stops_three_workers_and_a_descendant(self):
        with ProcessSupervisor() as supervisor:
            pids = [
                supervisor.start(str(index), [sys.executable, "-c", _TASK,
                    str(self.root / f"child-{index}.json"), "tree" if index == 0 else "solo"], cwd=self.root)
                for index in range(3)
            ]
            processes = self._workload_processes(pids)
            started = time.monotonic()
            supervisor.shutdown()
            self._check_cleanup(processes, started)
            self.assertIsNone(supervisor.status("0").pid)
            supervisor.shutdown()

    def test_forced_parent_exit_stops_three_workers_and_a_descendant(self):
        with subprocess.Popen(
            [sys.executable, "-c", _OWNER, str(self.root), _TASK],
            stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE,
        ) as owner:
            try:
                parent_file = self.root / "parent.json"
                self.until(parent_file.is_file, timeout=12)
                owner_pid, *pids = json.loads(parent_file.read_text(encoding="utf-8"))
                parent = psutil.Process(owner_pid)
                self.assertTrue(parent.pid == owner.pid or parent.ppid() == owner.pid)
                processes = self._workload_processes(pids)
                started = time.monotonic()
                parent.kill()
                self._check_cleanup(processes, started)
            finally:
                try:
                    owner.communicate(input=b"", timeout=5)
                except subprocess.TimeoutExpired:
                    owner.kill()
                    owner.communicate(timeout=5)

    @skipIf(os.name == "nt", "SIGTERM y SIGKILL son señales POSIX.")
    def test_shutdown_escalates_when_a_child_ignores_sigterm(self):
        marker = self.root / "signal-ready"
        code = ("import signal,sys,time; from pathlib import Path; "
                "signal.signal(signal.SIGTERM, signal.SIG_IGN); Path(sys.argv[1]).touch(); time.sleep(60)")
        with ProcessSupervisor() as supervisor:
            pid = supervisor.start("stubborn", [sys.executable, "-c", code, str(marker)], cwd=self.root)
            self.until(marker.is_file)
            process = psutil.Process(pid)
            started = time.monotonic()
            supervisor.shutdown(grace=0.25)
            self._check_cleanup([process], started)
            self.assertGreaterEqual(time.monotonic() - started, 0.23)

    @skipUnless(os.name == "nt", "El rechazo de Job Object es específico de Windows.")
    def test_failed_job_assignment_never_executes_workload(self):
        from apps.runtime import win32_job

        update = win32_job._kernel.UpdateProcThreadAttribute

        def deny_assignment(buffer, flags, key, values, size, previous, returned):
            if key == win32_job._JOB_LIST:
                ctypes.set_last_error(5)
                return False
            return update(buffer, flags, key, values, size, previous, returned)

        marker = self.root / "unexpected"
        with ProcessSupervisor() as supervisor, patch.object(
            win32_job._kernel, "UpdateProcThreadAttribute", side_effect=deny_assignment,
        ):
            with self.assertRaises(OSError):
                supervisor.start("blocked", [sys.executable, "-c",
                    "import sys; from pathlib import Path; Path(sys.argv[1]).touch()", str(marker)], cwd=self.root)
            self.assertFalse(marker.exists())

    def test_restarts_have_backoff_and_a_limit(self):
        log = self.root / "attempts"
        code = ("import sys,time; from pathlib import Path; "
                "p=Path(sys.argv[1]); p.open('a').write(str(time.monotonic())+'\\n'); sys.exit(7)")
        with ProcessSupervisor(backoff=0.1, max_backoff=0.2) as supervisor:
            supervisor.start(
                "retry", [sys.executable, "-c", code, str(log)], cwd=self.root, restart_limit=2,
            )
            self.until(lambda: supervisor.status("retry").restarts == 2
                       and supervisor.status("retry").pid is None)
            status = supervisor.status("retry")
            self.assertEqual(status.exit_code, 7)
            self.assertFalse(status.waiting_to_restart)
            attempts = [float(line) for line in log.read_text().splitlines()]
            self.assertEqual(len(attempts), 3)
            self.assertGreaterEqual(attempts[1] - attempts[0], 0.1)
            self.assertGreaterEqual(attempts[2] - attempts[1], 0.2)

    def test_heartbeat_refresh_and_expiry(self):
        with ProcessSupervisor() as supervisor:
            pid = supervisor.start("heartbeat", _SLEEP, cwd=self.root, heartbeat_timeout=0.4)
            for _ in range(5):
                time.sleep(0.1)
                supervisor.heartbeat("heartbeat")
            self.assertEqual(supervisor.status("heartbeat").pid, pid)
            self.until(lambda: supervisor.status("heartbeat").pid is None, timeout=2)

    def test_environment_filter_and_cooperative_stop(self):
        marker = self.root / "environment"
        stop = self.root / "cooperative"
        code = ("import os,sys,time; from pathlib import Path\n"
                "Path(sys.argv[1]).write_text(str('TEST_PROVIDER_TOKEN' in os.environ))\n"
                "while not Path(sys.argv[2]).exists(): time.sleep(.02)")
        with ProcessSupervisor() as supervisor, patch.dict(os.environ, {"TEST_PROVIDER_TOKEN": secrets.token_hex(16)}):
            with self.assertRaises(ValueError):
                supervisor.start("invalid", _SLEEP, cwd=self.root, environment={"DJANGO_SECRET_KEY": "ignored"})
            supervisor.start("cooperative", [sys.executable, "-c", code, str(marker), str(stop)],
                             cwd=self.root, shutdown_request=stop.touch)
            self.until(marker.is_file)
            self.assertEqual(marker.read_text(), "False")
            supervisor.shutdown()
            self.assertTrue(stop.is_file())

    def test_supervised_worker_uses_the_configured_local_database(self):
        env = {**os.environ, "KRONCODE_DATA_DIR": str(self.root), "DJANGO_SECRET_KEY": secrets.token_urlsafe(32)}
        command = [sys.executable, "manage.py"]
        seed = "from apps.runtime.models import InferenceJob; InferenceJob.objects.create(prompt='hola')"
        for args in (["migrate", "--noinput", "--verbosity", "0"], ["shell", "-c", seed]):
            result = subprocess.run([*command, *args], cwd=settings.BASE_DIR, env=env, capture_output=True, timeout=30)
            self.assertEqual(result.returncode, 0, result.stderr)
        paths = LocalPaths(self.root, self.root / "logs")
        paths.prepare()

        def completed():
            with closing(sqlite3.connect(paths.database)) as connection:
                status, text = connection.execute("SELECT status, result_text FROM runtime_inferencejob").fetchone()
                return text if status == "completed" else None

        with ProcessSupervisor() as supervisor:
            pid = register_worker(supervisor, paths, settings.BASE_DIR)
            try:
                self.until(completed, timeout=15)
            except AssertionError:
                self.fail((paths.logs / "worker.log").read_text(encoding="utf-8", errors="replace"))
            self.assertEqual(supervisor.status("inference-worker").pid, pid)
        self.assertIn("Worker escuchando trabajos", (paths.logs / "worker.log").read_text(encoding="utf-8"))
