"""Exercise the production ASGI entry point with an isolated local database."""

import argparse
import json
import os
import re
import sqlite3
import subprocess
import sys
import time
from contextlib import closing
from pathlib import Path
from secrets import token_hex
from tempfile import TemporaryDirectory

import httpx


ROOT = Path(__file__).resolve().parents[2]


def wait_for_url(process, log):
    deadline = time.monotonic() + 15
    while time.monotonic() < deadline:
        output = log.read_text(encoding="utf-8", errors="replace")
        endpoint = re.search(r"http://127\.0\.0\.1:\d+", output)
        if endpoint:
            return endpoint.group(0)
        if process.poll() is not None:
            raise RuntimeError(output)
        time.sleep(0.1)
    raise RuntimeError("Uvicorn did not bind to loopback before the timeout.")


def verify_http(origin, password):
    with httpx.Client(base_url=origin, trust_env=False) as client:
        assert client.get("/api/core/ping/").raise_for_status().json() == {"status": "ok"}
        assert client.get("/api/core/health/").status_code == 401
        assert client.get("/static/js/chat.js", headers={"Host": "example.invalid"}).status_code == 403
        login_page = client.get("/accounts/login/").raise_for_status()
        assert "script-src 'self'" in login_page.headers["Content-Security-Policy"]
        assert "/static/js/theme-boot.js" in login_page.text
        assert "<title>Iniciar sesión · KronCode</title>" in login_page.text
        manifest = client.get("/static/manifest.webmanifest").raise_for_status()
        assert manifest.headers["content-type"] == "application/manifest+json"
        assert manifest.json()["name"] == "KronCode"
        icon = client.head("/static/img/kroncode-icon.svg").raise_for_status()
        assert icon.headers["content-type"] == "image/svg+xml" and not icon.content
        missing = client.get("/pagina-que-no-existe/")
        assert missing.status_code == 404 and "Página no encontrada · KronCode" in missing.text
        assert client.post("/accounts/login/", headers={"Origin": "http://example.invalid"}).status_code == 403
        login = client.post("/accounts/login/", data={
            "username": "smoke-user", "password": password, "csrfmiddlewaretoken": client.cookies["csrftoken"],
        }, headers={"Origin": origin})
        assert login.status_code == 302, login.status_code
        health = client.get("/api/core/health/").raise_for_status().json()
        assert "metrics" in health and "inference" in health
        page = client.get("/chat/1/").raise_for_status()
        for path in ("/static/css/chat.css", "/static/js/chat.js", "/static/vendor/dompurify/purify.min.js"):
            assert path in page.text, path
            assert client.get(path).raise_for_status().content, path
        stylesheet = client.head("/static/css/chat.css").raise_for_status()
        assert stylesheet.headers["content-type"] == "text/css" and not stylesheet.content
        with client.stream(
            "POST", "/chat/1/stream/", json={"message": "hola"},
            headers={"Origin": origin, "X-CSRFToken": client.cookies["csrftoken"]},
        ) as response:
            response.raise_for_status()
            assert response.headers["content-type"] == "text/event-stream"
            events = [json.loads(line[6:]) for line in response.iter_lines() if line.startswith("data: ")]
        assert events[0]["request_id"] and events[0]["user_message_id"] > 0 and "token" in events[1], events
        assert events[-2]["metrics"]["summary"], events
        assert events[-1]["done"] and events[-1]["assistant_message_id"] > 0, events


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--journal-mode", choices=("wal", "delete"))
    parser.add_argument("--chrome", help="Run browser checks with this Chromium or Chrome executable.")
    options = parser.parse_args()
    with TemporaryDirectory(prefix="kroncode-asgi-") as directory:
        data = Path(directory)
        password = token_hex(16)
        env = {
            **os.environ, "KRONCODE_DATA_DIR": str(data), "DJANGO_DEBUG": "False",
            "DJANGO_SECRET_KEY": "", "DJANGO_ALLOWED_HOSTS": "127.0.0.1",
            "INFERENCE_BACKEND": "mock", "KRON_SMOKE_PASSWORD": password,
        }
        (data / "workspace" / "nested" / "deep").mkdir(parents=True)
        for args in (
            ["prepare_local_data"], ["migrate", "--noinput", "--verbosity", "0"],
            ["collectstatic", "--noinput", "--verbosity", "0"],
            ["shell", "-c", (
                "import os; from pathlib import Path; from django.contrib.auth import get_user_model; "
                "from apps.chat.models import ChatMessage, ChatThread; from apps.projects.models import Workspace; "
                "user = get_user_model().objects.create_user(username='smoke-user', password=os.environ['KRON_SMOKE_PASSWORD']); "
                "thread = ChatThread.objects.create(user=user, title='ASGI smoke'); "
                "ChatMessage.objects.create(thread=thread, role='assistant', content='**Chat con CSP**'); "
                "Workspace.objects.create(user=user, name='Workspace CSP', root_path=Path(os.environ['KRONCODE_DATA_DIR']) / 'workspace')"
            ), "--verbosity", "0"],
        ):
            subprocess.run([sys.executable, "manage.py", *args], cwd=ROOT, env=env, check=True)
        with closing(sqlite3.connect(data / "kroncode.sqlite3")) as database:
            journal = database.execute("PRAGMA journal_mode").fetchone()[0]
            if options.journal_mode is not None:
                assert journal == options.journal_mode, journal
        assert (data / "config" / "django-secret-key").is_file()

        log = data / "uvicorn.log"
        with log.open("w", encoding="utf-8") as output:
            process = subprocess.Popen([
                sys.executable, "-m", "uvicorn", "config.asgi:application", "--host", "127.0.0.1", "--port", "0",
                "--no-proxy-headers",
            ], cwd=ROOT, env=env, stdout=output, stderr=subprocess.STDOUT)
            try:
                origin = wait_for_url(process, log)
                verify_http(origin, password)
                if options.chrome:
                    subprocess.run(
                        ["node", "tests/browser/local-security.mjs", options.chrome, origin],
                        cwd=ROOT, env=env, check=True, timeout=60,
                    )
            finally:
                process.terminate()
                try:
                    process.wait(timeout=10)
                except subprocess.TimeoutExpired:
                    process.kill()
                    process.wait()
    print(f"DEBUG=False: authenticated chat, local CSS/JS, HEAD, SSE and SQLite journal={journal} passed.")


if __name__ == "__main__":
    main()
