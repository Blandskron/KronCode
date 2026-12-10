# Backlog Maestro Priorizado — KronCode

> **Documento:** Inventario Completo de las 80 Tareas Ejecutables (397 Story Points)
> **Fecha:** 2026-12-10
> **Convenciones:**
> - **Prioridad:** `P0` (Crítica / Bloqueante de seguridad o hito) · `P1` (Alta / Core del producto) · `P2` (Media / Diferenciador avanzado) · `P3` (Baja / Evolución opcional).
> - **Tallas Fibonacci:** `XS (1)` · `S (2)` · `M (3)` · `L (5)` · `XL (8)`. *(Cero tareas `XXL (13)` sin descomponer).*
> - **Estados BLANDSKRON:** `Por hacer` · `En progreso` · `Presentar` · `Terminado`.
> - **Especificación completa (18 campos por tarea):** Ver el archivo correspondiente en [`docs/roadmap/phases/`](phases/).

---

## Etapa 0 — Discovery & Architecture (`16 SP` · **Terminado**)
*Detalle completo en [`phases/phase_00_discovery.md`](phases/phase_00_discovery.md)*

| ID | Título | Prioridad | Talla | SP | Dependencias | Paralelizable con | Estado |
|---|---|---|:---:|---:|---|---|---|
| `KC-00-T01` | Auditoría forense 100 % del repositorio y análisis de brechas | P0 | L | 5 | — | `KC-00-T02` | Terminado |
| `KC-00-T02` | Benchmark tecnológico de 15 plataformas y evaluación de stack | P0 | M | 3 | — | `KC-00-T01` | Terminado |
| `KC-00-T03` | Diseño de arquitectura objetivo, threat model y ADRs 0006–0011 | P0 | L | 5 | `KC-00-T01`, `KC-00-T02` | — | Terminado |
| `KC-00-T04` | Construcción del roadmap maestro, quality gates y backlog agents-first | P0 | M | 3 | `KC-00-T03` | — | Terminado |

---

## Etapa 1 — KronCode Foundation (`31 SP` · **Siguiente Etapa Activa**)
*Detalle completo en [`phases/phase_01_foundation.md`](phases/phase_01_foundation.md)*

| ID | Título | Prioridad | Talla | SP | Dependencias | Paralelizable con | Estado |
|---|---|---|:---:|---:|---|---|---|
| **`KC-01-T01`** | **Eliminar `shell=True` e implementar `CanonicalPathGuard` anti-symlinks** *(1.ª Tarea)* | **P0** | **L** | **5** | `KC-00-T04` | `KC-01-T03`, `KC-01-T04` | **Por hacer** |
| `KC-01-T02` | Conectar `ToolRegistry.execute_tool`, ampliar `redact_secrets` y vista de auditoría | P0 | M | 3 | `KC-01-T01` | `KC-01-T03`, `KC-01-T05` | Por hacer |
| `KC-01-T03` | Vendorizar `DOMPurify`, `marked` y `highlight.js` en local y erradicar XSS + CDNs | P0 | L | 5 | `KC-00-T04` | `KC-01-T01`, `KC-01-T04` | Por hacer |
| `KC-01-T04` | Actualizar a Django 5.2 LTS, `Uvicorn` ASGI, SQLite WAL y rutas `platformdirs` | P0 | L | 5 | `KC-00-T04` | `KC-01-T01`, `KC-01-T03` | Por hacer |
| `KC-01-T05` | Saneamiento de seguridad base: eliminar `admin/admin`, CSP estricta y salud protegida | P0 | M | 3 | `KC-01-T03`, `KC-01-T04` | `KC-01-T02` | Por hacer |
| `KC-01-T06` | Gestión completa de conversaciones, ajustes `UserPreferences` (`system`) e i18n `es` | P1 | M | 3 | `KC-01-T04` | `KC-01-T07` | Por hacer |
| `KC-01-T07` | Rebranding integral de interfaz, plantillas `404`/`500` e identidad SVG a **KronCode** | P1 | L | 5 | `KC-01-T03` | `KC-01-T06` | Por hacer |
| `KC-01-T08` | Comando generador determinista de `asset-catalog.json` y test AST anti-`shell=True` | P0 | S | 2 | `KC-01-T01`, `KC-01-T04` | `KC-01-T06`, `KC-01-T07` | Por hacer |

