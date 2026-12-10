# Análisis de Brechas Funcionales y Técnicas (Gap Analysis) — KronCode

> **Documento:** Cruce entre el Estado Auditado de Blandskron AI y los Requisitos Objetivo de KronCode
> **Fecha:** 2026-12-10
> **Entradas:** [`repository_audit.md`](repository_audit.md), [`product_requirements.md`](../product/product_requirements.md) y [`SPRINTS.md`](../../SPRINTS.md)

---

## 1. Síntesis de Brechas por Dominio

La evolución hacia **KronCode** no requiere desechar el núcleo Django ni el sistema de diseño visual del Ciclo 12, pero exige cerrar **12 brechas estructurales** donde la funcionalidad actual es inexistente, está desconectada o presenta riesgos de seguridad inaceptables para un entorno agéntico de escritorio.

| # | Dominio | Estado Real Verificado (Hoy) | Estado Objetivo (KronCode) | Severidad de Brecha | Etapa de Cierre |
|---:|---|---|---|---|---|
| **G-01** | **Seguridad Base y Ejecución** | `shell=True` en 6 puntos de `builtins.py`, XSS en `chat.js`, escape por symlinks en `is_safe_path`, `execute_tool` puenteado sin auditoría, usuario `admin/admin`. | `PermissionEngine` obligatorio, `shell=False` con argumentos tipados, `Path.resolve()`, `DOMPurify` local, `keyring`, loopback auth y auditoría 100 % activa. | **CRÍTICA (Bloqueante)** | Etapas 1 y 7 |
| **G-02** | **Saneamiento Monolito Django** | Django 5.0 (EOL), `daphne`/`channels` muertos, sin `STATIC_ROOT`, `LANGUAGE_CODE='en-us'`, `db.sqlite3` en `BASE_DIR` sin WAL, assets CDN. | Django 5.2 LTS, ASGI con `Uvicorn`, estáticos servidos localmente 100 % offline, `platformdirs`, SQLite WAL y rebranding integral a KronCode. | **ALTA** | Etapa 1 |
| **G-03** | **Aplicación de Escritorio** | Inexistente. El usuario final necesita Python 3.12+, consola abierta y correr `.ps1`/`.sh` manuales. | `Desktop Launcher` + `pywebview` + `Uvicorn` + supervisión de procesos sin huérfanos + instaladores nativos (`.exe`, `.AppImage`, `.deb`, `.dmg`). | **CRÍTICA** | Etapas 2 y 12 |
| **G-04** | **Motor Universal de Inferencia** | `LlamaCppBackend` carga/descarga el GGUF en cada request HTTP dentro del proceso web (`n_ctx=2048`, solo CPU); 0 proveedores externos; sin cancelación en backend. | `InferenceGateway` persistente con soporte BYOM/BYOK/BYOE (`llama-server`, `llama-cpp-python`, Ollama, LM Studio, OpenAI, Anthropic, Gemini, Groq, DeepSeek, OpenRouter, Azure, Custom), streaming con métricas, tool-calling y cancelación real. | **CRÍTICA** | Etapa 3 |
| **G-05** | **Model & Hardware Manager** | `LocalModel` huérfano sin rutas ni vistas; sin lectura de metadatos GGUF; sin detección de GPU/VRAM; descarga solo de TinyLlama vía script PowerShell. | Administrador gráfico: búsqueda/descarga Hugging Face pausable con SHA-256, importación local/externa/multi-shard, parser de headers GGUF, `HardwareManager` (CPU/CUDA/ROCm/Vulkan/Metal) y auto-tuning anti-OOM con fallback a CPU. | **ALTA** | Etapa 4 |
| **G-06** | **Entorno IDE (Editor y Terminal)** | Explorador donde los archivos no se pueden abrir; sin editor de código; sin visor diff independiente; sin terminal integrada. | Layout IDE multipanel con **Monaco Editor** offline multipestaña, Diff Editor interactivo, terminal **xterm.js** sobre ConPTY/POSIX PTY, búsqueda global, atajos y Panel de Problemas. | **CRÍTICA** | Etapa 5 |
| **G-07** | **Comprensión de Repositorios (Context Engine)** | `os.walk` lineal que lee archivos enteros en RAM, ignora `.gitignore` (`pathspec` sin usar), trunca a 50 líneas y carece de índice AST o semántico. | `Context Engine` incremental: `pathspec` + exclusión de secretos, `tree-sitter` AST (símbolos y relaciones), SQLite `FTS5`, `sqlite-vec` opcional, `watchdog` y ensamblador inteligente por presupuesto de tokens. | **ALTA** | Etapa 6 |
| **G-08** | **Motor Agéntico y Modos** | Bucle síncrono `run_step()` en vista HTTP, parseo frágil de un solo JSON, sin planes, sin modos, sin rechazo por paso, sin checkpoints. | `Agentic Core` asíncrono en worker con ciclo de 7 fases, 4 modos verificables (`Ask`, `Plan`, `Agent`, `Autonomous`), presupuestos reales, checkpoints reversibles y recuperación de sesiones. | **CRÍTICA** | Etapa 7 |
| **G-09** | **Git y Control de Cambios** | Solo 3 tools CLI inseguras (`git_status`, `git_commit`, `git_restore`) sin panel visual ni protección de cambios previos del usuario. | `Git Manager` seguro (`shell=False`) + Panel Git completo (estado, ramas, staging, historial, diffs, revisión de cambios del agente y checkpoints no destructivos). | **MEDIA-ALTA** | Etapa 8 |
| **G-10** | **Skills, Instrucciones y MCP** | Carpeta `skills/` ignorada en runtime; incompatibilidad de nombres en docs; cero soporte MCP. | `Skills Manager` jerárquico compatible con `AGENTS.md`, `SKILL.md`, `CLAUDE.md`, `GEMINI.md`, UI CRUD de skills y cliente **MCP** con control de permisos. | **MEDIA** | Etapa 9 |
| **G-11** | **Multiagente e Inteligencia Avanzada (LSP/DAP)** | Agente único monolítico; sin diagnósticos LSP ni autocompletado contextual en editor. | Orquestación multiagente especializada por roles (operable también con 1 solo modelo), puente LSP/DAP y autocompletado asistido local/remoto. | **MEDIA** | Etapas 10 y 11 |
| **G-12** | **Calidad, CI/CD y Ecosistema** | 22 tests totales (6 apps con 0 tests), sin GitHub Actions CI/CD, catálogo `asset-catalog.json` vacío, sin SBOM/firmas ni adaptadores Kron. | Suite completa de Quality Gates (unit, integración, contratos, seguridad, E2E, rendimiento), matrices CI/CD multiplataforma firmadas y conectores opcionales para `KronForge`, `Agnara` y ecosistema Kron. | **ALTA** | Transversal + Etapas 12 y 13 |

