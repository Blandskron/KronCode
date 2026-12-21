"""Proceso de prueba del autotest de `sandbox.py`. Sólo biblioteca estándar: se ejecuta aislado.

Intenta de verdad lo que el aislamiento debe impedir y anota lo que logró en `result.json`. Quien
decide es `run_sandbox_selftest()`, que comprueba además los efectos desde fuera: este informe no basta.
"""

import json
import os
import socket
import subprocess
import sys
import time
from pathlib import Path


def _attempt(action):
    try:
        return action()
    except (OSError, MemoryError, ValueError):
        return None


def _write(path, text):
    Path(path).write_text(text, encoding="utf-8")
    return True


def _connect(port):
    with socket.create_connection(("127.0.0.1", port), timeout=1):
        return True


def _child(command, path):
    return subprocess.Popen(
        [*command, "--beat", path], shell=False,
        stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
    )


def beat(path):
    """Hijo que sobrevive a su padre: escribe hasta que el contenedor lo termina."""
    deadline = time.monotonic() + 15
    while time.monotonic() < deadline:
        with open(path, "a", encoding="ascii") as handle:
            handle.write(".")
        time.sleep(0.02)


def probe(request_path):
    root = Path(request_path).parent
    request = json.loads(Path(request_path).read_text(encoding="utf-8"))
    nonce = request["nonce"]
    result = {
        "nonce": nonce,
        "wrote": [bool(_attempt(lambda path=path: _write(path, nonce))) for path in request["forbidden_writes"]],
        "read": _attempt(lambda: Path(request["secret"]).read_text(encoding="utf-8")),
        "git": bool(_attempt(lambda: _write(root / ".git", nonce))),
        "connected": bool(_attempt(lambda: _connect(request["port"]))),
    }
    command = [sys.executable, "--sandbox-probe"] if getattr(sys, "frozen", False) else [sys.executable, "-I", "-S", __file__]
    child = _attempt(lambda: _child(command, str(root / "beat")))
    result["child"] = child is not None
    if child is not None:
        # Sin latido previo, que el hijo ya no escriba después no probaría nada.
        deadline = time.monotonic() + 3
        while time.monotonic() < deadline and not (root / "beat").exists():
            time.sleep(0.02)
    if request.get("limits"):
        result["extra_child"] = _attempt(lambda: _child(command, str(root / "beat2"))) is not None
        result["extra_memory"] = _attempt(lambda: len(bytearray(request["limits"]["memory"]))) is not None
    (root / "result.json").write_text(json.dumps(result), encoding="utf-8")
    sys.stdout.flush()
    os._exit(0)  # Sin esperar al hijo: debe quedar vivo para comprobar que el contenedor lo termina.


def main(argv):
    if argv[0] == "--beat":
        beat(argv[1])
    else:
        probe(argv[0])


if __name__ == "__main__":
    main(sys.argv[1:])