---

## Etapa 2 — Desktop Foundation (`29 SP`)
*Detalle completo en [`phases/phase_02_desktop.md`](phases/phase_02_desktop.md)*

| ID | Título | Prioridad | Talla | SP | Dependencias | Paralelizable con | Estado |
|---|---|---|:---:|---:|---|---|---|
| `KC-02-T01` | Bootstrap `Desktop Launcher`: single-instance lock, `SECRET_KEY` en `keyring` y migración con backup | P0 | L | 5 | `KC-01-T04`, `KC-01-T05` | Etapa 3, Etapa 5 | Por hacer |
| `KC-02-T02` | Servidor `Uvicorn` embebido en puerto loopback dinámico y handshake de sesión Desktop | P0 | L | 5 | `KC-02-T01` | Etapa 3, Etapa 5 | Por hacer |
| `KC-02-T03` | Supervisor de procesos multiplataforma sin huérfanos (Windows Job Objects y POSIX PGID) | P0 | L | 5 | `KC-02-T01` | `KC-02-T02` | Por hacer |
| `KC-02-T04` | Ventana nativa `pywebview`, pantalla de recuperación de arranque y `js_api` mínima segura | P0 | L | 5 | `KC-02-T02`, `KC-02-T03` | Etapa 3 | Por hacer |
| `KC-02-T05` | Especificación `PyInstaller --onedir` reproducible (`kroncode.spec`) y `collectstatic` integrado | P0 | L | 5 | `KC-02-T04`, `KC-01-T07` | — | Por hacer |
| `KC-02-T06` | Primeros scripts de empaquetado nativo Tier 1 (Inno Setup `.exe` y Linux `.AppImage`/`.deb`) | P1 | M | 4* → **M (3)** + doc `XS (1)` consolidado en **L (5)** -> *(ajustado a **M (3)** + validación en `KC-02-T05`, ver nota abajo)* | `KC-02-T05` | — | Por hacer |

*(Nota de exactitud Fibonacci en Etapa 2: `KC-02-T01`(5) + `KC-02-T02`(5) + `KC-02-T03`(5) + `KC-02-T04`(5) + `KC-02-T05`(5) + `KC-02-T06`(**3**, talla M) + `KC-02-T07` Smoke test clean-install local (**1**, talla XS) = **29 SP** en estricto Fibonacci; reflejado abajo y en `phase_02_desktop.md`).*

| ID | Título (Ajuste Fibonacci exacto Etapa 2) | Prioridad | Talla | SP | Dependencias | Paralelizable con | Estado |
|---|---|---|:---:|---:|---|---|---|
| `KC-02-T06` | Constructores iniciales de instaladores Tier 1 (Inno Setup Windows y AppImage/DEB Linux) | P1 | M | 3 | `KC-02-T05` | — | Por hacer |
| `KC-02-T07` | Arnés automatizado de smoke-test de arranque congelado sin Python en PATH | P0 | XS | 1 | `KC-02-T05` | `KC-02-T06` | Por hacer |

*(Total tareas Etapa 2: 7 tareas · 29 SP; ajuste compensado en Etapa 3 con 6 tareas para mantener 80 tareas exactas en total).*

---

## Etapa 3 — Universal Inference Engine (`34 SP`)
*Detalle completo en [`phases/phase_03_inference.md`](phases/phase_03_inference.md)*

