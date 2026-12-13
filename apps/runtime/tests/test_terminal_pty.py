import asyncio
import json
import os
import re
import sys
import time
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

import psutil
from asgiref.testing import ApplicationCommunicator
from django.conf import settings
from django.contrib.auth import get_user_model
from django.test import SimpleTestCase, TestCase

from apps.accounts.desktop_auth import DesktopSession, bind_desktop_session
from apps.core.middleware import guard_local_asgi
from apps.projects.models import Workspace
from apps.runtime import terminal
from apps.runtime.supervisor import ProcessSupervisor
from apps.runtime.terminal import terminal_environment, terminal_router

HOST = "127.0.0.1:9000"
_FAKE_SHELL = r"""
import os, subprocess, sys, time

print("ready", flush=True)
for line in sys.stdin:
    command = line.strip()
    if command == "size":
        size = os.get_terminal_size(sys.stdout.fileno())
        print(f"size={size.columns}x{size.lines}", flush=True)
    elif command == "sleep":
        try:
            print("sleeping", flush=True)
            time.sleep(30)
        except KeyboardInterrupt:
            print("interrupted", flush=True)
    elif command == "spawn":
        child = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"])
        print(f"pids={os.getpid()},{child.pid},end", flush=True)
    elif command == "exit":
        sys.exit(3)
"""


def _unused_application(scope, receive, send):
    raise AssertionError("El tráfico WebSocket no debe llegar a Django.")


class TerminalEnvironmentTests(SimpleTestCase):
    def test_hides_internal_variables_and_declares_color_terminal(self):
        env = terminal_environment({
            "PATH": "/usr/bin", "HOME": "/home/dev", "KRONCODE_DATA_DIR": "/data",
            "DJANGO_SETTINGS_MODULE": "config.settings", "LLAMA_API_KEY": "secreto", "_PYI_APPLICATION_HOME_DIR": "x",
        })
        self.assertEqual(env["PATH"], "/usr/bin")
        self.assertEqual(env["HOME"], "/home/dev")
        self.assertEqual(env["TERM"], "xterm-256color")
        for name in ("KRONCODE_DATA_DIR", "DJANGO_SETTINGS_MODULE", "LLAMA_API_KEY", "_PYI_APPLICATION_HOME_DIR"):
            self.assertNotIn(name, env)

    def test_bundle_restores_user_library_path(self):
        with patch.object(sys, "frozen", True, create=True):
            env = terminal_environment({
                "LD_LIBRARY_PATH": "/bundle", "LD_LIBRARY_PATH_ORIG": "/user", "DYLD_LIBRARY_PATH": "/bundle",
            })
        self.assertEqual(env["LD_LIBRARY_PATH"], "/user")
        self.assertNotIn("LD_LIBRARY_PATH_ORIG", env)
        self.assertNotIn("DYLD_LIBRARY_PATH", env)

    def test_shell_command_is_an_absolute_executable(self):
        argv = terminal.shell_command()
        self.assertTrue(Path(argv[0]).is_absolute())
        self.assertTrue(Path(argv[0]).is_file())


