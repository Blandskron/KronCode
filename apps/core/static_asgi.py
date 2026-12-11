import asyncio
import mimetypes
import os
from pathlib import Path

from django.conf import settings


_CONTENT_TYPES = {
    ".js": "text/javascript; charset=utf-8",
    ".mjs": "text/javascript; charset=utf-8",
    ".svg": "image/svg+xml",
    ".webmanifest": "application/manifest+json",
}


def _open_static(relative):
    parts = relative.split("/")
    if any(not part or part.startswith(".") or "\\" in part or ":" in part for part in parts):
        return None
    try:
        root = Path(settings.STATIC_ROOT).resolve()
        path = root.joinpath(*parts).resolve(strict=True)
        if path.parts[:len(root.parts)] != root.parts or not path.is_file():
            return None
        return path.open("rb"), path
    except (OSError, RuntimeError, ValueError):
        return None


async def _empty_response(send, status, headers=()):
    await send({
        "type": "http.response.start", "status": status,
        "headers": [(b"content-length", b"0"), *headers],
    })
    await send({"type": "http.response.body", "body": b""})


def serve_local_static(application):
    async def with_static(scope, receive, send):
        prefix = settings.STATIC_URL
        if scope["type"] != "http" or not prefix or not scope["path"].startswith(prefix):
            return await application(scope, receive, send)

        if scope["method"] not in {"GET", "HEAD"}:
            return await _empty_response(send, 405, [(b"allow", b"GET, HEAD")])
        opened = await asyncio.to_thread(_open_static, scope["path"][len(prefix):])
        if opened is None:
            return await _empty_response(send, 404)

        file, path = opened
        try:
            size = os.fstat(file.fileno()).st_size
            content_type = _CONTENT_TYPES.get(path.suffix.lower())
            if content_type is None:
                content_type = mimetypes.guess_type(path.name)[0] or "application/octet-stream"
            await send({
                "type": "http.response.start", "status": 200,
                "headers": [
                    (b"content-type", content_type.encode("ascii")),
                    (b"content-length", str(size).encode("ascii")),
                    (b"x-content-type-options", b"nosniff"),
                ],
            })
            if scope["method"] == "GET":
                remaining = size
                while remaining:
                    chunk = await asyncio.to_thread(file.read, min(remaining, 64 * 1024))
                    if not chunk:
                        break
                    remaining -= len(chunk)
                    await send({"type": "http.response.body", "body": chunk, "more_body": True})
            await send({"type": "http.response.body", "body": b""})
        finally:
            file.close()

    return with_static