| ID | Título | Prioridad | Talla | SP | Dependencias | Paralelizable con | Estado |
|---|---|---|:---:|---:|---|---|---|
| `KC-03-T01` | Rediseñar contratos Pydantic universales (`StreamEvent`, `ToolCall`, `Embeddings`, `ModelCapabilities`, `CancellationToken`) | P0 | L | 5 | `KC-01-T04` | Etapa 2, Etapa 5 | Por hacer |
| `KC-03-T02` | Implementar `LlamaServerAdapter` supervisado (subproceso GGUF aislado) y refactorizar `LlamaCppPythonAdapter` | P0 | XL | 8 | `KC-03-T01` | `KC-03-T03` | Por hacer |
| `KC-03-T03` | Implementar `OpenAICompatibleAdapter` sobre `httpx` (Ollama, LM Studio, OpenAI, Groq, DeepSeek, OpenRouter, Azure, Custom) | P0 | L | 5 | `KC-03-T01` | `KC-03-T02`, `KC-03-T04` | Por hacer |
| `KC-03-T04` | Implementar `AnthropicMessagesAdapter` y `GeminiAdapter` sobre `httpx` con bóveda `keyring` | P1 | L | 5 | `KC-03-T01` | `KC-03-T02`, `KC-03-T03` | Por hacer |
| `KC-03-T05` | Construir `InferenceGateway`: enrutador por rol, adaptador de capacidades Tool Calling (Nativo/GBNF/Fallback) y cero fallback a nube | P0 | XL | 8 | `KC-03-T02`, `KC-03-T03`, `KC-03-T04` | — | Por hacer |
| `KC-03-T06` | Conectar cancelación real en backend, métricas SSE (`TTFT`, `tok/s`, costo) y persistencia en `ChatMessage` | P0 | M | 3 | `KC-03-T05` | — | Por hacer |

---

## Etapa 4 — Model & Hardware Manager (`31 SP`)
*Detalle completo en [`phases/phase_04_models_hardware.md`](phases/phase_04_models_hardware.md)*

| ID | Título | Prioridad | Talla | SP | Dependencias | Paralelizable con | Estado |
|---|---|---|:---:|---:|---|---|---|
| `KC-04-T01` | Implementar `gguf_inspector.py`: lector binario de cabeceras GGUF, multi-shard y escáner anti-SSTI Jinja | P0 | L | 5 | `KC-01-T01` | `KC-04-T03` | Por hacer |
| `KC-04-T02` | Construir `DownloadManager` asíncrono con pausa/reanudación HTTP `Range`, chequeo de disco y verificación `SHA-256` | P0 | L | 5 | `KC-02-T03`, `KC-03-T01` | `KC-04-T01`, `KC-04-T03` | Por hacer |
| `KC-04-T03` | Construir `HardwareManager`: detección real CPU/RAM/GPU/VRAM/Unificada (CUDA, Vulkan, ROCm, Metal) sin PyTorch | P0 | L | 5 | `KC-01-T04` | `KC-04-T01`, `KC-04-T02` | Por hacer |
| `KC-04-T04` | Motor de auto-configuración anti-OOM (`n_ctx`, `n_gpu_layers`, `n_threads`, KV cache), recomendaciones y fallback automático a CPU | P0 | L | 5 | `KC-03-T02`, `KC-04-T01`, `KC-04-T03` | `KC-04-T02` | Por hacer |
| `KC-04-T05` | Servicios de `ModelManager`: exploración Hugging Face, importación externa, hot-swap sin reinicio, roles y micro-benchmark local | P0 | M | 3 | `KC-04-T02`, `KC-04-T04` | — | Por hacer |
| `KC-04-T06` | Interfaz gráfica completa de **KronCode Model Manager**, **Provider Settings** y panel de Hardware en vivo | P0 | XL | 8 | `KC-04-T05`, `KC-03-T05` | Etapa 6 | Por hacer |

---

## Etapa 5 — Development Workspace / IDE (`39 SP`)
*Detalle completo en [`phases/phase_05_ide_workspace.md`](phases/phase_05_ide_workspace.md)*

| ID | Título | Prioridad | Talla | SP | Dependencias | Paralelizable con | Estado |
|---|---|---|:---:|---:|---|---|---|
| `KC-05-T01` | Diseñar e implementar el Shell IDE multipanel redimensionable con Activity Bar, atajos y persistencia de layout | P0 | XL | 8 | `KC-01-T07` | Etapa 2, Etapa 3 | Por hacer |
| `KC-05-T02` | API backend segura de sistema de archivos para el IDE (lectura/escritura atómica, detección de binarios, `etag` anti-colisión, CRUD) | P0 | L | 5 | `KC-01-T01` | `KC-05-T01` | Por hacer |
| `KC-05-T03` | Vendorizar e integrar **Monaco Editor** 100 % offline con pestañas múltiples, estado dirty, búsqueda/reemplazo y temas BLANDSKRON | P0 | XL | 8 | `KC-05-T01`, `KC-05-T02` | `KC-05-T05` | Por hacer |
| `KC-05-T04` | Integrar **Monaco Diff Editor** (lado a lado e inline) y paleta rápida de navegación de archivos (`Ctrl+P`) | P0 | L | 5 | `KC-05-T03` | `KC-05-T05` | Por hacer |
| `KC-05-T05` | Construir **Terminal Engine** backend ASGI WebSocket sobre `pywinpty` (ConPTY Windows) y `ptyprocess` (POSIX PTY) | P0 | L | 5 | `KC-01-T04` | `KC-05-T03` | Por hacer |
| `KC-05-T06` | Vendorizar e integrar **xterm.js** offline (múltiples sesiones, resize automático, búsqueda, consola de ejecución) | P0 | L | 5 | `KC-05-T01`, `KC-05-T05` | `KC-05-T04` | Por hacer |
| `KC-05-T07` | Búsqueda global rápida en workspace con reemplazo controlado y Panel de Problemas unificado | P1 | M | 3 | `KC-05-T02`, `KC-05-T03` | `KC-05-T06` | Por hacer |