---

## 2. Trazabilidad de Absorción de `SPRINTS.md` (Ciclos 13 al 17)

Para garantizar continuidad absoluta y cero pérdida del trabajo previo documentado en [`SPRINTS.md`](../../SPRINTS.md), todos sus ítems pendientes se integran formalmente en el roadmap de KronCode:

| Sprint Histórico (`SPRINTS.md`) | Brecha Asociada | Etapa KronCode donde se resuelve |
|---|---|---|
| Sprint 13.1 — Registro de modelos conectado (P0) | `G-04` / `G-05` | Etapa 3 (conexión base) y Etapa 4 (Model Manager completo) |
| Sprint 13.2 — Salud real del backend de inferencia (P0) | `G-04` / `G-05` | Etapa 1 (salud protegida) y Etapa 3/4 (métricas motor + VRAM) |
| Sprint 13.3 — Cola de trabajos visible (P1) | `G-04` / `G-08` | Etapa 2/3 (Runtime Manager) y Etapa 7 (Worker agéntico) |
| Sprint 13.4 — Auditoría consultable + señales auth (P1) | `G-01` | Etapa 1 (señales + redacción ampliada + vista de auditoría) |
| Sprint 14.1 — Herramientas dentro del chat (P0) | `G-04` / `G-08` | Etapa 3 (contrato tool-calling) y Etapa 7 (chat unificado con modos `Ask`/`Agent`) |
| Sprint 14.2 — Metadatos de generación en `ChatMessage` (P1) | `G-04` | Etapa 3 (tokens, latencia, modelo, costo y `finish_reason` en streaming) |
| Sprint 14.3 — Control real de cancelación de generación (P1) | `G-04` | Etapa 3 (`CancellationToken` y persistencia parcial con `cancelled`) |
| Sprint 14.4 — Gestión de conversaciones (P1) | `G-02` | Etapa 1 (renombrar, editar `system_prompt`, regenerar, borrar mensaje) |
| Sprint 14.5 — Ventana de contexto honesta por tokens (P2) | `G-04` / `G-07` | Etapa 3 (`count_tokens` real) y Etapa 6 (`Context Engine` budget) |
| Sprint 14.6 — Adjuntos e indexación (P2) | `G-07` | Etapa 6 (menciones `@file`, adjuntos y `Context Engine`) |
| Sprint 15.1 — Ejecución del agente fuera de petición HTTP (P0) | `G-08` | Etapa 7 (ejecución asíncrona en worker con streaming SSE/WS) |
| Sprint 15.2 — Cancelar sesión y aprobar/rechazar por paso (P1) | `G-08` | Etapa 7 (`PermissionEngine` + acciones granulares por paso) |
| Sprint 15.3 — Etiquetas i18n, orden y métricas en `AgentStep` (P2) | `G-02` / `G-08` | Etapa 1 (`Meta.ordering`, i18n) y Etapa 7 (métricas por paso) |
| Sprint 16.1 — Visor de contenido de archivos (P0) | `G-06` | Etapa 5 (API segura de archivos + Monaco Editor multipestaña) |
| Sprint 16.2 — Búsqueda con `pathspec` y reporte de límites (P1) | `G-07` | Etapa 5/6 (búsqueda global con `pathspec` `.gitignore` y metadatos) |
| Sprint 16.3 — Formularios con estado (`WorkspaceForm`) (P1) | `G-02` / `G-06` | Etapa 1/5 (validación limpia y selector nativo de carpetas desktop) |
| Sprint 16.4 — Índice inteligente del repositorio / RAG (P2) | `G-07` | Etapa 6 (`tree-sitter` + `FTS5` + `sqlite-vec`) |
| Sprint 17.1 — Idioma `es` y zona horaria local (P0) | `G-02` | Etapa 1 |
| Sprint 17.2 — Estáticos en producción (`STATIC_ROOT`) (P0) | `G-02` / `G-03` | Etapa 1 y Etapa 2 |
| Sprint 17.3 — Dependencias frontend vendorizadas en local (P1) | `G-02` | Etapa 1 (`marked`, `highlight.js`, `DOMPurify`) y Etapa 5 (`Monaco`, `xterm.js`) |
| Sprint 17.4 — Saneamiento XSS del Markdown con DOMPurify (P0) | `G-01` | Etapa 1 (prioridad inmediata de seguridad + ADR) |
| Sprint 17.5 — Ajustes de cuenta y `UserPreferences` `system` (P1) | `G-02` | Etapa 1 |
| Sprint 17.6 — Endpoint de salud protegido (P1) | `G-01` / `G-02` | Etapa 1 |
| Sprint 17.7, 17.8, 17.9, 17.10 — Páginas 404/500, branding, toasts auth y catálogo autogenerado (P2) | `G-02` / `G-12` | Etapa 1 (rebranding a KronCode y generador automático de `asset-catalog.json`) |
