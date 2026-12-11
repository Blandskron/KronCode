# Análisis de Brechas Funcionales y Técnicas (Gap Analysis) — KronCode

> **Documento:** Cruce entre el Estado Auditado de Blandskron AI y los Requisitos Objetivo de KronCode
> **Fecha:** 2026-12-10
> **Entradas:** [Auditoría de la Etapa 0](repository_audit.md), [requisitos de producto](../product/product_requirements.md) y [sprints previos en el historial de Git](https://github.com/Blandskron/KronCode/blob/d718e79d15d1088c1165f410283df9485c3b7508/SPRINTS.md).
> **Alcance:** La primera tabla describe la línea base de Discovery. El estado vigente de cada tarea se mantiene en el [backlog](../roadmap/backlog.md).

---

## 1. Síntesis de Brechas por Dominio

La evolución hacia **KronCode** no requiere desechar el núcleo Django ni el sistema de diseño visual del Ciclo 12, pero exige cerrar **12 brechas estructurales** donde la funcionalidad actual es inexistente, está desconectada o presenta riesgos de seguridad inaceptables para un entorno agéntico de escritorio.

| # | Dominio | Línea base en la Etapa 0 | Estado objetivo | Severidad de brecha | Etapa de cierre |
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

## 2. Trazabilidad de sprints previos

El [backlog de KronCode](../roadmap/backlog.md) es la referencia para el trabajo pendiente. Esta tabla vincula los sprints anteriores con las tareas que retoman cada tema. El [registro original](https://github.com/Blandskron/KronCode/blob/d718e79d15d1088c1165f410283df9485c3b7508/SPRINTS.md) conserva las observaciones detalladas.

| Sprint histórico | Brecha asociada | Tareas del roadmap y criterio conservado |
|---|---|---|
| 13.1 — Registro y elección de modelos | `G-04`, `G-05` | `KC-04-T05` y `KC-04-T06`. Importación, inventario real y selección de modelos. |
| 13.2 — Salud del backend de inferencia | `G-04`, `G-05` | `KC-03-T06` y `KC-04-T06`. Mostrar backend, modelo y memoria reales en el panel. |
| 13.3 — Cola de trabajos visible | `G-04`, `G-08` | `KC-07-T04` y `KC-07-T07` cubren el worker y el progreso del agente. La propuesta histórica incluye un listado de trabajos de inferencia con estado, duración y errores. |
| 13.4 — Auditoría consultable | `G-01` | `KC-01-T02`. |
| 14.0 — Formato del chat y fin de turno | `G-04` | Correcciones del Ciclo 12 registradas en el [changelog](../../CHANGELOG.md). |
| 14.1 — Herramientas en chat | `G-04`, `G-08` | `KC-03-T05`, `KC-07-T01` y `KC-07-T07`. Contratos de invocación, modos, resultados y eventos visibles. |
| 14.2 — Metadatos de generación | `G-04` | `KC-03-T06`. Modelo, tokens, latencia, costo y motivo de cierre. |
| 14.3 — Cancelación de generación | `G-04` | `KC-03-T06`. Guardar el texto parcial y emitir eventos de error de la generación. |
| 14.4 — Conversaciones | `G-02` | `KC-01-T06`. Renombrar, editar instrucciones, borrar mensajes y regresar al lugar de origen al borrar un hilo. Regenerar y editar para reenviar figuran como propuestas del sprint anterior. |
| 14.5 — Ventana de contexto por tokens | `G-04`, `G-07` | `KC-03-T06` y `KC-06-T06`. Aplicar el presupuesto real e informar qué historial queda fuera de contexto. |
| 14.6 — Adjuntos e indexación | `G-07` | `KC-06-T06`. Menciones de archivos y selección de contexto con presupuesto. |
| 15.1 — Agente fuera de la petición HTTP | `G-08` | `KC-07-T04` y `KC-07-T07`. Worker y avance visible en la interfaz. |
| 15.2 — Cancelar y rechazar pasos | `G-08` | `KC-07-T05` y `KC-07-T07`. La aprobación individual se incorporó en `KC-01-T01`. |
| 15.3 — Orden, traducción y métricas del agente | `G-02`, `G-08` | `KC-01-T06` para orden y traducción. `KC-07-T04`, `KC-07-T05` y `KC-07-T07` para datos de ejecución. |
| 16.1 — Visor de archivos | `G-06` | `KC-05-T02` y `KC-05-T03`. Lectura validada, detección de binarios y resaltado. |
| 16.2 — Búsqueda y límites | `G-07` | `KC-05-T07` y `KC-06-T01`. Respetar exclusiones y mostrar resultados, archivos analizados y truncamiento. |
| 16.3 — Formularios de workspace | `G-02`, `G-06` | `KC-01-T06`. Conservar los datos enviados y mostrar errores por campo. |
| 16.4 — Índice del repositorio | `G-07` | `KC-06-T02`, `KC-06-T03` y `KC-06-T05`. |
| 17.1 — Idioma y zona horaria | `G-02` | `KC-01-T06`. |
| 17.2 — Estáticos en producción | `G-02`, `G-03` | `KC-01-T04`. |
| 17.3 y 17.4 — Recursos locales y saneamiento de Markdown | `G-02`, `G-01` | `KC-01-T03`. |
| 17.5 y 17.9 — Cuenta, tema y avisos de autenticación | `G-02` | `KC-01-T06`. |
| 17.6 — Salud protegida | `G-01`, `G-02` | `KC-01-T05`. |
| 17.7 y 17.8 — Páginas de error e identidad en el navegador | `G-02` | `KC-01-T07`. |
| 17.10 — Catálogo generado | `G-12` | `KC-01-T08`. |