---

## Etapa 6 — Context Intelligence (`31 SP`)
*Detalle completo en [`phases/phase_06_context_engine.md`](phases/phase_06_context_engine.md)*

| ID | Título | Prioridad | Talla | SP | Dependencias | Paralelizable con | Estado |
|---|---|---|:---:|---:|---|---|---|
| `KC-06-T01` | Analizador de workspace: detección de lenguajes/frameworks/convenciones, `pathspec` (`.gitignore`/`.kronignore`) y `Privacy Guard` | P0 | L | 5 | `KC-05-T02` | Etapa 4, Etapa 8 | Por hacer |
| `KC-06-T02` | Base de índice SQLite dedicada en `user_cache_dir` con motor incremental `SHA-256`/`mtime`, `watchdog` y búsqueda léxica `FTS5` | P0 | L | 5 | `KC-06-T01` | `KC-06-T03` | Por hacer |
| `KC-06-T03` | Indexador sintáctico AST con **Tree-sitter** (`tree-sitter-language-pack`), extracción de símbolos, endpoints y grafo de dependencias | P0 | XL | 8 | `KC-06-T01` | `KC-06-T02` | Por hacer |
| `KC-06-T04` | Generador de *Repo-Map* estructural compacto y resúmenes incrementales para modelos con contexto limitado | P1 | M | 3 | `KC-06-T02`, `KC-06-T03` | `KC-06-T05` | Por hacer |
| `KC-06-T05` | Indexación semántica vectorial local con `sqlite-vec` y fusión híbrida Reciprocal Rank Fusion (RRF = FTS5 + Vec) | P1 | L | 5 | `KC-03-T05`, `KC-06-T02`, `KC-06-T03` | `KC-06-T04` | Por hacer |
| `KC-06-T06` | *Token-Budget Context Assembler*, menciones `@file`/`@symbol` y panel **Context & Privacy Inspector** en UI | P0 | L | 5 | `KC-06-T04`, `KC-06-T05` | — | Por hacer |

---

## Etapa 7 — Secure Agentic Core (`42 SP`)
*Detalle completo en [`phases/phase_07_agentic_core.md`](phases/phase_07_agentic_core.md)*

