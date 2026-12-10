# Roadmap Maestro de Ingeniería — KronCode

> **Eslogan:** *Your Code. Your Models. Your Agents.*
> **Estado del Documento:** **FUENTE ÚNICA DE VERDAD (*Single Source of Truth*)** para Desarrolladores Humanos y Agentes Autónomos
> **Fecha de consolidación:** 2026-12-10
> **Etapa Actual:** **Etapa 0 — Discovery & Architecture (`Terminado`)** → **Siguiente Etapa Activa: Etapa 1 — KronCode Foundation (`Por hacer`)**
> **Primera Tarea Ejecutable:** **`KC-01-T01`** (*Eliminar `shell=True` e implementar `CanonicalPathGuard` anti-symlinks*, ver [`phases/phase_01_foundation.md`](phases/phase_01_foundation.md))
> **Registro histórico conservado:** El roadmap inicial de Blandskron AI v1.0 (Ciclos 0–11) se conserva intacto en [`legacy_roadmap_v1.md`](legacy_roadmap_v1.md). *(Nota para sistemas de archivos insensibles a mayúsculas como NTFS/APFS: `docs/roadmap/ROADMAP.md` y `docs/roadmap/roadmap.md` resuelven a este mismo archivo maestro).*

---

## 1. Protocolo de Operación *Agents-First* (Cómo Usar Este Roadmap)

Cualquier agente autónomo o desarrollador humano que inicie una sesión en este repositorio **DEBE** seguir este protocolo sin depender de conversaciones previas:

1. **Ubicar el estado vivo:** Consultar la tabla de la **Sección 2 (Mapa de las 14 Etapas)** y [`backlog.md`](backlog.md) para identificar las tareas en estado `Por hacer` cuyas dependencias estén en `Terminado`.
2. **Leer la especificación completa de la tarea:** Abrir el archivo correspondiente en [`docs/roadmap/phases/`](phases/) donde cada tarea define sus **18 atributos obligatorios** (objetivo, archivos afectados, riesgos, seguridad, criterios de aceptación, pruebas y evidencias esperadas).
3. **Respetar el flujo BLANDSKRON:**
   - Transicionar la tarea seleccionada: **`Por hacer` → `En progreso`**.
   - Ninguna tarea de talla **`XXL (13 SP)`** puede ejecutarse directamente: este roadmap ya entrega todas las tareas descompuestas en tallas **`XS (1)`, `S (2)`, `M (3)`, `L (5)` o `XL (8)`**.
   - Al completar código + pruebas + actualización de `docs/generated/asset-catalog.json`, pasar a **`Presentar`** adjuntando evidencias reproducibles.
   - Solo cuando se verifiquen todos los criterios de aceptación y Quality Gates (`docs/quality/quality_gates.md`), marcar como **`Terminado`** en el archivo de fase y en [`backlog.md`](backlog.md).
4. **Ejecución en Paralelo entre Agentes:** Consultar [`dependency_graph.md`](dependency_graph.md) para asignar pistas paralelas (*Parallel Tracks*) que no toquen los mismos archivos.

---

## 2. Resumen Ejecutivo de las 14 Etapas Incrementales

El orden de las etapas se ha ajustado tras los hallazgos de la auditoría del repositorio (colocando la remediación de vulnerabilidades activas `shell=True`, Symlinks y XSS al inicio mismo de la **Etapa 1** antes de empaquetar en escritorio o ampliar capacidades agénticas):

