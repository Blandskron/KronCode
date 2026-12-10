# Grafo de Dependencias Técnicas y Estrategia de Paralelización — KronCode

> **Documento:** Mapa de Precedencias entre Etapas, Ruta Crítica y Pistas de Trabajo Paralelo para Múltiples Agentes
> **Versión:** 1.0 (Etapa 0 — Discovery & Architecture)
> **Fecha:** 2026-12-10

---

## 1. Grafo Macro de Dependencias entre las 14 Etapas

```mermaid
flowchart TD
    E0["Etapa 0: Discovery & Architecture\n(TERMINADO)"] --> E1["Etapa 1: KronCode Foundation\n(Seguridad Base, Offline Vendor, Django 5.2, WAL, platformdirs)"]

    E1 --> E2["Etapa 2: Desktop Foundation\n(Launcher, pywebview, Uvicorn, Keyring, Supervisor, PyInstaller)"]
    E1 --> E3["Etapa 3: Universal Inference Engine\n(Gateway BYOM/BYOK/BYOE, llama-server, httpx Adapters, Cancelación)"]
    E1 --> E5["Etapa 5: Development Workspace (IDE)\n(Layout IDE, Monaco Offline, xterm.js PTY, Diffs, File API)"]

    E2 & E3 --> E4["Etapa 4: Model & Hardware Manager\n(GGUF Inspector, HF Downloader SHA-256, GPU/VRAM Auto-Tune)"]
    E5 --> E6["Etapa 6: Context Intelligence\n(pathspec, Privacy Guard, Tree-sitter AST, FTS5, sqlite-vec)"]
    E5 --> E8["Etapa 8: Git & Change Management\n(GitManager shell=False, Staging, Ramas, Diffs, Conflictos)"]

    E3 & E5 & E6 --> E7["Etapa 7: Secure Agentic Core\n(PermissionEngine, 4 Modos, Ciclo 7 Fases, Checkpoints, Sandboxing)"]

    E7 --> E9["Etapa 9: Skills & MCP\n(AGENTS.md/SKILL.md Hierarchy, Workspace Trust, MCP Client)"]
    E7 & E8 --> E10["Etapa 10: Multi-Agent Intelligence\n(10 Roles Especializados, Handoffs, Single/Multi-Model)"]
    E5 & E6 --> E11["Etapa 11: Advanced Developer Experience\n(LSP Bridge, DAP Debug, Inline Assist, WCAG Polish)"]

    E2 & E4 & E8 & E9 & E10 & E11 --> E12["Etapa 12: Production Readiness\n(Pentest, Matriz Instaladores Firmados, SBOM, Auto-Update, v1.0)"]
    E9 & E10 & E12 --> E13["Etapa 13: Ecosystem Evolution\n(MCP Server Opt-in, Adaptadores KronForge / Agnara / Kron*)"]
```

---

## 2. Ruta Crítica del Proyecto (*Critical Path*)

La secuencia mínima que determina la obtención de un **IDE Agéntico Seguro completo** es:

`Etapa 0` → **`Etapa 1` (Saneamiento y Seguridad Base)** → **`Etapa 3` (Universal Inference Gateway)** + **`Etapa 5` (IDE Monaco + Terminal)** → **`Etapa 6` (Context Engine)** → **`Etapa 7` (Secure Agentic Core & Checkpoints)** → **`Etapa 10` / `Etapa 12` (Estabilización y Empaquetado Firmado `v1.0.0`)**.

---

## 3. Matriz de Ejecución en Paralelo para Equipos Multiagente

Cuando operen dos o más agentes autónomos (o desarrolladores humanos) simultáneamente, deben asignarse a **Pistas Sin Colisión de Archivos (*Zero-Conflict Parallel Tracks*)**:

### Ventana de Paralelización A — Dentro de la Etapa 1 (Tras `KC-01-T01` y `KC-01-T04`)
| Pista | Tareas Asignables en Paralelo | Archivos/Módulos Tocados (Aislados) |
|---|---|---|
| **Agente Backend/Seguridad** | `KC-01-T01` → `KC-01-T02` → `KC-01-T06` | `apps/tools/builtins.py`, `apps/tools/registry.py`, `apps/projects/services.py`, `apps/audit/` |
| **Agente Frontend/UX Offline** | `KC-01-T03` → `KC-01-T07` | `static/vendor/`, `static/js/chat.js`, `templates/chat/room.html`, `templates/404.html`, `templates/500.html` |
| **Agente Plataforma/Core** | `KC-01-T04` → `KC-01-T05` → `KC-01-T08` | `config/settings.py`, `apps/core/`, `apps/accounts/`, generador `docs/generated/asset-catalog.json` |

### Ventana de Paralelización B — Tras Cerrar la Etapa 1 (3 Etapas Completas en Paralelo)
Una vez completada la **Etapa 1**, **tres flujos mayores no tienen conflicto de archivos entre sí**:
1. **Track Desktop (`Etapa 2`):** Trabaja exclusivamente en `desktop/`, `packaging/` y `apps/accounts/desktop_auth.py`.
2. **Track Inferencia (`Etapa 3`):** Trabaja exclusivamente en `apps/inference/` y adaptadores HTTP/subproceso `llama-server`.
3. **Track Superficie IDE (`Etapa 5`):** Trabaja en `templates/ide/`, `static/js/ide/`, `static/vendor/monaco/`, `static/vendor/xterm/`, `apps/projects/editor_api.py` y `apps/runtime/terminal.py`.

### Ventana de Paralelización C — Tras Cerrar Etapas 3 y 5
1. **Track Modelos y Hardware (`Etapa 4`):** Trabaja en `apps/models_registry/`, `apps/core/hardware.py` y `apps/runtime/downloader.py`.
2. **Track Inteligencia de Contexto (`Etapa 6`):** Trabaja en `apps/projects/context_engine/`.
3. **Track Gestión de Git (`Etapa 8`):** Trabaja en `apps/projects/git_manager.py` y `static/js/ide/git-panel.js`.

### Ventana de Paralelización D — Tras Cerrar Etapa 7 (Agentic Core)
1. **Track Extensibilidad (`Etapa 9` — Skills & MCP):** Trabaja en la nueva app aislada `apps/skills_mcp/`.
2. **Track Multiagente (`Etapa 10`):** Trabaja en `apps/agents/multiagent/` y perfiles de roles.
3. **Track Experiencia Avanzada (`Etapa 11` — LSP/DAP):** Trabaja en `apps/projects/lsp_bridge.py` e integraciones cliente en Monaco.

---

## 4. Reglas para Evitar Conflictos de Merge entre Agentes Paralelos

1. **Migraciones Django:** Solo una pista activa por aplicación Django puede generar archivos `migrations/000X_*.py` al mismo tiempo. Si dos pistas necesitan añadir modelos en el mismo sprint, están particionadas en apps distintas (ej. `apps/models_registry` vs `apps/projects` vs `apps/skills_mcp`).
2. **Archivo `config/urls.py` y `config/settings.py`:** Los puntos de montaje de rutas (`include('apps.<app>.urls')`) se registran una sola vez en las tareas base de la Etapa 1/2 para que las etapas posteriores solo editen el `urls.py` interno de su propia app.
3. **Catálogo `docs/generated/asset-catalog.json`:** En la Etapa 1 (`KC-01-T08`) se construye el comando determinista `python manage.py generate_asset_catalog` con claves ordenadas alfabéticamente (`sort_keys=True`), eliminando colisiones arbitrarias al regenerarlo.