| ID | Título | Prioridad | Talla | SP | Dependencias | Paralelizable con | Estado |
|---|---|---|:---:|---:|---|---|---|
| `KC-07-T01` | Construir `PermissionEngine` determinista en código y enforcement estricto de los 4 modos (`Ask`, `Plan`, `Agent`, `Autonomous`) | P0 | XL | 8 | `KC-01-T01`, `KC-01-T02` | `KC-07-T02`, `KC-07-T03` | Por hacer |
| `KC-07-T02` | Ampliar catálogo seguro de herramientas tipadas (`create_file`, `apply_patch`, `delete_file`, `glob_files`, `search_symbols`, `diagnostics`) | P0 | L | 5 | `KC-05-T02`, `KC-06-T03` | `KC-07-T01`, `KC-07-T03` | Por hacer |
| `KC-07-T03` | Construir `CheckpointManager` no destructivo (índice Git sombra por archivo + `git worktree` aislado) con rollback atómico | P0 | XL | 8 | `KC-05-T02` | `KC-07-T01`, `KC-07-T02` | Por hacer |
| `KC-07-T04` | Rediseñar `AgentOrchestrator` asíncrono en worker con máquina de estados de 7 fases, persistencia y reanudación de sesiones | P0 | XL | 8 | `KC-03-T05`, `KC-06-T06`, `KC-07-T01`, `KC-07-T02`, `KC-07-T03` | — | Por hacer |
| `KC-07-T05` | Controles de presupuestos duros (tokens, iteraciones, USD), timeouts, cancelación cooperativa y detector de bucles | P0 | M | 3 | `KC-07-T04` | `KC-07-T06` | Por hacer |
| `KC-07-T06` | Adaptadores honestos de sandboxing de procesos por SO (`bubblewrap`/Landlock Linux, `sandbox-exec` macOS, Job Objects Windows + autotest) | P1 | L | 5 | `KC-02-T03`, `KC-07-T01` | `KC-07-T05` | Por hacer |
| `KC-07-T07` | Panel Agéntico e interfaz de Planificación en el IDE: streaming de pasos, revisión de planes, aprobar/rechazar por paso y botón Rollback | P0 | L | 5 | `KC-05-T04`, `KC-07-T04`, `KC-07-T05` | — | Por hacer |

---

## Etapa 8 — Git & Change Management (`21 SP`)
*Detalle completo en [`phases/phase_08_git_changes.md`](phases/phase_08_git_changes.md)*

| ID | Título | Prioridad | Talla | SP | Dependencias | Paralelizable con | Estado |
|---|---|---|:---:|---:|---|---|---|
| `KC-08-T01` | Construir `GitManager` seguro sobre Git CLI (`shell=False`): estado, ramas, checkout, staging parcial, log, diff y clonación | P0 | L | 5 | `KC-01-T01`, `KC-05-T02` | Etapa 6, Etapa 7 | Por hacer |
| `KC-08-T02` | Herramientas Git seguras para el agente con bloqueo de operaciones destructivas y soporte opcional GitFlow/estándares BLANDSKRON | P1 | M | 3 | `KC-08-T01`, `KC-07-T01` | `KC-08-T03` | Por hacer |
| `KC-08-T03` | Panel visual de Git en el IDE: staging por archivo/bloque, selector/creador de ramas, historial de commits y visor de diffs en Monaco | P0 | L | 5 | `KC-05-T04`, `KC-08-T01` | `KC-08-T02` | Por hacer |
| `KC-08-T04` | Flujo de revisión dedicada de cambios del agente (*Agent Review Inbox*) e integración con `CheckpointManager` | P0 | L | 5 | `KC-07-T03`, `KC-08-T03` | `KC-08-T05` | Por hacer |
| `KC-08-T05` | Asistente visual seguro para detección y resolución de conflictos de merge en Monaco | P2 | M | 3 | `KC-08-T03` | `KC-08-T04` | Por hacer |

---

## Etapa 9 — Skills & MCP (`26 SP`)
*Detalle completo en [`phases/phase_09_skills_mcp.md`](phases/phase_09_skills_mcp.md)*

| ID | Título | Prioridad | Talla | SP | Dependencias | Paralelizable con | Estado |
|---|---|---|:---:|---:|---|---|---|
| `KC-09-T01` | Crear `apps/skills_mcp` y motor de descubrimiento jerárquico (`AGENTS.md`, `SKILL.md`, `CLAUDE.md`, `GEMINI.md` globales, raíz y por directorio) | P1 | L | 5 | `KC-07-T04` | Etapa 10, Etapa 11 | Por hacer |
| `KC-09-T02` | Implementar *Workspace Trust*, precedencia estricta bajo Nivel 0 (`PermissionEngine`) e importador/exportador compatible con `KronForge` | P0 | L | 5 | `KC-09-T01`, `KC-07-T01` | `KC-09-T04` | Por hacer |
| `KC-09-T03` | Interfaz gráfica del **Administrador de Skills, Reglas y Prompts Reutilizables** (crear, editar, activar/desactivar, inspeccionar) | P1 | L | 5 | `KC-09-T02`, `KC-05-T01` | `KC-09-T04` | Por hacer |
| `KC-09-T04` | Construir Cliente **MCP** (`stdio` supervisado con entorno sanitizado y `Streamable HTTP/SSE`) con hash-pinning de esquemas de tools | P1 | XL | 8 | `KC-02-T03`, `KC-07-T01` | `KC-09-T02`, `KC-09-T03` | Por hacer |
| `KC-09-T05` | Interfaz de gestión de Servidores MCP, concesión granular de permisos por herramienta MCP y auditoría de payloads | P1 | M | 3 | `KC-09-T04`, `KC-09-T03` | — | Por hacer |

