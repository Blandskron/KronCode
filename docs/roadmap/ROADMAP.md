# Roadmap Maestro de Ingeniería — KronCode

> **Eslogan:** *Your Code. Your Models. Your Agents.*
> **Estado del Documento:** **FUENTE ÚNICA DE VERDAD (*Single Source of Truth*)** para Desarrolladores Humanos y Agentes Autónomos
> **Fecha de consolidación:** 2026-12-12
> **Etapa Actual:** **Etapa 4 — Model & Hardware Manager (`En progreso`)**. Las etapas 0, 1, 2 y 3 están terminadas y ya no aparecen en el roadmap; su resumen está en [`CHANGELOG.md`](../../CHANGELOG.md) y su detalle en el historial de Git.
> **Siguiente tarea ejecutable:** **`KC-04-T06`** (*Interfaz del gestor de modelos*, ver [`phases/phase_04_models_hardware.md`](phases/phase_04_models_hardware.md))

---

## 1. Protocolo de Operación *Agents-First* (Cómo Usar Este Roadmap)

Cualquier agente autónomo o desarrollador humano que inicie una sesión en este repositorio **DEBE** seguir este protocolo sin depender de conversaciones previas:

1. **Ubicar el estado vivo:** Consultar la tabla de la **Sección 2 (Etapas Pendientes)** y [`backlog.md`](backlog.md) para identificar las tareas en estado `Por hacer` cuyas dependencias estén en `Terminado`.
2. **Leer la especificación completa de la tarea:** Abrir el archivo correspondiente en [`docs/roadmap/phases/`](phases/) donde cada tarea define sus **18 atributos obligatorios** (objetivo, archivos afectados, riesgos, seguridad, criterios de aceptación, pruebas y evidencias esperadas).
3. **Respetar el flujo BLANDSKRON:**
   - Transicionar la tarea seleccionada: **`Por hacer` → `En progreso`**.
   - Ninguna tarea de talla **`XXL (13 SP)`** puede ejecutarse directamente: este roadmap ya entrega todas las tareas descompuestas en tallas **`XS (1)`, `S (2)`, `M (3)`, `L (5)` o `XL (8)`**.
   - Al completar código + pruebas + actualización de `docs/generated/asset-catalog.json`, pasar a **`Presentar`** adjuntando evidencias reproducibles.
   - Solo cuando se verifiquen todos los criterios de aceptación y Quality Gates (`docs/quality/quality_gates.md`), marcar como **`Terminado`** en el archivo de fase y en [`backlog.md`](backlog.md).
