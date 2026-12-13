import json
import os
import secrets
import socket
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Barrier
from unittest.mock import patch
from urllib.parse import urlsplit

import httpx
from django.contrib.auth import get_user_model
from django.test import Client, SimpleTestCase, TestCase

from apps.accounts.desktop_auth import DesktopProfileError, DesktopSession, select_desktop_profile
from desktop.launcher import BootstrapError
from desktop.server import EmbeddedASGIServer


HANDSHAKE = "/accounts/desktop-handshake/"
PROFILE = "/accounts/profile/"
LOGIN = "/accounts/login/"
COOKIE = "kroncode_desktop_session"
_SERVE = """
import json, sys
from pathlib import Path
from desktop.server import desktop_server

path = Path(sys.argv[1])
mode = sys.argv[3]
with desktop_server(sys.argv[2] or None, require_password=None if mode == "stored" else mode == "password") as (server, session):
    temporary = path.with_suffix(".tmp")
    temporary.write_text(json.dumps({"origin": server.origin, "entry": session.bootstrap_path()}), encoding="utf-8")
    temporary.rename(path)
    sys.stdin.read()
"""
_USERS = """
import os
from django.contrib.auth import get_user_model
from desktop.launcher import bootstrap

with bootstrap():
    for name in ("seleccionado", "otra-cuenta"):
        get_user_model().objects.create_user(username=name, password=os.environ["KRON_DESKTOP_TEST_PASSWORD"])
"""