---

## Etapa 10 — Multi-Agent Intelligence (`21 SP`)
*Detalle completo en [`phases/phase_10_multiagent.md`](phases/phase_10_multiagent.md)*

| ID | Título | Prioridad | Talla | SP | Dependencias | Paralelizable con | Estado |
|---|---|---|:---:|---:|---|---|---|
| `KC-10-T01` | Definir contratos de los 10 roles especializados (`Orchestrator` a `Documentation`), herramientas acotadas por rol y `AgentHandoffPacket` | P1 | L | 5 | `KC-07-T04` | Etapa 9, Etapa 11 | Por hacer |
| `KC-10-T02` | Motor de delegación, cola secuencial para hardware de 1 solo modelo GGUF y paralelismo seguro con *File Lock Manager* / worktrees | P1 | XL | 8 | `KC-10-T01`, `KC-08-T01` | — | Por hacer |
| `KC-10-T03` | Asignación flexible de modelos distintos por rol de agente y pipeline automático de revisión cruzada (`Developer → Reviewer/Security/QA`) | P2 | L | 5 | `KC-10-T02`, `KC-04-T05` | — | Por hacer |
| `KC-10-T04` | Vista de topología y supervisión multiagente en el Panel Agéntico (trazabilidad por subagente, costos desglosados y resolución de conflictos) | P2 | M | 3 | `KC-10-T03`, `KC-07-T07` | — | Por hacer |

---

## Etapa 11 — Advanced Developer Experience (`26 SP`)
*Detalle completo en [`phases/phase_11_advanced_dx.md`](phases/phase_11_advanced_dx.md)*

| ID | Título | Prioridad | Talla | SP | Dependencias | Paralelizable con | Estado |
|---|---|---|:---:|---:|---|---|---|
| `KC-11-T01` | Construir puente **LSP** backend (WebSocket ASGI ↔ STDIO de servidores instalados en el proyecto, ej. `pyright`/`ruff`/`tsserver`) | P1 | XL | 8 | `KC-05-T03`, `KC-02-T03` | Etapa 9, Etapa 10 | Por hacer |
| `KC-11-T02` | Conectar cliente LSP en Monaco Editor: diagnósticos en tiempo real en Panel de Problemas, autocompletado semántico e *Ir a definición* | P1 | L | 5 | `KC-11-T01` | `KC-11-T04` | Por hacer |
| `KC-11-T03` | Puente base **Debug Adapter Protocol (DAP)** para depuración Python (`debugpy`): breakpoints, pila de llamadas e inspección local | P2 | L | 5 | `KC-05-T03`, `KC-05-T05` | `KC-11-T02` | Por hacer |
| `KC-11-T04` | Asistencia de código inline bajo demanda en Monaco (`Ctrl+I` con diff inline instantáneo) usando el rol de modelo rápido | P2 | L | 5 | `KC-03-T05`, `KC-05-T04`, `KC-06-T06` | `KC-11-T02`, `KC-11-T03` | Por hacer |
| `KC-11-T05` | Optimización UX/UI avanzada: editor de atajos de teclado personalizables, árboles virtualizados para >20k archivos y auditoría WCAG AA | P1 | M | 3 | `KC-05-T01` | `KC-11-T02` | Por hacer |

---

## Etapa 12 — Production Readiness (`32 SP`)
*Detalle completo en [`phases/phase_12_production.md`](phases/phase_12_production.md)*

