# Etapa 0 — Discovery & Architecture

> **Estado de la Etapa:** **Terminado** (`16 SP` / 4 tareas completadas el 2026-12-10)
> **Objetivo de la Etapa:** Auditar el 100 % del repositorio de Blandskron AI, investigar el estado del arte tecnológico, elaborar el modelo de amenazas, definir las decisiones arquitectónicas fundacionales y entregar el roadmap maestro ejecutable hacia **KronCode**.

---

## Épica E0.1 — Auditoría Forense e Investigación Tecnológica
### Historia Técnica H0.1 — Diagnóstico Real del Código y Benchmark Competitivo

#### `KC-00-T01` — Auditoría forense 100 % del repositorio y análisis de brechas
- **Identificador único:** `KC-00-T01`
- **Título:** Auditoría forense 100 % del repositorio y análisis de brechas
- **Descripción:** Inspección íntegra de las 10 apps Django, `config/`, plantillas, CSS/JS, scripts `.ps1`/`.sh`, `skills/`, ADRs y pruebas, contrastando documentación vs ejecución real.
- **Objetivo:** Determinar el estado exacto de implementación, vulnerabilidades activas y clasificación (`KEEP`, `IMPROVE`, `REFACTOR`, `REPLACE`, `CREATE`, `REMOVE`) de cada módulo.
- **Justificación técnica:** Evitar diseñar el roadmap sobre supuestos falsos (como creer que `run_ai_worker`, `channels` o la prohibición de `shell=True` estaban operativos).
- **Estado inicial:** `Terminado` (2026-12-10)
- **Dependencias:** Ninguna.
- **Archivos o componentes afectados:** `docs/discovery/repository_audit.md`, `docs/discovery/gap_analysis.md`, `docs/architecture/current_architecture.md`.
- **Cambios requeridos:** Creación de informes detallados con evidencia línea por línea y trazabilidad de absorción de `SPRINTS.md`.
- **Riesgos:** Omitir vulnerabilidades silenciosas (mitigado revisando el 100 % de los archivos fuente).
- **Consideraciones de seguridad:** Identificadas vulnerabilidades activas `shell=True`, Symlink Escape, XSS en `chat.js`, puenteo de `execute_tool` y credenciales `admin/admin`.
- **Criterios de aceptación:** 100 % de componentes auditados con los 10 puntos exigidos y clasificación justificada.
- **Pruebas requeridas:** Verificación cruzada contra árbol real del repositorio y conteo exacto de tests (`22` tests efectivos).
- **Evidencias esperadas:** Documentos `repository_audit.md`, `gap_analysis.md` y `current_architecture.md`.
- **Definition of Done:** Documentación creada, sin contradicciones con el código vivo y enlazada en índices.
- **Prioridad:** `P0`
- **Story Points:** `5` (`L`)
- **Skills requeridas:** `Software Architect`, `Python/Django Engineer`, `Cybersecurity Engineer`, `QA Engineer`.

#### `KC-00-T02` — Benchmark tecnológico de 15 plataformas y evaluación de stack
- **Identificador único:** `KC-00-T02`
- **Título:** Benchmark tecnológico de 15 plataformas y evaluación de stack
- **Descripción:** Investigación comparativa de Antigravity, Codex, Claude Code, Cursor, Windsurf, Cline, Roo Code, Aider, Continue, OpenHands, OpenCode, VS Code, LM Studio, Ollama y Jan, más evaluación de `Agnara`, `KronForge` y librerías candidatas.
- **Objetivo:** Identificar patrones ganadores, licencias verificadas y seleccionar el stack óptimo respetando a Django como núcleo.
- **Justificación técnica:** Evitar dependencias pesadas (`LiteLLM`, Electron) seleccionando alternativas ligeras y compatibles con `PyInstaller` (`pywebview`, `Uvicorn`, `httpx`, `llama-server`, `Tree-sitter`, `sqlite-vec`).
- **Estado inicial:** `Terminado` (2026-12-10)
- **Dependencias:** Ninguna (paralela a `KC-00-T01`).
- **Archivos o componentes afectados:** `docs/product/vision.md`, `docs/product/product_requirements.md`, `docs/product/benchmark.md`, `docs/discovery/technology_evaluation.md`.
- **Cambios requeridos:** Redacción de matrices comparativas con enlaces oficiales, licencias y clasificación imprescindible vs futuro.
- **Riesgos:** Incompatibilidad de licencias o bloat binario (mitigado verificando licencias BSD/MIT/ISC/Apache-2.0/MPL-2.0).
- **Consideraciones de seguridad:** Investigación de `CVE-2024-34359` (GGUF Jinja SSTI) incorporada al diseño del inspector de modelos.
- **Criterios de aceptación:** Las 15 herramientas y los proyectos del ecosistema Kron evaluados con fuentes y decisiones justificadas.
- **Pruebas requeridas:** Verificación documental de licencias y compatibilidad Python 3.12.
- **Evidencias esperadas:** `benchmark.md`, `technology_evaluation.md`, `vision.md` y `product_requirements.md`.
- **Definition of Done:** Requisitos `MUST`/`SHOULD`/`COULD` trazados hacia la arquitectura objetivo.
- **Prioridad:** `P0`
- **Story Points:** `3` (`M`)
- **Skills requeridas:** `Technical Product Owner`, `AI Engineer`, `Desktop Application Engineer`.