| Etapa | Nombre | Hito de Versión Asociado | Entregable Funcional Verificable al Cerrar la Etapa | Tareas | Story Points | Estado |
|---|---|---|---|:---:|---:|---|
| **Etapa 0** | **Discovery & Architecture** | Baseline Plan | Auditoría 100 % verificada, benchmark 15 herramientas, threat model 20 vectores, arquitectura objetivo, 6 nuevos ADRs y roadmap ejecutable. | 4 | 16 | **Terminado** |
| **Etapa 1** | **KronCode Foundation** | `v0.2.0-proto` (Prototipo Técnico) | Remediación RCE (`shell=False`), guardián anti-symlinks, `DOMPurify` + assets offline, Django 5.2 LTS, SQLite WAL, `platformdirs`, rebranding a KronCode y vista de auditoría. | 8 | 31 | **Por hacer** *(Siguiente)* |
| **Etapa 2** | **Desktop Foundation** | `v0.3.0-alpha.1` | `Desktop Launcher` Python, ventana nativa `pywebview`, `Uvicorn` loopback dinámico, `keyring`, supervisión sin huérfanos (Job Objects/PGID) y primer build `PyInstaller --onedir` + instaladores iniciales. | 7 | 29 | Por hacer |
| **Etapa 3** | **Universal Inference Engine** | `v0.3.0-alpha.2` | `InferenceGateway` BYOM/BYOK/BYOE: `llama-server` supervisado, `llama-cpp-python`, Ollama, LM Studio, OpenAI, Anthropic, Gemini, Groq, DeepSeek, OpenRouter, Azure, Custom (`httpx`), métricas SSE, tool-calling adaptativo y cancelación real. | 6 | 34 | Por hacer |
| **Etapa 4** | **Model & Hardware Manager** | `v0.4.0-alpha.3` | Inspector binario GGUF (anti-SSTI Jinja + multi-shard), buscador/descargador Hugging Face pausable con SHA-256, `HardwareManager` (CPU/CUDA/ROCm/Vulkan/Metal), auto-tuning anti-OOM con fallback a CPU, hot-swap y micro-benchmark. | 6 | 31 | Por hacer |
| **Etapa 5** | **Development Workspace (IDE)** | **`v0.5.0-mvp`** | Layout IDE multipanel redimensionable con **Monaco Editor** offline multipestaña, visor Diff, terminal interactiva **xterm.js** (ConPTY/PTY), paleta de comandos, búsqueda global rápida y Panel de Problemas. | 7 | 39 | Por hacer |
| **Etapa 6** | **Context Intelligence** | `v0.6.0-beta.1` | `Context Engine` incremental: `pathspec` (`.gitignore` + `Privacy Guard`), AST **Tree-sitter** (*Repo-Map* + símbolos + grafo de imports), SQLite `FTS5`, `sqlite-vec` opcional, `watchdog` y empaquetador por presupuesto real de `n_ctx` + *Context Inspector*. | 6 | 31 | Por hacer |
| **Etapa 7** | **Secure Agentic Core** | `v0.7.0-beta.2` | `PermissionEngine` determinista, 4 modos (`Ask`, `Plan`, `Agent`, `Autonomous`), bucle asíncrono de 7 fases en worker, presupuestos (tokens/iteraciones/USD), `CheckpointManager` no destructivo, aprobaciones/rechazos por paso y sandboxing honesto por SO. | 7 | 42 | Por hacer |
| **Etapa 8** | **Git & Change Management** | `v0.8.0-beta.3` | `GitManager` seguro (`shell=False`) + Panel Git completo (estado, staging selectivo, ramas, historial, diffs en Monaco, revisión de cambios del agente, resolución asistida de conflictos y soporte opcional GitFlow/BLANDSKRON). | 5 | 21 | Por hacer |
| **Etapa 9** | **Skills & MCP** | `v0.9.0-beta.4` | `SkillsManager` jerárquico (`AGENTS.md`, `SKILL.md`, `CLAUDE.md`, `GEMINI.md`, paquetes `KronForge`) con *Workspace Trust*, UI CRUD de skills y cliente **MCP** (`stdio` aislado y `HTTP/SSE`) gobernado por `PermissionEngine`. | 5 | 26 | Por hacer |
| **Etapa 10** | **Multi-Agent Intelligence** | `v0.9.5-rc.1` | 10 roles especializados (`Orchestrator`, `Architect`, `Planner`, `Developer`, `Reviewer`, `Security`, `QA`, `DevOps`, `UX/UI`, `Documentation`), handoffs estructurados, bloqueo de colisiones y degradación limpia a 1 modelo local. | 4 | 21 | Por hacer |
| **Etapa 11** | **Advanced Developer Experience** | `v0.9.8-rc.2` | Puente **LSP** (diagnósticos en vivo, autocompletado semántico, ir a definición), puente inicial **DAP** (`debugpy`), asistencia inline en Monaco y pulido de accesibilidad WCAG AA. | 5 | 26 | Por hacer |
| **Etapa 12** | **Production Readiness** | **`v1.0.0` (Estable)** | Endurecimiento final y pentest interno, matriz CI/CD completa GitHub Actions (`.exe`, `.AppImage`, `.deb`, `.dmg`), firma/notarización, SBOM CycloneDX, `Update Manager` verificado, pruebas clean-install/upgrade/offline y documentación v1.0. | 7 | 32 | Por hacer |
| **Etapa 13** | **Ecosystem Evolution** | `v1.1.0+` | Exposición opcional de KronCode como Servidor MCP, puertos/adaptadores desacoplados para `Agnara`, `KronForge`, `KronShield`, `KronDocs`, `KronPlan`, `KronLearn` y backend experimental Intel SYCL. | 4 | 18 | Por hacer |
| **TOTAL** | **Plan Maestro KronCode** | **`v0.2` → `v1.1+`** | **Evolución completa de Blandskron AI hacia KronCode** | **81** | **397** | **1 Etapa Terminada / 13 Planificadas** |