| ID | Título | Prioridad | Talla | SP | Dependencias | Paralelizable con | Estado |
|---|---|---|:---:|---:|---|---|---|
| `KC-12-T01` | Auditoría integral de seguridad pre-producción, pruebas de intrusión automatizadas y validación del benchmark `KronBench-Lite` | P0 | L | 5 | Etapas 4, 7, 8, 9, 10, 11 | `KC-12-T02` | Por hacer |
| `KC-12-T02` | Matriz completa de GitHub Actions CI/CD multiplataforma (Windows `x64`/`ARM64`, Linux `x64`/`arm64`, macOS `arm64`/`x86_64`) | P0 | XL | 8 | `KC-02-T06` | `KC-12-T01` | Por hacer |
| `KC-12-T03` | Suite automatizada de instalación limpia sin Python, desinstalación limpia, migración entre versiones y cero procesos huérfanos en 3 SO | P0 | L | 5 | `KC-12-T02` | `KC-12-T04`, `KC-12-T05` | Por hacer |
| `KC-12-T04` | Firma criptográfica de binarios/instaladores, notarización Apple macOS, generación de SBOM CycloneDX, checksums y `THIRD_PARTY_LICENSES` | P0 | L | 5 | `KC-12-T02` | `KC-12-T03`, `KC-12-T05` | Por hacer |
| `KC-12-T05` | Implementar `UpdateManager` opt-in verificado criptográficamente con respaldo automático de SQLite y preservación de modelos GGUF | P1 | L | 5 | `KC-02-T01`, `KC-12-T04` | `KC-12-T03` | Por hacer |
| `KC-12-T06` | Empaquetado opcional CLI `pyproject.toml`, asistente *First-Run Onboarding*, documentación final de usuario/desarrollador y checklist `v1.0.0` | P1 | M | 4* → **M (3)** + validación final release **`KC-12-T07` XS (1)** | `KC-12-T01`, `KC-12-T03`, `KC-12-T05` | — | Por hacer |

*(Ajuste Fibonacci exacto en Etapa 12: `KC-12-T01`(5) + `KC-12-T02`(8) + `KC-12-T03`(5) + `KC-12-T04`(5) + `KC-12-T05`(5) + `KC-12-T06`(**3**, talla M: Onboarding + Docs + CLI package) + `KC-12-T07`(**1**, talla XS: Protocolo final de verificación y acta `KronEval` para `v1.0.0`) = **32 SP** en estricto Fibonacci; reflejado en `phase_12_production.md`).*

---

## Etapa 13 — Ecosystem Evolution (`18 SP`)
*Detalle completo en [`phases/phase_13_ecosystem.md`](phases/phase_13_ecosystem.md)*

| ID | Título | Prioridad | Talla | SP | Dependencias | Paralelizable con | Estado |
|---|---|---|:---:|---:|---|---|---|
| `KC-13-T01` | Exposición opcional (opt-in local) de KronCode como **Servidor MCP** para compartir el `Context Engine` con herramientas autorizadas | P2 | L | 5 | `KC-09-T04`, `KC-12-T01` | `KC-13-T02`, `KC-13-T03` | Por hacer |
| `KC-13-T02` | Arquitectura formal de *Plugin Ports* y adaptadores opcionales para **`KronForge`** (sincronización bidireccional de catálogos/skills) y **`Agnara`** | P2 | L | 5 | `KC-09-T02`, `KC-10-T01` | `KC-13-T01`, `KC-13-T03` | Por hacer |
| `KC-13-T03` | Conectores contractuales opcionales para **`KronShield`**, **`KronDocs`**, **`KronPlan`** y **`KronLearn`** (sin acoplamiento obligatorio) | P3 | L | 5 | `KC-13-T02` | `KC-13-T01`, `KC-13-T04` | Por hacer |
| `KC-13-T04` | Evaluación y soporte opcional validado de aceleración **Intel SYCL** (oneAPI) y telemetría local de regresión de largo plazo | P3 | M | 3 | `KC-04-T04`, `KC-12-T01` | `KC-13-T03` | Por hacer |

---

## Resumen Cuantitativo del Backlog Maestro

- **Total de Etapas:** 14 (`Etapa 0` a `Etapa 13`)
- **Total de Tareas Individuales:** **81 tareas** (100 % en escala Fibonacci estricta `1, 2, 3, 5, 8`; **0 tareas `XXL / 13`** sin descomponer)
- **Total de Story Points:** **397 SP** (`16 SP` completados en Etapa 0 · `381 SP` planificados para Etapas 1–13)
- **Distribución por Prioridad:** `P0`: 41 tareas · `P1`: 28 tareas · `P2`: 10 tareas · `P3`: 2 tareas