4. **Ejecución en Paralelo entre Agentes:** Consultar la [sección 5](#5-dependencias-y-trabajo-en-paralelo) para asignar pistas paralelas (*Parallel Tracks*) que no toquen los mismos archivos.

---

## 2. Etapas Pendientes

El [backlog](backlog.md) registra el estado y las dependencias de cada tarea pendiente. El [plan de versiones](release_plan.md) define qué evidencia exige cada hito.

| Etapa | Nombre | Hito de Versión Asociado | Entregable Funcional Verificable al Cerrar la Etapa | Tareas | Story Points | Estado |
|---|---|---|---|:---:|---:|---|
| [**Etapa 4**](phases/phase_04_models_hardware.md) | **Model & Hardware Manager** | `v0.4.0-alpha.3` | Inspector binario GGUF (anti-SSTI Jinja + multi-shard), buscador/descargador Hugging Face pausable con SHA-256, `HardwareManager` (CPU/CUDA/ROCm/Vulkan/Metal), auto-tuning anti-OOM con fallback a CPU, hot-swap y micro-benchmark. | 1 | 8 | En progreso |
| [**Etapa 5**](phases/phase_05_ide_workspace.md) | **Development Workspace (IDE)** | **`v0.5.0-mvp`** | Layout IDE multipanel redimensionable con **Monaco Editor** offline multipestaña, visor Diff, terminal interactiva **xterm.js** (ConPTY/PTY), paleta de comandos, búsqueda global rápida y Panel de Problemas. | 7 | 39 | Por hacer |
| [**Etapa 6**](phases/phase_06_context_engine.md) | **Context Intelligence** | `v0.6.0-beta.1` | `Context Engine` incremental: `pathspec` (`.gitignore` + `Privacy Guard`), AST **Tree-sitter** (*Repo-Map* + símbolos + grafo de imports), SQLite `FTS5`, `sqlite-vec` opcional, `watchdog` y empaquetador por presupuesto real de `n_ctx` + *Context Inspector*. | 6 | 31 | Por hacer |
| [**Etapa 7**](phases/phase_07_agentic_core.md) | **Secure Agentic Core** | `v0.7.0-beta.2` | `PermissionEngine` determinista, 4 modos (`Ask`, `Plan`, `Agent`, `Autonomous`), bucle asíncrono de 7 fases en worker, presupuestos (tokens/iteraciones/USD), `CheckpointManager` no destructivo, aprobaciones/rechazos por paso y sandboxing honesto por SO. | 7 | 42 | Por hacer |
| [**Etapa 8**](phases/phase_08_git_changes.md) | **Git & Change Management** | `v0.8.0-beta.3` | `GitManager` seguro (`shell=False`) + Panel Git completo (estado, staging selectivo, ramas, historial, diffs en Monaco, revisión de cambios del agente, resolución asistida de conflictos y soporte opcional GitFlow/BLANDSKRON). | 5 | 21 | Por hacer |
| [**Etapa 9**](phases/phase_09_skills_mcp.md) | **Skills & MCP** | `v0.9.0-beta.4` | `SkillsManager` jerárquico (`AGENTS.md`, `SKILL.md`, `CLAUDE.md`, `GEMINI.md`, paquetes `KronForge`) con *Workspace Trust*, UI CRUD de skills y cliente **MCP** (`stdio` aislado y `HTTP/SSE`) gobernado por `PermissionEngine`. | 5 | 26 | Por hacer |
| [**Etapa 10**](phases/phase_10_multiagent.md) | **Multi-Agent Intelligence** | `v0.9.5-rc.1` | 10 roles especializados (`Orchestrator`, `Architect`, `Planner`, `Developer`, `Reviewer`, `Security`, `QA`, `DevOps`, `UX/UI`, `Documentation`), handoffs estructurados, bloqueo de colisiones y degradación limpia a 1 modelo local. | 4 | 21 | Por hacer |
| [**Etapa 11**](phases/phase_11_advanced_dx.md) | **Advanced Developer Experience** | `v0.9.8-rc.2` | Puente **LSP** (diagnósticos en vivo, autocompletado semántico, ir a definición), puente inicial **DAP** (`debugpy`), asistencia inline en Monaco y pulido de accesibilidad WCAG AA. | 5 | 26 | Por hacer |
| [**Etapa 12**](phases/phase_12_production.md) | **Production Readiness** | **`v1.0.0` (Estable)** | Endurecimiento final y pentest interno, matriz CI/CD completa GitHub Actions (`.exe`, `.AppImage`, `.deb`, `.dmg`), firma/notarización, SBOM CycloneDX, `Update Manager` verificado, pruebas clean-install/upgrade/offline y documentación v1.0. | 7 | 32 | Por hacer |
| [**Etapa 13**](phases/phase_13_ecosystem.md) | **Ecosystem Evolution** | `v1.1.0+` | Exposición opcional de KronCode como Servidor MCP, puertos/adaptadores desacoplados para `Agnara`, `KronForge`, `KronShield`, `KronDocs`, `KronPlan`, `KronLearn` y backend experimental Intel SYCL. | 4 | 18 | Por hacer |
| **TOTAL PENDIENTE** | **Plan Maestro KronCode** | **`v0.3` → `v1.1+`** | **Evolución de Blandskron AI hacia KronCode** | **51** | **264** | **1 en progreso · 9 por hacer** |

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

## 5. Dependencias y Trabajo en Paralelo

```mermaid
flowchart TD
    E3(["Etapas 0, 1, 2 y 3 terminadas"])
    E3 --> E5["Etapa 5: Development Workspace (IDE)\n(Layout IDE, Monaco Offline, xterm.js PTY, Diffs, File API)"]

    E3 --> E4["Etapa 4: Model & Hardware Manager\n(GGUF Inspector, HF Downloader SHA-256, GPU/VRAM Auto-Tune)"]
    E5 --> E6["Etapa 6: Context Intelligence\n(pathspec, Privacy Guard, Tree-sitter AST, FTS5, sqlite-vec)"]
    E5 --> E8["Etapa 8: Git & Change Management\n(GitManager shell=False, Staging, Ramas, Diffs, Conflictos)"]

    E3 & E5 & E6 --> E7["Etapa 7: Secure Agentic Core\n(PermissionEngine, 4 Modos, Ciclo 7 Fases, Checkpoints, Sandboxing)"]

    E7 --> E9["Etapa 9: Skills & MCP\n(AGENTS.md/SKILL.md Hierarchy, Workspace Trust, MCP Client)"]
    E7 & E8 --> E10["Etapa 10: Multi-Agent Intelligence\n(10 Roles Especializados, Handoffs, Single/Multi-Model)"]
    E5 & E6 --> E11["Etapa 11: Advanced Developer Experience\n(LSP Bridge, DAP Debug, Inline Assist, WCAG Polish)"]

    E4 & E8 & E9 & E10 & E11 --> E12["Etapa 12: Production Readiness\n(Pentest, Matriz Instaladores Firmados, SBOM, Auto-Update, v1.0)"]
    E9 & E10 & E12 --> E13["Etapa 13: Ecosystem Evolution\n(MCP Server Opt-in, Adaptadores KronForge / Agnara / Kron*)"]
```

**Ruta crítica.** La secuencia mínima que determina la obtención de un **IDE Agéntico Seguro completo** es:

**`Etapa 5` (IDE Monaco + Terminal)** → **`Etapa 6` (Context Engine)** → **`Etapa 7` (Secure Agentic Core & Checkpoints)** → **`Etapa 10` / `Etapa 12` (Estabilización y Empaquetado Firmado `v1.0.0`)**.

Cuando operen dos o más agentes autónomos (o desarrolladores humanos) simultáneamente, deben asignarse a **Pistas Sin Colisión de Archivos (*Zero-Conflict Parallel Tracks*)**:

### Ventana de Paralelización B — Vigente (2 Etapas en Paralelo)
Con las etapas 0 a 3 terminadas, **dos flujos mayores no tienen conflicto de archivos entre sí**:
1. **Track Modelos y Hardware (`Etapa 4`):** Trabaja en `apps/models_registry/`, `apps/core/hardware.py` y `apps/runtime/downloader.py`.
2. **Track Superficie IDE (`Etapa 5`):** Trabaja en `templates/ide/`, `static/js/ide/`, `static/vendor/monaco/`, `static/vendor/xterm/`, `apps/projects/editor_api.py` y `apps/runtime/terminal.py`.

### Ventana de Paralelización C — Tras Cerrar Etapa 5
1. **Track Inteligencia de Contexto (`Etapa 6`):** Trabaja en `apps/projects/context_engine/`.
2. **Track Gestión de Git (`Etapa 8`):** Trabaja en `apps/projects/git_manager.py` y `static/js/ide/git-panel.js`.

### Ventana de Paralelización D — Tras Cerrar Etapa 7 (Agentic Core)
1. **Track Extensibilidad (`Etapa 9` — Skills & MCP):** Trabaja en la nueva app aislada `apps/skills_mcp/`.
2. **Track Multiagente (`Etapa 10`):** Trabaja en `apps/agents/multiagent/` y perfiles de roles.
3. **Track Experiencia Avanzada (`Etapa 11` — LSP/DAP):** Trabaja en `apps/projects/lsp_bridge.py` e integraciones cliente en Monaco.

### Reglas para evitar conflictos entre pistas

1. **Migraciones Django:** Solo una pista activa por aplicación Django puede generar archivos `migrations/000X_*.py` al mismo tiempo. Si dos pistas necesitan añadir modelos en el mismo sprint, están particionadas en apps distintas (ej. `apps/models_registry` vs `apps/projects` vs `apps/skills_mcp`).
2. **Archivo `config/urls.py` y `config/settings.py`:** Los puntos de montaje de rutas (`include('apps.<app>.urls')`) se registran una sola vez en las tareas base de la Etapa 1/2 para que las etapas posteriores solo editen el `urls.py` interno de su propia app.
3. **Catálogo `docs/generated/asset-catalog.json`:** Regenera con `python manage.py generate_asset_catalog` y usa `--check` para verificar la sincronización. El orden de claves y listas es estable y las rutas usan separadores POSIX.