class DesktopNetworkTests(SimpleTestCase):
    def setUp(self):
        temporary = TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.password = secrets.token_urlsafe(24)
        self.env = {
            **os.environ, "KRONCODE_DATA_DIR": str(self.root),
            "DJANGO_SECRET_KEY": secrets.token_urlsafe(48),
            "KRON_DESKTOP_TEST_PASSWORD": self.password,
            "PYTHONIOENCODING": "utf-8",
        }

    @contextmanager
    def running(self, username="", mode="auto"):
        ready = self.root / f"{secrets.token_hex(8)}.json"
        with subprocess.Popen(
            [sys.executable, "-c", _SERVE, str(ready), username, mode],
            env=self.env, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, encoding="utf-8",
        ) as process:
            launch = None
            try:
                deadline = time.monotonic() + 40
                while not ready.exists() and process.poll() is None and time.monotonic() < deadline:
                    time.sleep(0.05)
                if not ready.is_file():
                    if process.poll() is not None:
                        self.fail(f"El servidor Desktop terminó antes de arrancar.\n{process.communicate()[1]}")
                    self.fail("El servidor Desktop no terminó de arrancar.")
                launch = json.loads(ready.read_text(encoding="utf-8"))
                yield launch
            finally:
                try:
                    stdout, stderr = process.communicate(input="", timeout=12)
                except subprocess.TimeoutExpired:
                    process.kill()
                    process.communicate(timeout=10)
                    self.fail("El proceso Desktop no se detuvo.")
                if launch is not None:
                    self.assertEqual(process.returncode, 0, stderr)
                    nonce = urlsplit(launch["entry"]).fragment.removeprefix("nonce=")
                    if nonce:
                        self.assertNotIn(nonce, stdout + stderr)
                    self.assert_port_closed(urlsplit(launch["origin"]).port)

    def assert_port_closed(self, port):
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
            probe.settimeout(1)
            self.assertNotEqual(probe.connect_ex(("127.0.0.1", port)), 0)

    def handshake(self, client, launch, barrier=None):
        page = client.get(HANDSHAKE)
        self.assertEqual(page.status_code, 200)
        self.assertIn("/static/js/desktop-handshake.js", page.text)
        self.assertEqual(page.headers["Referrer-Policy"], "same-origin")
        if barrier is not None:
            barrier.wait(timeout=10)
        return client.post(
            HANDSHAKE,
            data={"nonce": urlsplit(launch["entry"]).fragment.removeprefix("nonce="),
                  "csrfmiddlewaretoken": client.cookies["csrftoken"]},
            headers={"Origin": launch["origin"]},
        )

    def test_loopback_with_port_8000_occupied_and_single_use_concurrent_handshake(self):
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as occupied:
            try:
                occupied.bind(("127.0.0.1", 8000))
            except OSError:
                pass  # Otro proceso ya usa ese puerto.
            else:
                occupied.listen()
            with self.running() as launch, httpx.Client(base_url=launch["origin"], trust_env=False) as client:
                self.assertNotEqual(urlsplit(launch["origin"]).port, 8000)
                self.assertEqual(client.get("/api/core/ping/").json(), {"status": "ok"})
                self.assertEqual(client.get(PROFILE).status_code, 403)
                self.assertEqual(client.get("/api/core/health/").status_code, 403)
                self.assertEqual(client.get("/api/core/ping/", headers={"Host": "localhost"}).status_code, 403)
                self.assertEqual(client.get(
                    "/api/core/ping/", headers={"Host": "127.0.0.1:8000"},
                ).status_code, 403)
                self.assertEqual(client.get("/api/core/ping/", headers={
                    "Connection": "Upgrade", "Upgrade": "websocket", "Origin": "https://example.invalid",
                    "Sec-WebSocket-Version": "13", "Sec-WebSocket-Key": "dGhlIHNhbXBsZSBub25jZQ==",
                }).status_code, 403)
                self.assertEqual(client.post(HANDSHAKE, headers={"Origin": "https://example.invalid"}).status_code, 403)
                self.assertEqual(client.post(HANDSHAKE, headers={"Origin": launch["origin"]}).status_code, 403)
                barrier = Barrier(2)

                def candidate():
                    with httpx.Client(base_url=launch["origin"], trust_env=False) as browser:
                        response = self.handshake(browser, launch, barrier)
                        return response, browser.get(PROFILE).status_code

                with ThreadPoolExecutor(max_workers=2) as pool:
                    attempts = [pool.submit(candidate) for _ in range(2)]
                    successful, rejected = sorted((attempt.result() for attempt in attempts),
                                                  key=lambda result: result[0].status_code)
                accepted, profile_status = successful
                self.assertEqual((accepted.status_code, profile_status), (302, 200))
                self.assertEqual((rejected[0].status_code, rejected[1]), (403, 403))
                cookie = accepted.headers["Set-Cookie"].lower()
                self.assertIn(f"{COOKIE}=", cookie)
                self.assertIn("httponly", cookie)
                self.assertIn("samesite=strict", cookie)

    def test_session_from_previous_server_start_is_rejected(self):
        with self.running() as first, httpx.Client(base_url=first["origin"], trust_env=False) as client:
            self.assertEqual(self.handshake(client, first).status_code, 302)
            old_cookie = client.cookies[COOKIE]
        with self.running(mode="stored") as second, httpx.Client(base_url=second["origin"], trust_env=False) as client:
            client.cookies.set(COOKIE, old_cookie, domain="127.0.0.1", path="/")
            self.assertEqual(client.get(PROFILE).status_code, 403)
            self.assertEqual(self.handshake(client, second).status_code, 302)
            self.assertNotEqual(client.cookies[COOKIE], old_cookie)
            with httpx.Client(base_url=second["origin"], trust_env=False) as stale_browser:
                self.assertEqual(stale_browser.get(PROFILE, headers={
                    "Cookie": f"{COOKIE}={old_cookie}",
                }).status_code, 403)
            self.assertEqual(client.get(PROFILE).status_code, 200)

    def test_password_mode_rejects_handshake_and_requires_selected_account(self):
        result = subprocess.run([sys.executable, "-c", _USERS], env=self.env, capture_output=True, timeout=35)
        self.assertEqual(result.returncode, 0, result.stderr)
        with self.running(username="seleccionado", mode="password") as launch, httpx.Client(
            base_url=launch["origin"], trust_env=False,
        ) as client:
            self.assertEqual(launch["entry"], LOGIN)
            self.assertEqual(client.get(HANDSHAKE).status_code, 403)
            self.assertEqual(client.get(LOGIN).status_code, 200)
            for username, expected in [("otra-cuenta", 200), ("seleccionado", 302)]:
                response = client.post(LOGIN, headers={"Origin": launch["origin"]}, data={
                    "username": username, "password": self.password,
                    "csrfmiddlewaretoken": client.cookies["csrftoken"],
                })
                self.assertEqual(response.status_code, expected)
                self.assertEqual(client.get(PROFILE).status_code, 200 if expected == 302 else 403)
            self.assertEqual(client.get("/accounts/register/").status_code, 403)
        with self.running(mode="stored") as launch:
            self.assertEqual(launch["entry"], LOGIN)

    def test_chrome_executes_the_fragment_handshake(self):
        chrome = os.getenv("KRONCODE_TEST_CHROME")
        if not chrome:
            self.skipTest("Configura KRONCODE_TEST_CHROME para probar el flujo de navegador.")
        with self.running() as launch:
            result = subprocess.run([
                chrome, "--headless", "--disable-background-networking", "--no-first-run", "--no-proxy-server",
                "--host-resolver-rules=MAP * ~NOTFOUND, EXCLUDE 127.0.0.1",
                f"--user-data-dir={self.root / 'chrome'}", "--virtual-time-budget=6000",
                "--dump-dom", launch["origin"] + launch["entry"],
            ], capture_output=True, timeout=35)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertIn(b"<title>Panel", result.stdout)
            self.assertNotIn(launch["entry"].split("#nonce=")[1].encode("ascii"), result.stdout)

    def test_readiness_failure_closes_the_reserved_socket(self):
        async def unavailable(scope, receive, send):
            await send({"type": "http.response.start", "status": 503, "headers": []})
            await send({"type": "http.response.body", "body": b""})

        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as listener:
            listener.bind(("127.0.0.1", 0))
            server = EmbeddedASGIServer(listener, unavailable)
            try:
                server.start()
                with self.assertRaisesMessage(BootstrapError, "no respondió"):
                    server.wait_until_ready(timeout=0.5)
            finally:
                server.stop()
            self.assert_port_closed(server.port)


