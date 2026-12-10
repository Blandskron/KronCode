# KronCode — Índice Maestro de Documentación

> **Eslogan:** *Your Code. Your Models. Your Agents.*
> **Evolución desde:** Blandskron AI v1.0.0 → **KronCode**
> **Etapa Actual:** **Etapa 0 — Discovery & Architecture (`Terminado`)** · **Siguiente Tarea Ejecutable:** **`KC-01-T01`** en [`docs/roadmap/phases/phase_01_foundation.md`](roadmap/phases/phase_01_foundation.md)
> **Última actualización:** 2026-12-10

---

## 1. Puntos de Entrada Rápidos (Para Humanos y Agentes Autónomos)

- **[Guía Universal para Agentes (`AGENTS.md`)](../AGENTS.md)**: Protocolo obligatorio *agents-first*, mapa real de dominios, flujo de modificación y Definition of Done.
- **[Roadmap Maestro — Fuente Única de Verdad (`roadmap/ROADMAP.md`)](roadmap/ROADMAP.md)**: Mapa de las 14 etapas incrementales, protocolo de continuación entre agentes, matriz de riesgos y estimaciones Fibonacci.
- **[Backlog Priorizado Completo (`roadmap/backlog.md`)](roadmap/backlog.md)**: Las 81 tareas individuales (397 Story Points) priorizadas y trazadas.
- **[Catálogo Estructurado de Activos (`generated/asset-catalog.json`)](generated/asset-catalog.json)**: Inventario legible por máquina del estado real del código y de la documentación.

---

## 2. Directorio Completo de Documentación (`docs/`)

### Producto y Posicionamiento (`docs/product/`)
- [`product/vision.md`](product/vision.md) — Visión de KronCode, diferenciadores soberanos, principios innegociables y perfiles de usuario.
- [`product/product_requirements.md`](product/product_requirements.md) — Especificación formal de requisitos funcionales (`MUST`/`SHOULD`/`COULD`) y no funcionales medibles.
- [`product/benchmark.md`](product/benchmark.md) — Benchmark comparativo de 15 plataformas (Antigravity, Codex, Claude Code, Cursor, Windsurf, Cline, Roo Code, Aider, Continue, OpenHands, OpenCode, VS Code, LM Studio, Ollama, Jan) con licencias y fuentes verificadas.
- *Documentos fundacionales conservados (Blandskron AI v1.0):* [`vision_y_alcance.md`](product/vision_y_alcance.md) · [`casos_de_uso_y_personas.md`](product/casos_de_uso_y_personas.md) · [`glosario.md`](product/glosario.md) · [`riesgos.md`](product/riesgos.md).

### Discovery y Diagnóstico (`docs/discovery/`)
- [`discovery/repository_audit.md`](discovery/repository_audit.md) — Auditoría forense 100 % verificada contra código fuente de las 10 apps Django, configuraciones, plantillas, scripts y pruebas, con clasificación `KEEP`/`IMPROVE`/`REFACTOR`/`REPLACE`/`CREATE`/`REMOVE`.
- [`discovery/gap_analysis.md`](discovery/gap_analysis.md) — Análisis de las 12 brechas estructurales y tabla de absorción íntegra de [`SPRINTS.md`](../SPRINTS.md).
- [`discovery/technology_evaluation.md`](discovery/technology_evaluation.md) — Evaluación técnica comparativa del stack (`pywebview`, `PyInstaller --onedir`, `Uvicorn`, `httpx` vs `LiteLLM`, `llama-server`, `Monaco`, `xterm.js`, `Tree-sitter`, `sqlite-vec`, `Agnara`, `KronForge`).

### Arquitectura del Sistema (`docs/architecture/`)
- [`architecture/current_architecture.md`](architecture/current_architecture.md) — Arquitectura real ejecutada hoy en el repositorio antes de iniciar la Etapa 1.
- [`architecture/target_architecture.md`](architecture/target_architecture.md) — Arquitectura objetivo de los 22 subsistemas sobre el monolito modular Django con diagramas Mermaid de componentes, secuencia y despliegue.
- [`architecture/desktop_architecture.md`](architecture/desktop_architecture.md) — Diseño del `Desktop Launcher`, directorios `platformdirs`, `keyring`, ciclo de vida sin procesos huérfanos y priorización multiplataforma.
- [`architecture/inference_architecture.md`](architecture/inference_architecture.md) — Diseño del `Universal Inference Gateway` (BYOM/BYOK/BYOE), contratos de streaming/tool-calling/cancelación, `KronCode Model Manager` y `Hardware Manager` anti-OOM.
- [`architecture/agentic_architecture.md`](architecture/agentic_architecture.md) — Diseño del `Secure Agentic Core` (ciclo de 7 fases), los 4 modos de operación, `Checkpoint Manager`, sistema multiagente de 10 roles, Skills jerárquicas y MCP.
- [`architecture/context_engine.md`](architecture/context_engine.md) — Diseño del entorno IDE (`Monaco` + `xterm.js` offline) y del `Context Engine` incremental (`Tree-sitter` + `FTS5` + `sqlite-vec` + *Context & Privacy Inspector*).

### Seguridad y Privacidad (`docs/security/`)
- [`security/threat_model.md`](security/threat_model.md) — Threat Model completo evaluando 20 vectores de amenaza locales, web, agénticos, GGUF, MCP y supply chain.
- [`security/permission_model.md`](security/permission_model.md) — Especificación del `Permission Engine` determinista, límites honestos de sandboxing por SO y controles soberanos de privacidad.
- [`security/security_requirements.md`](security/security_requirements.md) — Requisitos obligatorios verificables (`SEC-NET`, `SEC-AUTH`, `SEC-WEB`, `SEC-FS`, `SEC-PROC`, `SEC-SEC`, `SEC-SUP`).

