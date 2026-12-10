# Guía para Agentes (AGENTS.md)

Este documento es el **Punto de Entrada Universal** para cualquier Agente Autónomo (LLM) que vaya a inspeccionar, desarrollar o modificar el código base en su evolución desde **Blandskron AI** hacia **KronCode** (*Your Code. Your Models. Your Agents.*).

## 1. Misión del Producto y Estado de Evolución
KronCode (evolución directa de Blandskron AI) es un entorno de desarrollo de software agéntico, open source, *local-first* y multiplataforma construido sobre un monolito modular **Python + Django + SQLite**, empaquetado para escritorio (`pywebview` + `Uvicorn` + `PyInstaller`) sin exigir Python, Node.js, Docker ni Redis al usuario final.

- **Fuente Única de Verdad del Plan Maestro:** [`docs/roadmap/ROADMAP.md`](docs/roadmap/ROADMAP.md) y [`docs/index.md`](docs/index.md).
- **Etapa Completada:** `Etapa 0 — Discovery & Architecture` (2026-12-10).
- **Siguiente Tarea Ejecutable:** **`KC-01-T01`** en [`docs/roadmap/phases/phase_01_foundation.md`](docs/roadmap/phases/phase_01_foundation.md) (ver también pistas paralelas en [`docs/roadmap/dependency_graph.md`](docs/roadmap/dependency_graph.md)).

## 2. Mapa de Dominios Real (Arquitectura Actual → Objetivo)
El proyecto es un **Monolito Modular Django**. Todo el código de dominio reside en `apps/` (con `desktop/` planificado en Etapa 2 para el Desktop Launcher):
- `apps/core`: Salud del sistema y configuración transversal (evoluciona con `HardwareManager` y `platformdirs`).
- `apps/accounts`: Autenticación local, usuarios y preferencias (evoluciona con handshake Desktop y bóveda `keyring`).
- `apps/chat`: Hilos conversacionales y streaming SSE por turnos tipados.
- `apps/projects`: Registro y exploración de workspaces locales (evoluciona con API para Monaco, `GitManager` y `Context Engine`).
- `apps/agents`: Sesiones y pasos del agente de IA (evoluciona al `Secure Agentic Core` asíncrono de 7 fases, 4 modos, `CheckpointManager` y multiagente).
- `apps/tools`: Catálogo de herramientas con esquemas Pydantic (evoluciona con `PermissionEngine` determinista y `shell=False` estricto).
- `apps/inference`: Contratos Pydantic y adaptadores de inferencia (evoluciona al `Universal Inference Gateway` BYOM/BYOK/BYOE).
- `apps/models_registry`: Modelo `LocalModel` (actualmente desconectado; evoluciona en Etapa 3/4 al `KronCode Model Manager` y `Provider Registry`).
- `apps/runtime`: Modelo `InferenceJob` y worker (actualmente desconectado; evoluciona en Etapa 2/3/5 al `ProcessSupervisor`, `Terminal Engine PTY/ConPTY` y `DownloadManager`).
- `apps/audit`: Censura de secretos (`redact_secrets`) y eventos de auditoría (`AuditEvent`, evoluciona al `Audit Engine & Privacy Inspector`).
- *(Planificada Etapa 9)* `apps/skills_mcp`: Gestión jerárquica de `AGENTS.md`/`SKILL.md` y cliente/servidor **MCP**.

## 3. Reglas Obligatorias para Agentes
1. **AI-first y Human-friendly:** Cualquier cambio en la arquitectura, herramientas o modelos DEBE quedar reflejado en la documentación y en el catálogo (`docs/generated/asset-catalog.json`).
2. **Dependencias y Monolito:** NO instales dependencias externas sin documentar y aprobar un ADR en `docs/decisions/`. NO introduzcas microservicios, Docker ni Redis obligatorios; respeta `ADR-0001` y `ADR-0007`.
3. **No Hallucinations & Honestidad:** Antes de asumir cómo funciona un módulo, verifica [`docs/discovery/repository_audit.md`](docs/discovery/repository_audit.md), [`docs/architecture/current_architecture.md`](docs/architecture/current_architecture.md) y [`docs/architecture/target_architecture.md`](docs/architecture/target_architecture.md). Nunca declares implementada una funcionalidad que solo está planificada.
4. **Seguridad Estricta (`ADR-0006`, `ADR-0010`):** Prohibido usar `subprocess` con `shell=True`, prohibido inyectar HTML sin `DOMPurify`, obligatorio validar rutas con resolución canónica anti-symlinks y nunca almacenar API keys en texto plano fuera de `keyring`.
5. **Verificabilidad y Flujo BLANDSKRON:** Usa el flujo **`Por hacer → En progreso → Presentar → Terminado`**. Ninguna tarea pasa a `Terminado` sin pruebas automatizadas pasando (`docs/quality/quality_gates.md`) y evidencias reproducibles.

## 4. Flujo para Ejecutar Tareas del Roadmap
1. Consulta [`docs/roadmap/ROADMAP.md`](docs/roadmap/ROADMAP.md) y [`docs/roadmap/backlog.md`](docs/roadmap/backlog.md) para ubicar la siguiente tarea desbloqueada y lee sus 18 atributos en `docs/roadmap/phases/phase_XX_*.md`.
2. Inspecciona los archivos reales afectados usando herramientas de lectura.
3. Planea la intervención en un `implementation_plan.md` y solicita aprobación del usuario si operas en modo asistido.
4. Marca la tarea `En progreso`, implementa los cambios y sus pruebas requeridas.
5. Ejecuta las pruebas y Quality Gates correspondientes.
6. Sincroniza documentación, `CHANGELOG.md`, `docs/generated/asset-catalog.json` y presenta evidencias (`Presentar` → `Terminado`).

## 5. Skills del Agente
Tus habilidades específicas para este proyecto están documentadas en `.agents/skills/`. Léelas siempre antes de intervenir sobre su dominio.

## 6. Definition of Done
Toda tarea se considera terminada únicamente cuando cumple los 10 puntos de [`docs/quality/acceptance_criteria.md`](docs/quality/acceptance_criteria.md):
- Código implementado sin secretos hardcodeados, sin `shell=True` y 100 % capaz de operar offline en su flujo local.
- Pruebas automatizadas nuevas y existentes ejecutadas y aprobadas sin regresiones.
- Documentación Markdown, estado en `backlog.md` y `docs/generated/asset-catalog.json` sincronizados.
- Cambios atómicos, fácilmente reversibles y comprensibles para un desarrollador humano.