---

## Épica E0.2 — Arquitectura Objetivo, Seguridad y Plan Maestro
### Historia Técnica H0.2 — Diseño de Subsistemas, Threat Model y Roadmap Agents-First

#### `KC-00-T03` — Diseño de arquitectura objetivo, threat model y ADRs 0006–0011
- **Identificador único:** `KC-00-T03`
- **Título:** Diseño de arquitectura objetivo, threat model y ADRs 0006–0011
- **Descripción:** Diseño detallado de los 22 componentes de KronCode, diagramas Mermaid (arquitectura, secuencia, estados, despliegue), threat model de 20 vectores y decisiones arquitectónicas.
- **Objetivo:** Definir contratos claros, fronteras de seguridad y mecanismos honestos de sandboxing multiplataforma sin proliferación innecesaria de apps Django.
- **Justificación técnica:** Garantizar que todos los agentes futuros implementen contra contratos coherentes y seguros desde el día uno.
- **Estado inicial:** `Terminado` (2026-12-10)
- **Dependencias:** `KC-00-T01`, `KC-00-T02`.
- **Archivos o componentes afectados:** `docs/architecture/*.md`, `docs/security/*.md`, `docs/distribution/*.md`, `docs/decisions/ADR-0006*.md` a `ADR-0011*.md`.
- **Cambios requeridos:** Creación de la suite arquitectónica, de seguridad, distribución y 6 nuevos ADRs conservando `ADR-0001` a `ADR-0005`.
- **Riesgos:** Sobreingeniería distribuida (mitigado manteniendo SQLite WAL y monolito Django local con subprocesos supervisados).
- **Consideraciones de seguridad:** Cobertura de los 20 vectores de ataque exigidos y separación estricta entre `cwd` y sandbox real de SO.
- **Criterios de aceptación:** Los 22 componentes documentados con contratos, flujos, diagramas Mermaid válidos y ADRs aceptados.
- **Pruebas requeridas:** Revisión de consistencia entre contratos de `InferenceGateway`, `PermissionEngine`, `ContextEngine` y `DesktopLauncher`.
- **Evidencias esperadas:** Archivos en `docs/architecture/`, `docs/security/`, `docs/distribution/` y `docs/decisions/`.
- **Definition of Done:** Diagramas Mermaid sintácticamente válidos y cero contradicciones con las restricciones del producto.
- **Prioridad:** `P0`
- **Story Points:** `5` (`L`)
- **Skills requeridas:** `Software Architect`, `Agentic AI Architect`, `Cybersecurity Engineer`, `LLM Local Specialist`.

#### `KC-00-T04` — Construcción del roadmap maestro, quality gates y backlog agents-first
- **Identificador único:** `KC-00-T04`
- **Título:** Construcción del roadmap maestro, quality gates y backlog agents-first
- **Descripción:** Estructuración de las 14 etapas incrementales (81 tareas en escala Fibonacci estricta), estrategia de versiones, grafo de dependencias, pistas paralelas, quality gates y sincronización de índices y catálogo.
- **Objetivo:** Entregar una fuente de verdad autoexplicativa para que el próximo agente ejecute `KC-01-T01` sin ambigüedades.
- **Justificación técnica:** Cumplir el protocolo *agents-first & human-friendly* y las reglas de `AGENTS.md`.
- **Estado inicial:** `Terminado` (2026-12-10)
- **Dependencias:** `KC-00-T03`.
- **Archivos o componentes afectados:** `docs/roadmap/ROADMAP.md`, `release_plan.md`, `dependency_graph.md`, `backlog.md`, `docs/roadmap/phases/phase_00*.md` a `phase_13*.md`, `docs/quality/*.md`, `docs/index.md`, `docs/generated/asset-catalog.json`.
- **Cambios requeridos:** Creación completa del árbol documental de planificación y sincronización del catálogo JSON sin alterar código de negocio.
- **Riesgos:** Tareas genéricas o `XXL` sin descomponer (mitigado: 100 % de tareas `<= 8 SP` con los 18 campos obligatorios).
- **Consideraciones de seguridad:** Ninguna modificación sobre código ejecutable ni base de datos durante esta misión de discovery.
- **Criterios de aceptación:** Los 20 entregables finales cubiertos, enlaces verificados y `git status` mostrando únicamente adiciones/actualizaciones documentales.
- **Pruebas requeridas:** Validación JSON de `docs/generated/asset-catalog.json` y verificación de existencia de todas las rutas documentales.
- **Evidencias esperadas:** Árbol completo `docs/` actualizado e informe ejecutivo final.
- **Definition of Done:** Cumple al 100 % las secciones 25, 26, 27, 28 y 29 de la misión.
- **Prioridad:** `P0`
- **Story Points:** `3` (`M`)
- **Skills requeridas:** `Technical Product Owner`, `QA Engineer`, `DevOps Engineer`, `Software Architect`.