---

## 3. Escala de Estimación Fibonacci y Reglas de Descomposición

| Talla | Story Points (SP) | Alcance Técnico de Referencia | Regla de Ejecución |
|:---:|---:|---|---|
| **XS** | `1` | Ajuste focalizado de configuración, esquema menor o corrección puntual con test. | Ejecución directa. |
| **S** | `2` | Endpoint, comando o componente pequeño bien acotado (1–3 archivos + tests). | Ejecución directa. |
| **M** | `3` | Servicio de dominio completo o vista interactiva mediana con pruebas de integración. | Ejecución directa. |
| **L** | `5` | Subsistema transversal (ej. parser binario GGUF, adaptador HTTP con streaming y tests de contrato). | Ejecución directa siguiendo plan. |
| **XL** | `8` | Integración mayor (ej. integración Monaco Editor multipestaña o máquina de estados del orquestador). | Máxima talla ejecutable directamente. |
| **XXL** | `13` | Épica demasiado grande para un solo ciclo seguro. | **Prohibido ejecutar sin descomponer previamente** (0 tareas `XXL` sin descomponer en el backlog activo). |

---

## 4. Matriz Integral de Riesgos de Ingeniería y Mitigaciones

| ID Riesgo | Categoría | Descripción del Riesgo | Probabilidad | Impacto | Mitigación Técnica Planificada | Tareas que lo Mitigan |
|---|---|---|:---:|:---:|---|---|
| **RSK-01** | Seguridad | Inyección de comandos o escape del workspace por prompt injection en repositorios de terceros. | Alta | Crítico | Eliminar `shell=True`, `CanonicalPathGuard` anti-symlinks, `PermissionEngine` en código y *Workspace Trust*. | `KC-01-T01`, `KC-07-T01`, `KC-09-T02` |
| **RSK-02** | Empaquetado | Fallos de carga de DLLs GPU o bloat > 400 MB al congelar con PyInstaller en máquinas heterogéneas. | Alta | Alto | Usar `PyInstaller --onedir`, descartar `LiteLLM`/`daphne` y ejecutar GGUF vía subproceso `llama-server` con packs modulares CPU/Vulkan/CUDA/Metal. | `KC-02-T05`, `KC-03-T02`, `KC-04-T04` |
| **RSK-03** | Estabilidad Host | Congelamiento del sistema operativo (*OOM / swap thrashing*) al cargar un modelo GGUF mayor que la RAM/VRAM libre. | Media | Crítico | Cálculo preventivo de huella (`GGUF + KV Cache + Buffers`) en `HardwareManager`, bloqueo preventivo y fallback automático a CPU. | `KC-04-T03`, `KC-04-T04` |
| **RSK-04** | Procesos | Procesos `llama-server`, shells PTY o servidores MCP huérfanos consumiendo GBs de RAM tras cerrar la ventana. | Media | Alto | Windows Job Objects (`KILL_ON_JOB_CLOSE`), grupos de procesos POSIX (`killpg` / `PDEATHSIG`) y test automatizado de cierre forzado. | `KC-02-T03`, `KC-12-T03` |
| **RSK-05** | Concurrencia BD | Errores `sqlite3.OperationalError: database is locked` cuando Uvicorn, el indexador y el agente escriben simultáneamente. | Media | Alto | Activar `PRAGMA journal_mode=WAL` + `busy_timeout=5000` y aislar el índice pesado (`FTS5`/`Vec`) en un SQLite separado por workspace en `user_cache_dir`. | `KC-01-T04`, `KC-06-T02` |
| **RSK-06** | Calidad IA Local | Modelos GGUF pequeños (3B–8B) fallan al generar JSON válido de Tool Calling o desbordan ventanas cortas. | Alta | Medio | Estrategia de 3 niveles (Tools nativos → Gramática GBNF/`json_schema` → Extractor tolerante con autorreparación Pydantic) y *Repo-Map* compacto Tree-sitter. | `KC-03-T05`, `KC-06-T04` |
| **RSK-07** | Integridad Código | El agente sobrescribe o borra cambios locales previos no confirmados (*unstaged*) del desarrollador humano. | Media | Crítico | `CheckpointManager` con blobs/índice Git sombra por archivo antes de cada edición + `git worktree` en `Autonomous Mode` + detección de pestañas sucias en Monaco. | `KC-07-T03`, `KC-08-T04` |
| **RSK-08** | Multiplataforma | Diferencias en WebKitGTK en distros Linux variadas o bloqueos de Gatekeeper/SmartScreen en macOS/Windows. | Media | Medio | `.deb` con dependencias GTK del sistema + `AppImage` probado en matriz Ubuntu/Fedora; pipeline de firma digital y notarización Apple en Etapa 12. | `KC-02-T06`, `KC-12-T02`, `KC-12-T04` |