class DesktopSessionTests(SimpleTestCase):
    def test_nonce_expires_after_thirty_seconds_and_cannot_be_reissued(self):
        session = DesktopSession(user_id=1, require_password=False)
        with patch("apps.accounts.desktop_auth.time.monotonic", return_value=100):
            nonce = session.bootstrap_path().split("#nonce=")[1]
            self.assertFalse(session.consume("!" * 43))
        with patch("apps.accounts.desktop_auth.time.monotonic", return_value=130):
            self.assertFalse(session.consume(nonce))
        with self.assertRaises(RuntimeError):
            session.bootstrap_path()

    def test_web_mode_does_not_enable_desktop_handshake(self):
        client = Client(headers={"host": "localhost"})
        self.assertEqual(client.get(HANDSHAKE).status_code, 404)
        self.assertEqual(client.get(LOGIN).status_code, 200)


class ProfileSelectionTests(TestCase):
    def test_accounts_require_explicit_selection_and_admin_requires_password(self):
        users = get_user_model().objects
        admin = users.create_superuser(username="admin-local", password=secrets.token_urlsafe(20))
        users.create_user(username="inactivo", is_active=False)
        with self.assertRaises(DesktopProfileError):
            select_desktop_profile(None, require_password=False)
        with self.assertRaises(DesktopProfileError):
            select_desktop_profile("inactivo", require_password=False)
        with self.assertRaises(DesktopProfileError):
            select_desktop_profile(admin.username, require_password=False)
        self.assertEqual(select_desktop_profile(admin.username, require_password=True), admin.pk)
