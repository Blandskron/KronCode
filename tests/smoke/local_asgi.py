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
        client.get("/accounts/login/").raise_for_status()
        login = client.post("/accounts/login/", data={
            "username": "smoke-user", "password": password, "csrfmiddlewaretoken": client.cookies["csrftoken"],
        })
        assert login.status_code == 302, login.status_code
        page = client.get("/chat/1/").raise_for_status()
        for path in ("/static/css/chat.css", "/static/js/chat.js", "/static/vendor/dompurify/purify.min.js"):
            assert path in page.text, path
            assert client.get(path).raise_for_status().content, path
        stylesheet = client.head("/static/css/chat.css").raise_for_status()
        assert stylesheet.headers["content-type"] == "text/css" and not stylesheet.content
        with client.stream(
            "POST", "/chat/1/stream/", json={"message": "hola"},
            headers={"X-CSRFToken": client.cookies["csrftoken"]},
        ) as response:
            response.raise_for_status()
            assert response.headers["content-type"] == "text/event-stream"
            events = [json.loads(line[6:]) for line in response.iter_lines() if line.startswith("data: ")]
        assert "token" in events[0] and events[-1] == {"done": True}, events


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--journal-mode", choices=("wal", "delete"))
    options = parser.parse_args()
    with TemporaryDirectory(prefix="kroncode-asgi-") as directory:
        data = Path(directory)
        password = token_hex(16)
        env = {
            **os.environ, "KRONCODE_DATA_DIR": str(data), "DJANGO_DEBUG": "False",
            "DJANGO_SECRET_KEY": token_hex(32), "DJANGO_ALLOWED_HOSTS": "127.0.0.1",
            "INFERENCE_BACKEND": "mock", "KRON_SMOKE_PASSWORD": password,
        }
        for args in (
            ["prepare_local_data"], ["migrate", "--noinput", "--verbosity", "0"],
            ["collectstatic", "--noinput", "--verbosity", "0"],
            ["shell", "-c", (
                "import os; from django.contrib.auth import get_user_model; from apps.chat.models import ChatThread; "
                "user = get_user_model().objects.create_user(username='smoke-user', password=os.environ['KRON_SMOKE_PASSWORD']); "
                "ChatThread.objects.create(user=user, title='ASGI smoke')"
            ), "--verbosity", "0"],
        ):
            subprocess.run([sys.executable, "manage.py", *args], cwd=ROOT, env=env, check=True)
        with closing(sqlite3.connect(data / "kroncode.sqlite3")) as database:
            journal = database.execute("PRAGMA journal_mode").fetchone()[0]
            if options.journal_mode is not None:
                assert journal == options.journal_mode, journal

        log = data / "uvicorn.log"
        with log.open("w", encoding="utf-8") as output:
            process = subprocess.Popen([
                sys.executable, "-m", "uvicorn", "config.asgi:application", "--host", "127.0.0.1", "--port", "0",
            ], cwd=ROOT, env=env, stdout=output, stderr=subprocess.STDOUT)
            try:
                verify_http(wait_for_url(process, log), password)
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