---

## 5. Índice de Documentos Detallados de Fases del Roadmap

- [`docs/roadmap/release_plan.md`](release_plan.md) — Estrategia y criterios verificables de transición entre versiones (`Prototipo → Alpha → MVP → Beta → RC → v1.0 Estable → v1.1+`).
- [`docs/roadmap/dependency_graph.md`](dependency_graph.md) — Grafo Mermaid de dependencias técnicas y matriz de paralelización para múltiples agentes.
- [`docs/roadmap/backlog.md`](backlog.md) — Backlog maestro priorizado con las 81 tareas, Story Points, prioridades y estados.
- **Especificaciones ejecutables por etapa (con los 18 campos obligatorios por tarea):**
  - [`phases/phase_00_discovery.md`](phases/phase_00_discovery.md) — Etapa 0: Discovery & Architecture (`Terminado`).
  - [`phases/phase_01_foundation.md`](phases/phase_01_foundation.md) — Etapa 1: KronCode Foundation *(Incluye la primera tarea ejecutable `KC-01-T01`)*.
  - [`phases/phase_02_desktop.md`](phases/phase_02_desktop.md) — Etapa 2: Desktop Foundation.
  - [`phases/phase_03_inference.md`](phases/phase_03_inference.md) — Etapa 3: Universal Inference Engine.
  - [`phases/phase_04_models_hardware.md`](phases/phase_04_models_hardware.md) — Etapa 4: Model & Hardware Manager.
  - [`phases/phase_05_ide_workspace.md`](phases/phase_05_ide_workspace.md) — Etapa 5: Development Workspace (IDE).
  - [`phases/phase_06_context_engine.md`](phases/phase_06_context_engine.md) — Etapa 6: Context Intelligence.
  - [`phases/phase_07_agentic_core.md`](phases/phase_07_agentic_core.md) — Etapa 7: Secure Agentic Core.
  - [`phases/phase_08_git_changes.md`](phases/phase_08_git_changes.md) — Etapa 8: Git & Change Management.
  - [`phases/phase_09_skills_mcp.md`](phases/phase_09_skills_mcp.md) — Etapa 9: Skills & MCP.
  - [`phases/phase_10_multiagent.md`](phases/phase_10_multiagent.md) — Etapa 10: Multi-Agent Intelligence.
  - [`phases/phase_11_advanced_dx.md`](phases/phase_11_advanced_dx.md) — Etapa 11: Advanced Developer Experience.
  - [`phases/phase_12_production.md`](phases/phase_12_production.md) — Etapa 12: Production Readiness.
  - [`phases/phase_13_ecosystem.md`](phases/phase_13_ecosystem.md) — Etapa 13: Ecosystem Evolution.

