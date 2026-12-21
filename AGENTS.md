# Guía para Agentes (AGENTS.md)

Este documento es el **Punto de Entrada Universal** para cualquier Agente Autónomo (LLM) que vaya a inspeccionar, desarrollar o modificar el código base en su evolución desde **Blandskron AI** hacia **KronCode** (*Your Code. Your Models. Your Agents.*).

## 1. Misión del Producto y Estado de Evolución
KronCode evoluciona Blandskron AI hacia un entorno de desarrollo agéntico, *local-first* y multiplataforma. El núcleo operativo es un monolito modular **Python + Django + SQLite** servido por Uvicorn. El paquete `desktop/` abre la aplicación en una ventana `pywebview` y `packaging/` la congela con `PyInstaller --onedir`.

- **Fuente Única de Verdad del Plan Maestro:** [`docs/roadmap/ROADMAP.md`](docs/roadmap/ROADMAP.md). Su cabecera indica la etapa actual y la **siguiente tarea ejecutable**; no la copies en otros documentos.
- **Trabajo pendiente:** [`docs/roadmap/backlog.md`](docs/roadmap/backlog.md) sólo lista tareas sin terminar. Las pistas paralelas están en la sección 5 del roadmap.

## 2. Mapa de Dominios Real (Arquitectura Actual → Objetivo)
El proyecto es un **Monolito Modular Django**. El código de dominio reside en `apps/` y `desktop/` coordina el ciclo de vida del Desktop Launcher:
- `apps/core`: Salud del sistema y configuración transversal (evoluciona con `HardwareManager` y `platformdirs`).
- `apps/accounts`: Autenticación local, usuarios y preferencias (evoluciona con handshake Desktop y bóveda `keyring`).
- `apps/chat`: Hilos conversacionales y streaming SSE sobre `InferenceGateway`, con cancelación, métricas y selector de modelo.
- `apps/projects`: Registro de workspaces locales, motor de contexto híbrido e incremental (`context_engine/`: `scanner.py`, `project_analyzer.py`, `index_store.py` con SQLite `FTS5`, `ast_indexer.py` con AST **Tree-sitter**, `dependency_graph.py` con grafo dirigido y puente frontend↔backend, `repomap.py` con *Repo-Map* por centralidad y compresión incremental de historial, `vector_store.py` con **`sqlite-vec`**, `hybrid_retriever.py` con fusión **RRF** `FTS5 + AST + Vec`, y `watcher.py` con `watchdog`, más `Workspace.profile`) y su IDE (`templates/ide/`, `static/js/ide/`, `static/css/ide.css`): paneles, explorador, editor Monaco con pestañas, comparación, apertura rápida, búsqueda global con reemplazo controlado, Panel de Problemas y terminal xterm.js; `editor_api.py`, `files.py` y `search_service.py` leen, buscan y cambian los archivos (evoluciona con *Context Inspector* y `GitManager`).
- `apps/agents`: Sesiones y pasos del agente de IA (evoluciona al `Secure Agentic Core` asíncrono de 7 fases, 4 modos, `CheckpointManager` y multiagente).
- `apps/tools`: Catálogo de herramientas con esquemas Pydantic (evoluciona con `PermissionEngine` determinista y `shell=False` estricto).
- `apps/inference`: Contratos Pydantic y adaptadores de inferencia (evoluciona al `Universal Inference Gateway` BYOM/BYOK/BYOE).
- `apps/models_registry`: `manager.py` administra el catálogo de modelos GGUF (`LocalModel`), las descargas de Hugging Face, la carga, la medición y la asignación por tarea (`ModelRoleAssignment`), y guarda y comprueba proveedores (`ProviderConfig`). Sus pantallas están en `/models/`.
- `apps/runtime`: `ProcessSupervisor`, worker local supervisado, cola `InferenceJob`, descargas (`downloader.py`), motor de terminal por WebSocket sobre ConPTY/PTY (`terminal.py`) y aislamiento de procesos del agente con autotest (`sandbox.py`).
- `desktop/` y `kroncode_app.py`: launcher, servidor Uvicorn embebido, ventana `pywebview` y pantalla de recuperación. `packaging/` contiene el bundle `PyInstaller`.
- `static/kds/`, `static/css/` y `templates/components/`: Kron Design System, identidad de KronCode y componentes de plantilla ([`docs/design-system/DESIGN_SYSTEM.md`](docs/design-system/DESIGN_SYSTEM.md)).
- `apps/audit`: Censura de secretos (`redact_secrets`) y eventos de auditoría (`AuditEvent`, evoluciona al `Audit Engine & Privacy Inspector`).
- *(Planificada Etapa 9)* `apps/skills_mcp`: Gestión jerárquica de `AGENTS.md`/`SKILL.md` y cliente/servidor **MCP**.