### Roadmap, Versiones y Fases Ejecutables (`docs/roadmap/`)
- [`roadmap/ROADMAP.md`](roadmap/ROADMAP.md) — Plan maestro incremental de las 14 etapas y matriz de riesgos.
- [`roadmap/dependency_graph.md`](roadmap/dependency_graph.md) — Grafo de dependencias técnicas, ruta crítica y ventanas de paralelización multiagente sin conflictos.
- [`roadmap/backlog.md`](roadmap/backlog.md) — Backlog completo priorizado (81 tareas · 397 SP).
- [`roadmap/release_plan.md`](roadmap/release_plan.md) — Estrategia de versiones (`Prototipo → Alpha → MVP → Beta → RC → v1.0.0 Estable → v1.1+`).
- **Fases detalladas (`roadmap/phases/`):**
  - [`phase_00_discovery.md`](roadmap/phases/phase_00_discovery.md) · [`phase_01_foundation.md`](roadmap/phases/phase_01_foundation.md) · [`phase_02_desktop.md`](roadmap/phases/phase_02_desktop.md) · [`phase_03_inference.md`](roadmap/phases/phase_03_inference.md) · [`phase_04_models_hardware.md`](roadmap/phases/phase_04_models_hardware.md) · [`phase_05_ide_workspace.md`](roadmap/phases/phase_05_ide_workspace.md) · [`phase_06_context_engine.md`](roadmap/phases/phase_06_context_engine.md) · [`phase_07_agentic_core.md`](roadmap/phases/phase_07_agentic_core.md) · [`phase_08_git_changes.md`](roadmap/phases/phase_08_git_changes.md) · [`phase_09_skills_mcp.md`](roadmap/phases/phase_09_skills_mcp.md) · [`phase_10_multiagent.md`](roadmap/phases/phase_10_multiagent.md) · [`phase_11_advanced_dx.md`](roadmap/phases/phase_11_advanced_dx.md) · [`phase_12_production.md`](roadmap/phases/phase_12_production.md) · [`phase_13_ecosystem.md`](roadmap/phases/phase_13_ecosystem.md)
- *Registro histórico conservado:* [`roadmap/legacy_roadmap_v1.md`](roadmap/legacy_roadmap_v1.md) (Ciclos 0–11 iniciales de Blandskron AI v1.0).

### Calidad y Distribución (`docs/quality/` y `docs/distribution/`)
- [`quality/quality_gates.md`](quality/quality_gates.md) — Los 6 Quality Gates bloqueantes, línea base real vs objetivos medibles y protocolo `KronEval`.
- [`quality/testing_strategy.md`](quality/testing_strategy.md) — Estrategia integral cubriendo las 17 categorías de pruebas automatizadas.
- [`quality/acceptance_criteria.md`](quality/acceptance_criteria.md) — Flujo BLANDSKRON (`Por hacer → En progreso → Presentar → Terminado`) y Definition of Done Global.
- [`distribution/packaging_strategy.md`](distribution/packaging_strategy.md) — Estrategia de compilación `PyInstaller --onedir`, instaladores nativos, firma, notarización, SBOM y CI/CD GitHub Actions.
- [`distribution/compatibility_matrix.md`](distribution/compatibility_matrix.md) — Matriz verificable de sistemas operativos, arquitecturas y aceleradores GPU/CPU.

### Decisiones Arquitectónicas — ADRs (`docs/decisions/`)
- [`ADR-0001`](decisions/ADR-0001-django-monolith.md): Arquitectura de Monolito Django *(Vigente)*.
- [`ADR-0002`](decisions/ADR-0002-local-inference.md): Inferencia Local-First *(Vigente)*.
- [`ADR-0003`](decisions/ADR-0003-gguf-default-format.md): Formato GGUF por Defecto *(Vigente)*.
- [`ADR-0004`](decisions/ADR-0004-controlled-tool-execution.md): Ejecución Controlada de Herramientas *(Reforzado por `ADR-0010`)*.
- [`ADR-0005`](decisions/ADR-0005-worker-process.md): Proceso Worker de Inferencia Independiente *(Evolucionado en `ADR-0008`)*.
- [`ADR-0006`](decisions/ADR-0006-frontend-vendor-and-xss-sanitization.md): Sanitización HTML con DOMPurify y Vendorizado Offline Frontend.
- [`ADR-0007`](decisions/ADR-0007-desktop-architecture-pywebview-uvicorn.md): Arquitectura Desktop con `pywebview`, `Uvicorn`, `platformdirs`, `keyring` y `PyInstaller`.
- [`ADR-0008`](decisions/ADR-0008-universal-inference-gateway-and-llama-server.md): Universal Inference Gateway con `httpx` y Subproceso Supervisado `llama-server`.
- [`ADR-0009`](decisions/ADR-0009-context-engine-treesitter-sqlite-vec.md): Context Engine Incremental con `Tree-sitter`, SQLite `FTS5` y `sqlite-vec`.
- [`ADR-0010`](decisions/ADR-0010-permission-engine-and-safe-checkpoints.md): `Permission Engine` Determinista, Cero `shell=True`, Sandboxing Honesto y Checkpoints Seguros.
- [`ADR-0011`](decisions/ADR-0011-skills-mcp-and-kron-ecosystem.md): Integración Desacoplada con Skills Estándar, MCP y Ecosistema Kron (`KronForge` / `Agnara`).
