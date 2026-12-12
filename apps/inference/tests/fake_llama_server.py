"""Imitación mínima de `llama-server` para probar el proceso, la red y la cancelación."""

import argparse
import json
import os
import sys
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path


parser = argparse.ArgumentParser()
parser.add_argument("--host")
parser.add_argument("--port", type=int)
parser.add_argument("--model", type=Path)
parser.add_argument("--n-gpu-layers", type=int)
# Gráficas que dice tener este servidor de prueba.
parser.add_argument("--fake-devices", default="")
parser.add_argument("--list-devices", action="store_true")
ARGS, _ = parser.parse_known_args()
if ARGS.list_devices:
    print("Available devices:")
    for name in filter(None, ARGS.fake_devices.split(",")):
        print(f"  {name}: Tarjeta de prueba (8192 MiB, 7900 MiB free)")
    sys.exit()
KEY = os.environ["LLAMA_API_KEY"]
assert KEY not in sys.argv


def note(text):
    with (ARGS.model.parent / "eventos.txt").open("a", encoding="utf-8") as log:
        log.write(text + "\n")


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *_):
        pass

    def reply(self, value, status=200):
        body = json.dumps(value).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def authorized(self):
        if self.headers["Authorization"] == f"Bearer {KEY}":
            return True
        self.reply({"error": {"message": "Invalid API Key", "code": 401}}, 401)
        return False

    def do_GET(self):
        if self.path == "/health":
            self.reply({"status": "ok"})
        elif self.authorized():
            self.reply({
                "default_generation_settings": {"n_ctx": 2048}, "modalities": {"vision": False},
                "chat_template": "{% if tools %}{% endif %}",
            })

    def do_POST(self):
        data = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        if not self.authorized():
            return
        if self.path == "/tokenize":
            self.reply({"tokens": list(range(len(data["content"].split())))})
        elif self.path == "/v1/embeddings":
            self.reply({"data": [{"index": i, "embedding": [1, i]} for i, _ in enumerate(data["input"])]})
        else:
            self.complete(data["messages"][-1]["content"])

    def send(self, value):
        self.wfile.write(f"data: {json.dumps(value)}\n\n".encode())
        self.wfile.flush()

    def complete(self, prompt):
        if prompt == "prefill":
            # Aún no hay cabeceras: la única señal de cancelación es el cierre del socket.
            self.connection.settimeout(20)
            try:
                note("cancelado" if self.connection.recv(1) == b"" else "datos")
            except OSError as error:
                note("cancelado" if isinstance(error, ConnectionError) else "agotado")
            return
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.end_headers()
        self.send({"choices": [{"delta": {"content": "Hola"}}]})
        if prompt == "morir":
            os._exit(3)
        while prompt == "infinito":
            try:
                self.send({"choices": [{"delta": {"content": "."}}]})
            except OSError:
                note("cancelado")
                return
            time.sleep(0.02)
        self.send({"choices": [{"delta": {}, "finish_reason": "stop"}],
                   "timings": {"prompt_n": 5, "predicted_n": 2, "predicted_per_second": 42.5}})
        self.wfile.write(b"data: [DONE]\n\n")


if "oom" in ARGS.model.name:
    sys.exit("ggml_backend: failed to allocate buffer")
(ARGS.model.parent / "argumentos.json").write_text(json.dumps(sys.argv[1:]), encoding="utf-8")
if "gpu-rota" in ARGS.model.name and ARGS.n_gpu_layers:
    note("gráfica")
    sys.exit("ggml_vulkan: Device memory allocation failed: out of memory")
note("cargado")
ThreadingHTTPServer((ARGS.host, ARGS.port), Handler).serve_forever()