## 3. Reglas Obligatorias para Agentes
1. **AI-first y Human-friendly:** Cualquier cambio en la arquitectura, herramientas o modelos DEBE quedar reflejado en la documentación y en el catálogo (`docs/generated/asset-catalog.json`).
2. **Dependencias y Monolito:** NO instales dependencias externas sin documentar y aprobar un ADR en `docs/decisions/`. NO introduzcas microservicios, Docker ni Redis obligatorios; respeta `ADR-0001` y `ADR-0007`.
3. **No Hallucinations & Honestidad:** Antes de asumir cómo funciona un módulo, verifica el código, [`docs/architecture/current_architecture.md`](docs/architecture/current_architecture.md) y la fase de la tarea en [`docs/roadmap/phases/`](docs/roadmap/phases/). Nunca declares implementada una funcionalidad que solo está planificada.
4. **Seguridad Estricta (`ADR-0006`, `ADR-0010`):** Prohibido usar `subprocess` con `shell=True`, prohibido inyectar HTML sin `DOMPurify`, obligatorio validar rutas con resolución canónica anti-symlinks y nunca almacenar API keys en texto plano fuera de `keyring`.
5. **Interfaz con Kron Design System (`ADR-0012`):** Toda intervención visual (`templates/`, `static/`, `desktop/recovery.py`, textos visibles) DEBE leer antes las skills de la sección 5, usar tokens `--kron-*` y componentes existentes, y pasar `kds.py check`. Prohibido añadir colores sueltos, degradados, estilos en línea, recursos externos o presentar como disponible una función planificada.
6. **Verificabilidad y Flujo BLANDSKRON:** Usa el flujo **`Por hacer → En progreso → Presentar → Terminado`**. Ninguna tarea pasa a `Terminado` sin pruebas automatizadas pasando (`docs/quality/quality_gates.md`) y evidencias reproducibles.

## 4. Flujo para Ejecutar Tareas del Roadmap
1. Consulta [`docs/roadmap/ROADMAP.md`](docs/roadmap/ROADMAP.md) y [`docs/roadmap/backlog.md`](docs/roadmap/backlog.md) para ubicar la siguiente tarea desbloqueada y lee sus 18 atributos en `docs/roadmap/phases/phase_XX_*.md`.
2. Inspecciona los archivos reales afectados usando herramientas de lectura.
3. Planea la intervención en un `implementation_plan.md` y solicita aprobación del usuario si operas en modo asistido.
4. Marca la tarea `En progreso`, implementa los cambios y sus pruebas requeridas.
5. Ejecuta las pruebas y Quality Gates correspondientes.
6. Sincroniza documentación, `CHANGELOG.md`, `docs/generated/asset-catalog.json` y presenta evidencias (`Presentar` → `Terminado`).

## 5. Skills del Agente
Tus habilidades específicas para este proyecto están documentadas en `.agents/skills/`. Léelas siempre antes de intervenir sobre su dominio.

| Skill | Cuándo es obligatoria |
|---|---|
| [`kron-design-system`](.agents/skills/kron-design-system/SKILL.md) | Siempre que cambie algo visible: CSS, plantillas, iconos o pantallas de escritorio |
| [`django-frontend`](.agents/skills/django-frontend/SKILL.md) | Al modificar `templates/`, `static/js/` o formularios |
| [`kron-branding`](.agents/skills/kron-branding/SKILL.md) | Al tocar logo, acento, `brand.css` o textos visibles |
| [`ui-ux-pro-max`](.agents/skills/ui-ux-pro-max/SKILL.md) | Al diseñar o revisar un flujo, formulario, diálogo, navegación o gráfico |

Si se contradicen, prevalece `kron-design-system`, después `kron-branding` y por último `ui-ux-pro-max`.

## 6. Definition of Done
Toda tarea se considera terminada únicamente cuando cumple los 10 puntos de [`docs/quality/acceptance_criteria.md`](docs/quality/acceptance_criteria.md):
- Código implementado sin secretos hardcodeados, sin `shell=True` y 100 % capaz de operar offline en su flujo local.
- Pruebas automatizadas nuevas y existentes ejecutadas y aprobadas sin regresiones.
- Si hay cambios visibles: `kds.py check` sin problemas y `tests/smoke/ui_quality.py` sin fallos en ambos temas.
- Documentación Markdown, estado en `backlog.md` y `docs/generated/asset-catalog.json` sincronizados.
- Cambios atómicos, fácilmente reversibles y comprensibles para un desarrollador humano.