class TerminalWebSocketTests(TestCase):
    def setUp(self):
        temporary = TemporaryDirectory(prefix="kron-terminal-")
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name).resolve() / "kron-term-workspace"
        self.root.mkdir()
        self.shell = self.root.parent / "fake_shell.py"
        self.shell.write_text(_FAKE_SHELL, encoding="utf-8")
        self.fake_argv = [sys.executable, "-u", str(self.shell)]
        users = get_user_model().objects
        self.user = users.create_user(username="dev", password="clave-local-segura")
        self.other = users.create_user(username="otra", password="clave-local-segura")
        self.workspace = Workspace.objects.create(user=self.user, name="Kron", root_path=str(self.root))
        self.foreign = Workspace.objects.create(user=self.other, name="Ajeno", root_path=str(self.root))
        self.client.force_login(self.user)
        self.cookie = self.client.cookies[settings.SESSION_COOKIE_NAME].value

    def headers(self, *, origin=f"http://{HOST}", cookie=True):
        headers = [(b"host", HOST.encode())]
        if origin is not None:
            headers.append((b"origin", origin.encode()))
        if cookie:
            headers.append((b"cookie", f"{settings.SESSION_COOKIE_NAME}={self.cookie}".encode()))
        return headers

    def router(self, **options):
        options.setdefault("argv", self.fake_argv)
        application = terminal_router(_unused_application, **options)
        self.addCleanup(application.terminals.executor.shutdown, wait=False)
        return application

    async def connect(self, application, *, workspace=None, headers=None, query=b""):
        workspace = workspace or self.workspace
        communicator = ApplicationCommunicator(guard_local_asgi(application), {
            "type": "websocket", "scheme": "ws", "server": ("127.0.0.1", 9000),
            "path": f"/ws/projects/{workspace.pk}/terminal/", "query_string": query,
            "headers": self.headers() if headers is None else headers,
        })
        await communicator.send_input({"type": "websocket.connect"})
        return communicator, await communicator.receive_output(15)

    async def send(self, communicator, **payload):
        await communicator.send_input({"type": "websocket.receive", "text": json.dumps(payload)})

    async def read_until(self, communicator, expected=None, *, until=None, timeout=20):
        """Acumular la salida hasta ver `expected` o el mensaje `until` ("exit" o "close")."""
        text = ""
        deadline = time.monotonic() + timeout
        while (remaining := deadline - time.monotonic()) > 0:
            try:
                message = await communicator.receive_output(remaining)
            except TimeoutError:
                break
            if message["type"] == "websocket.send":
                payload = json.loads(message["text"])
                if payload["type"] == "output":
                    text += payload["data"]
                    if expected is not None and expected in text:
                        return text, payload
                elif until == "exit":
                    return text, payload
            elif message["type"] == "websocket.close":
                if until == "close":
                    return text, message
                self.fail(f"La terminal se cerró antes de {expected or until!r}: {text[-400:]!r}")
        self.fail(f"No apareció {expected or until!r}: {text[-600:]!r}")

    async def disconnect(self, communicator):
        await communicator.send_input({"type": "websocket.disconnect", "code": 1000})
        await communicator.wait(15)

    async def test_real_shell_runs_commands_in_workspace_root(self):
        application = terminal_router(_unused_application)
        self.addCleanup(application.terminals.executor.shutdown, wait=False)
        communicator, accepted = await self.connect(application, query=b"cols=300&rows=40")
        self.assertEqual(accepted["type"], "websocket.accept")
        if os.name == "nt" and "cmd.exe" not in terminal.shell_command()[0].lower():
            command = "Write-Output ('kron-' + (6*7)); (Get-Location).Path\r"
        elif os.name == "nt":
            command = "set /a 6*7 & echo. & echo kron-%CD%\r"
        else:
            command = 'echo "kron-$((6*7))"; pwd\r'
        await self.send(communicator, type="input", data=command)
        expected = "42" if "cmd.exe" in terminal.shell_command()[0].lower() else "kron-42"
        text, _ = await self.read_until(communicator, expected)
        if self.root.name not in text:
            text += (await self.read_until(communicator, self.root.name))[0]
        self.assertIn(self.root.name, text)
        await self.disconnect(communicator)

    async def test_echo_resize_and_ctrl_c(self):
        communicator, accepted = await self.connect(self.router(), query=b"cols=100&rows=30")
        self.assertEqual(accepted["type"], "websocket.accept")
        await self.read_until(communicator, "ready")
        await self.send(communicator, type="input", data="size\r")
        await self.read_until(communicator, "size=100x30")

        await self.send(communicator, type="resize", cols=132, rows=43)
        await self.send(communicator, type="input", data="size\r")
        await self.read_until(communicator, "size=132x43")

        await self.send(communicator, type="input", data="sleep\r")
        await self.read_until(communicator, "sleeping")
        await self.send(communicator, type="input", data="\x03")
        await self.read_until(communicator, "interrupted")
        await self.disconnect(communicator)

    async def test_shell_exit_reports_code_and_closes(self):
        communicator, _ = await self.connect(self.router())
        await self.read_until(communicator, "ready")
        await self.send(communicator, type="input", data="exit\r")
        _, payload = await self.read_until(communicator, until="exit")
        self.assertEqual(payload, {"type": "exit", "code": 3})
        _, closing = await self.read_until(communicator, until="close")
        self.assertEqual(closing["code"], terminal.CLOSE_NORMAL)
        await communicator.wait(5)

    async def test_disconnect_leaves_no_orphan_processes(self):
        with ProcessSupervisor() as supervisor:
            application = self.router(supervisor=supervisor)
            communicator, _ = await self.connect(application)
            self.assertIsNone(supervisor.status("terminal-1").exit_code)
            await self.read_until(communicator, "ready")
            await self.send(communicator, type="input", data="spawn\r")
            text, _ = await self.read_until(communicator, ",end")
            pids = [int(pid) for pid in re.search(r"pids=([0-9]+),([0-9]+),end", text).groups()]
            self.assertTrue(all(psutil.pid_exists(pid) for pid in pids))
            await self.disconnect(communicator)
            deadline = time.monotonic() + 5
            while any(_running(pid) for pid in pids) and time.monotonic() < deadline:
                await asyncio.sleep(0.05)
            self.assertFalse([pid for pid in pids if _running(pid)])
            with self.assertRaises(KeyError):
                supervisor.status("terminal-1")

    async def test_supervisor_shutdown_closes_open_terminal(self):
        supervisor = ProcessSupervisor()
        communicator, _ = await self.connect(self.router(supervisor=supervisor))
        await self.read_until(communicator, "ready")
        await asyncio.get_running_loop().run_in_executor(None, supervisor.shutdown)
        _, payload = await self.read_until(communicator, until="exit")
        self.assertEqual(payload["type"], "exit")
        await self.read_until(communicator, until="close")
        await communicator.wait(5)

    async def test_rejects_cross_site_and_anonymous_connections(self):
        application = self.router()
        for headers in (
            self.headers(origin="https://evil.com"),
            self.headers(origin=None),
            self.headers(origin="http://localhost:9000"),
            self.headers(cookie=False),
            self.headers()[:2] + [(b"cookie", f"{settings.SESSION_COOKIE_NAME}=desconocida".encode())],
        ):
            with self.subTest(headers=headers):
                _, response = await self.connect(application, headers=headers)
                self.assertEqual(response, {"type": "websocket.close", "code": terminal.CLOSE_FORBIDDEN})
        self.assertTrue(application.terminals.reserve())

    async def test_router_checks_origin_without_the_host_guard(self):
        communicator = ApplicationCommunicator(self.router(), {
            "type": "websocket", "path": f"/ws/projects/{self.workspace.pk}/terminal/",
            "headers": self.headers(origin="https://evil.com"),
        })
        await communicator.send_input({"type": "websocket.connect"})
        self.assertEqual((await communicator.receive_output(5))["code"], terminal.CLOSE_FORBIDDEN)

    async def test_rejects_foreign_workspaces_and_unknown_paths(self):
        application = self.router()
        _, response = await self.connect(application, workspace=self.foreign)
        self.assertEqual(response["code"], terminal.CLOSE_NOT_FOUND)
        communicator = ApplicationCommunicator(guard_local_asgi(application), {
            "type": "websocket", "scheme": "ws", "server": ("127.0.0.1", 9000),
            "path": "/ws/projects/../terminal/", "headers": self.headers(),
        })
        await communicator.send_input({"type": "websocket.connect"})
        self.assertEqual((await communicator.receive_output(5))["code"], terminal.CLOSE_NOT_FOUND)

    async def test_desktop_requires_the_session_of_this_launch(self):
        desktop = DesktopSession(self.user.pk, require_password=False)
        _, response = await self.connect(bind_desktop_session(self.router(), desktop))
        self.assertEqual(response["code"], terminal.CLOSE_FORBIDDEN)

    async def test_limits_concurrent_sessions_and_malformed_messages(self):
        application = self.router(max_sessions=1)
        first, accepted = await self.connect(application)
        self.assertEqual(accepted["type"], "websocket.accept")
        refused, accepted_busy = await self.connect(application)
        self.assertEqual(accepted_busy["type"], "websocket.accept")
        self.assertEqual((await refused.receive_output(5))["code"], terminal.CLOSE_BUSY)

        await self.read_until(first, "ready")
        for payload in ({"type": "resize", "cols": 0, "rows": 10}, {"type": "run", "data": "x"}):
            await self.send(first, **payload)
            _, closing = await self.read_until(first, until="close")
            self.assertEqual(closing["code"], terminal.CLOSE_BAD_MESSAGE)
            await first.wait(15)
            first, accepted = await self.connect(application)
            self.assertEqual(accepted["type"], "websocket.accept")
            await self.read_until(first, "ready")
        await self.disconnect(first)


def _running(pid):
    try:
        return psutil.Process(pid).status() != psutil.STATUS_ZOMBIE
    except psutil.NoSuchProcess:
        return False
