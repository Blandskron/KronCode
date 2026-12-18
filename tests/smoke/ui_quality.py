"""Recorrer todas las pantallas de KronCode con Playwright y axe sobre datos de ejemplo.

    python tests/smoke/ui_quality.py --modules RUTA/node_modules [--shots CARPETA] [--channel chrome]

Playwright y axe son herramientas de desarrollo (ADR-0012): no se instalan con
KronCode ni entran en el bundle. `--modules` indica dónde están instaladas.
"""

import argparse
import json
import os
import subprocess
import sys
from pathlib import Path
from secrets import token_hex
from tempfile import TemporaryDirectory

from local_asgi import ROOT, wait_for_url


SEED = r'''
import json, os
from pathlib import Path
from django.contrib.auth import get_user_model
from apps.agents.models import AgentSession, AgentStep, AgentPlan
from apps.audit.models import AuditEvent
from apps.chat.models import ChatMessage, ChatThread
from apps.models_registry import manager
from apps.models_registry.models import LocalModel, ProviderConfig
from apps.models_registry.tests.test_gguf_inspector import base, gguf
from apps.projects.models import Workspace
from apps.runtime.models import DownloadTask

data = Path(os.environ["KRONCODE_DATA_DIR"])
password = os.environ["KRON_SMOKE_PASSWORD"]
User = get_user_model()
User.objects.create_user(username="cuenta-nueva", password=password)
user = User.objects.create_user(username="dev-local", password=password)

folder = data / "kron-demo"
(folder / "src" / "services").mkdir(parents=True)
(folder / "docs").mkdir()
(folder / "README.md").write_text("# Demo\n\ndef total no es código.\n", encoding="utf-8")
(folder / "src" / "orders.py").write_text("def total(items):\n    return sum(items)\n", encoding="utf-8")
workspace = Workspace.objects.create(user=user, name="kron-demo", root_path=str(folder))
linked = ChatThread.objects.create(user=user, workspace=workspace, title="Contexto del proyecto")

editor_files = data / "editor"
(editor_files / "web" / "pages").mkdir(parents=True)
(editor_files / "build").mkdir()
for name, content in {
    "app.py": b"import os\n\n\ndef total(items):\n    # Suma\n    return sum(items)\n", "datos.json": b'{"activo": true}\n', "main.js": b"const total = 1;\n",
    "tipos.ts": b"interface Pedido { id: number }\nconst p: Pedido = { id: 1 };\n", "web/estilo.css": b".a { color: red; }\n",
    "web/index.html": b"<h1>Hola</h1>\n", "web/pages/app.py": b"x = 1\n", "windows.txt": b"uno\r\ndos\r\n",
    "antiguo.txt": "año\n".encode("cp1252"), "mezcla.txt": b"a\r\nb\nc\n", "imagen.bin": b"\x89PNG\x00\x00", ".env": b"CLAVE=ejemplo\n",
    ".gitignore": b"*.log\nbuild/\n", "registro.log": b"ignorado\n", "build/salida.js": b"ignorado\n",
}.items():
    (editor_files / name).write_bytes(content)
editor = Workspace.objects.create(user=user, name="editor", root_path=str(editor_files))
open_panels = Workspace.objects.create(
    user=user, name="servicio-con-un-nombre-largo-para-probar-el-recorte", root_path=str(folder / "src"), local_only=False,
    layout={"panel_open": True, "view": "audit"},
)

ANSWER = """Puedes reducirlo a una **función pura**. Cambia `total` para que ignore los valores nulos:

```python
from decimal import Decimal

def total(items: list[Decimal | None]) -> Decimal:
    \"\"\"Suma los importes válidos.\"\"\"
    return sum((item for item in items if item is not None), Decimal(0))
```

1. Evita el error con importes vacíos.
2. Conserva la precisión decimal.

| Caso | Antes | Después |
|---|---|---|
| Lista vacía | `0` | `Decimal(0)` |
| Con `None` | error | suma parcial |

> Añade una prueba para el caso con `None`.
"""
thread = ChatThread.objects.create(user=user, title="Refactor del cálculo de totales", system_prompt="Responde en español y con código breve.")
ChatMessage.objects.create(thread=thread, role="user", content="¿Cómo evito que `total` falle cuando un importe es nulo?")
ChatMessage.objects.create(thread=thread, role="assistant", content=ANSWER, model_name="qwen2.5-coder", prompt_tokens=212, completion_tokens=148, tokens_per_sec=31.4, ttft_ms=420)
ChatMessage.objects.create(thread=thread, role="user", content="Gracias. Añade la prueba.")
empty = ChatThread.objects.create(user=user, title="Nuevo Chat")
for index in range(1, 13):
    other = ChatThread.objects.create(user=user, title=f"Revisión del módulo de facturación número {index}")
    ChatMessage.objects.create(thread=other, role="user", content="Hola")

def session(status, task, iterations, phase="explorar"):
    return AgentSession.objects.create(user=user, workspace=workspace, task_description=task, status=status, iterations=iterations, phase=phase)

DIFF = "--- a/src/orders.py\n+++ b/src/orders.py\n@@ -1,2 +1,2 @@\n def total(items):\n-    return sum(items)\n+    return sum(i for i in items if i is not None)\n"
waiting = session("waiting_approval", "Haz que total() ignore los importes nulos y añade una prueba.", 3, "ejecutar")
AgentStep.objects.create(session=waiting, phase="explorar", thought="Reviso la función antes de proponer el cambio.", tool_name="read_file", tool_args={"path": "src/orders.py"}, tool_result="def total(items):\n    return sum(items)\n")
AgentStep.objects.create(session=waiting, phase="ejecutar", status="rejected", rejection_feedback="Conserva la firma de la función.", thought="Propongo reescribir total().", tool_name="apply_patch", tool_args={"filepath": "src/orders.py"}, tool_result=DIFF, is_approved=False)
from apps.tools.registry import registry as tool_registry
proposal = {"filepath": "src/orders.py", "hunks": [{"start_line": 2, "old": "    return sum(items)", "new": "    return sum(i for i in items if i is not None)"}]}
preview, digest = tool_registry.execute_tool("apply_patch", proposal, workspace=workspace, user=user, session=waiting, preview=True)
proposal = {**tool_registry.prepare_args("apply_patch", proposal), "_expected_digest": digest}
AgentStep.objects.create(session=waiting, phase="ejecutar", status="proposed", thought="Propongo filtrar los valores nulos.", tool_name="apply_patch", tool_args=proposal, tool_result=preview, is_approved=False)
planned = AgentSession.objects.create(user=user, workspace=workspace, mode="plan", task_description="Separa el cálculo de impuestos de total().", status="completed", iterations=2, phase="presentar")
AgentStep.objects.create(session=planned, phase="explorar", thought="Leo src/orders.py.", tool_name="read_file", tool_args={"filepath": "src/orders.py"}, tool_result="def total(items):\n    return sum(items)\n")
AgentPlan.objects.create(session=planned, objective="Separar el cálculo de impuestos", steps=["Extraer tax() de total()", "Añadir una prueba de tax()", "Ejecutar las pruebas"])
limited = session("paused_budget", "Migra las pruebas a pytest.", 6, "validar")
AgentSession.objects.filter(pk=limited.pk).update(pause_reason="tokens", tokens_used=201_250, cost_usd=0.0412, active_ms=95_000)
AgentStep.objects.create(session=limited, phase="validar", thought="La siguiente llamada al modelo superaría el presupuesto de tokens.", error_code="limit_tokens")
paused = session("paused_recoverable", "Renombra el módulo de pagos.", 2, "ejecutar")
AgentStep.objects.create(session=paused, phase="ejecutar", status="failed", error_code="interrupted", tool_name="run_tests", tool_args={}, tool_result="KronCode se cerró durante la acción. Comprueba su efecto antes de repetirla.")
running = session("running", "Documenta los módulos de src/services.", 1)
failed = session("failed", "Actualiza las dependencias obsoletas.", 10)
AgentStep.objects.create(session=failed, thought="Se agotó el presupuesto de iteraciones.")
completed = session("completed", "Ordena los imports de src.", 4)
AgentStep.objects.create(session=completed, thought="Listo: los imports quedaron ordenados.")
for index in range(32):
    AuditEvent.objects.create(user=user, action=["login", "agent_action", "inference", "system"][index % 4], description=f"Evento de ejemplo {index}: lectura de src/orders.py")

shared = data / "lm-studio"
shared.mkdir()
sizes = {"qwen2.5-coder-7b-instruct-q4_k_m": 4_683_000_000, "un-modelo-con-un-nombre-largo-para-probar-el-recorte-en-la-lista": 1_900_000_000, "demasiado-grande": 90_000_000_000, "borrado": 2_000_000_000}
for name in sizes:
    (shared / f"{name}.gguf").write_bytes(gguf(base()))
manager.link(user, shared)
for item in LocalModel.objects.all():
    item.name = Path(item.file_path).stem
    item.file_size = sizes[item.name]
    item.save()
model = LocalModel.objects.get(name__startswith="qwen")
model.last_benchmark = {"tokens_per_second": 11.4, "ttft_ms": 840.2, "n_ctx": 8192, "measured_at": "2026-12-01T10:00:00+00:00"}
model.save()
manager.assign(user, "agent", model)
(shared / "borrado.gguf").unlink()
remote = ProviderConfig.objects.create(user=user, kind="openai", name="OpenAI del equipo", keyring_ref="ejemplo-sin-clave", key_hint="sk-…9f2c")
ProviderConfig.objects.create(user=user, kind="ollama", name="Ollama", is_enabled=False)
manager.assign_served(user, "fast", remote, "gpt-ejemplo", input_price=1.5, output_price=6)
for name, status, done, error in (("Qwen/Qwen2.5-Coder-7B-Instruct-GGUF/qwen2.5-coder-7b-instruct-q5_k_m.gguf", "paused", 2_100_000_000, ""), ("otro/modelo.gguf", "failed", 10, "El archivo descargado no coincide con el original. Vuelve a intentarlo.")):
    DownloadTask.objects.create(user=user, url="https://huggingface.co/ejemplo", file_name=name, sha256="a" * 64, status=status, total_bytes=5_440_000_000, downloaded_bytes=done, error_message=error)
print("SEED=" + json.dumps({
    "contextThread": linked.pk,
    "editor": editor.pk, "editorFolder": str(editor_files), "workspace": workspace.pk, "openPanels": open_panels.pk, "thread": thread.pk, "emptyThread": empty.pk,
    "waiting": waiting.pk, "running": running.pk, "paused": paused.pk, "limited": limited.pk, "planned": planned.pk, "failed": failed.pk, "completed": completed.pk,
    "model": model.pk, "provider": remote.pk,
}))
'''


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--modules", required=True, type=Path, help="Carpeta node_modules con playwright y @axe-core/playwright.")
    parser.add_argument("--shots", type=Path, help="Guardar las capturas en esta carpeta.")
    parser.add_argument("--report", type=Path, help="Guardar el resultado en este archivo JSON.")
    parser.add_argument("--channel", default="chrome", help="Navegador instalado: chrome, msedge o chromium.")
    parser.add_argument("--lighthouse", action="store_true", help="Ejecutar también Lighthouse.")
    parser.add_argument("--only", help="Revisar sólo las pantallas cuyo nombre empieza así; omite flujos y Lighthouse. `flujos` o `flujos:TEXTO` ejecuta los flujos.")
    options = parser.parse_args()
    with TemporaryDirectory(prefix="kroncode-ui-", ignore_cleanup_errors=True) as directory:
        data = Path(directory)
        env = {
            **os.environ, "KRONCODE_DATA_DIR": str(data), "DJANGO_DEBUG": "False", "DJANGO_SECRET_KEY": "",
            "DJANGO_ALLOWED_HOSTS": "127.0.0.1", "INFERENCE_BACKEND": "mock", "KRONCODE_DESIGN_CATALOG": "1", "PYTHONIOENCODING": "utf-8",
            "PYTHONUTF8": "1", "KRON_SMOKE_PASSWORD": token_hex(16),
        }
        for args in (["prepare_local_data"], ["migrate", "--noinput", "--verbosity", "0"],
                     ["collectstatic", "--noinput", "--verbosity", "0"]):
            subprocess.run([sys.executable, "manage.py", *args], cwd=ROOT, env=env, check=True)
        seed = subprocess.run(
            [sys.executable, "manage.py", "shell", "--verbosity", "0"], cwd=ROOT, env=env, check=True,
            input=f"exec({SEED!r})\n", capture_output=True, text=True, encoding="utf-8",
        )
        line = next((item for item in seed.stdout.splitlines() if "SEED=" in item), None)
        if line is None:
            raise RuntimeError(seed.stdout + seed.stderr)
        config = {
            "ids": json.loads(line.partition("SEED=")[2]), "channel": options.channel,
            "modules": str(options.modules.resolve()), "lighthouse": options.lighthouse,
            "only": options.only,
            "shots": str(options.shots.resolve()) if options.shots else None,
            "report": str(options.report.resolve()) if options.report else None,
        }
        log = data / "uvicorn.log"
        with log.open("w", encoding="utf-8") as output:
            process = subprocess.Popen([
                sys.executable, "-m", "uvicorn", "config.asgi:application", "--host", "127.0.0.1", "--port", "0",
                "--no-proxy-headers",
            ], cwd=ROOT, env=env, stdout=output, stderr=subprocess.STDOUT)
            try:
                config["origin"] = wait_for_url(process, log)
                result = subprocess.run(
                    ["node", "tests/browser/ui-quality.mjs"], cwd=ROOT,
                    env={**env, "KRON_UI_CONFIG": json.dumps(config)}, timeout=1800,
                )
            finally:
                process.terminate()
                try:
                    process.wait(timeout=10)
                except subprocess.TimeoutExpired:
                    process.kill()
                    process.wait()
    return result.returncode


if __name__ == "__main__":
    sys.exit(main())
