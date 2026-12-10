# Etapa 10 — Multi-Agent Intelligence

> **Estado de la Etapa:** `Por hacer` (`21 SP` · 4 tareas · Hito objetivo: `v0.9.5-rc.1`)
> **Objetivo de la Etapa:** Evolucionar el `AgentOrchestrator` para soportar **10 agentes especializados por rol** (`Orchestrator`, `Architect`, `Planner`, `Developer`, `Reviewer`, `Security`, `QA`, `DevOps`, `UX/UI`, `Documentation`) con transferencia compacta de contexto, asignación flexible de distintos modelos por rol y **funcionamiento garantizado con un único modelo local cuando el hardware sea limitado**.

---

## Épica E10.1 — Roles Especializados, Coordinación y Ejecución Heterogénea o Monomodelo
### Historia Técnica H10.1 — Contratos de Especialistas, Cola Adaptativa al Hardware y Revisión Cruzada

#### `KC-10-T01` — Definir contratos de los 10 roles especializados (`Orchestrator` a `Documentation`), herramientas acotadas por rol y `AgentHandoffPacket`
- **Identificador único:** `KC-10-T01`
- **Título:** Definir contratos de los 10 roles especializados (`Orchestrator` a `Documentation`), herramientas acotadas por rol y `AgentHandoffPacket`
- **Descripción:** Crear `apps/agents/multiagent/roles.py` y `handoff.py`: define las especificaciones declarativas de los 10 roles (`Orchestrator`, `Architect`, `Planner`, `Developer`, `Reviewer`, `Security`, `QA`, `DevOps`, `UX/UI`, `Documentation`), restringiendo a nivel de `PermissionEngine` qué subconjunto de herramientas y rutas puede usar cada rol (ej. `Reviewer` y `Security` son estrictamente `R0 Read-Only`; `Documentation` solo edita `.md`/`docs/` y catálogos; `QA` prioriza `tests/` y `run_tests`), y define el esquema Pydantic `AgentHandoffPacket` para transferir contexto compacto sin clonar historiales completos.
- **Objetivo:** Evitar agentes todólogos propensos a perder el foco y garantizar separación de responsabilidades (*principle of least privilege* entre agentes).
- **Justificación técnica:** En modelos locales de 7B–14B, reducir las herramientas expuestas de 25 a las 5 específicas del rol aumenta drásticamente la precisión del Tool Calling y ahorra tokens de sistema.
- **Estado inicial:** `Por hacer`
- **Dependencias:** `KC-07-T04` (paralelizable con Etapa 9 y Etapa 11).
- **Archivos o componentes afectados:** `apps/agents/multiagent/__init__.py`, `apps/agents/multiagent/roles.py`, `apps/agents/multiagent/handoff.py`, `apps/agents/tests/test_multiagent_roles.py`.
- **Cambios requeridos:** Registro de los 10 perfiles, intersección automática `effective_permission = min(session_mode_policy, role_tool_scope)` y serializador compacto `AgentHandoffPacket`.
- **Riesgos:** Sobre-restringir a `Developer` cuando necesite ajustar un test junto al código (incluir lectura global del workspace y escritura en código/tests dentro de las rutas asignadas en el handoff).
- **Consideraciones de seguridad:** Ningún subagente delegado puede adquirir permisos mayores que los otorgados a la `AgentSession` padre.
- **Criterios de aceptación:** Los 10 roles están definidos con herramientas acotadas verificadas por `PermissionEngine` y `AgentHandoffPacket` serializa objetivos/archivos/criterios en < 1.000 tokens.
- **Pruebas requeridas:** Tests verificando que `Reviewer`/`Security` no puedan invocar `apply_patch` ni siquiera en `Agent Mode`, y que ningún subagente supere permisos del padre.
- **Evidencias esperadas:** `pytest apps/agents/tests/test_multiagent_roles.py` en verde.
- **Definition of Done:** Cumple Sección 14 y `DoD-01` a `DoD-10`.
- **Prioridad:** `P1`
- **Story Points:** `5` (`L`)
- **Skills requeridas:** `Agentic AI Architect`, `Cybersecurity Engineer`.

#### `KC-10-T02` — Motor de delegación, cola secuencial para hardware de 1 solo modelo GGUF y paralelismo seguro con *File Lock Manager* / worktrees
- **Identificador único:** `KC-10-T02`
- **Título:** Motor de delegación, cola secuencial para hardware de 1 solo modelo GGUF y paralelismo seguro con *File Lock Manager* / worktrees
- **Descripción:** Implementar `apps/agents/multiagent/coordinator.py` y `file_locks.py`: permite al `Orchestrator` descomponer una tarea en un DAG de subtareas asignadas a especialistas; consulta a `HardwareManager`/`InferenceGateway` para elegir estrategia de ejecución: **Modo Secuencial Compartido** (cuando solo hay 1 modelo GGUF local cargado en VRAM/RAM: reutiliza el mismo proceso `llama-server` en memoria cambiando únicamente el `system_prompt` y el filtro de tools por turno, con **0 MB de sobrecarga adicional**) o **Modo Paralelo Controlado** (cuando se usan proveedores con concurrencia soportada y subtareas de solo lectura o con rutas disjuntas bloqueadas por `FileLockManager`).
- **Objetivo:** Cumplir el requisito crítico de que el sistema multiagente funcione fluidamente incluso con un único modelo local en hardware modesto, sin colisiones de escritura.
- **Justificación técnica:** Cargar 3 modelos GGUF simultáneamente en una laptop de 16 GB causaría OOM inmediato; el cambio lógico de rol sobre el mismo motor cargado ofrece los beneficios cognitivos de revisión multi-perspectiva con huella de memoria de 1 solo modelo.
- **Estado inicial:** `Por hacer`
- **Dependencias:** `KC-10-T01`, `KC-08-T01`.
- **Archivos o componentes afectados:** `apps/agents/multiagent/coordinator.py`, `apps/agents/multiagent/file_locks.py`, `apps/agents/models.py` (`parent_session` / `agent_role` en `AgentStep`), `apps/agents/tests/test_multiagent_coordinator.py`.
- **Cambios requeridos:** Ejecutor DAG de subtareas, `FileLockManager` en memoria/SQLite con detección de solapamiento de archivos, propagación de presupuesto compartido del padre hacia los hijos (la suma de tokens/USD de todos los subagentes nunca puede exceder el presupuesto total de la sesión padre).
- **Riesgos:** Deadlocks entre dos subagentes esperando el mismo archivo (imponer adquisición ordenada lexicográfica de locks o serialización automática si hay intersección de archivos objetivo).
- **Consideraciones de seguridad:** Presupuesto global compartido estricto para impedir multiplicación descontrolada de costos o bucles recursivos de delegación (`max_delegation_depth = 1`: solo `Orchestrator` delega a especialistas; un especialista no crea sub-enjambres recursivos infinitos).
- **Criterios de aceptación:** Ejecuta un flujo completo `Orchestrator → Planner → Developer → Reviewer + QA` tanto usando **1 único backend local** (0 recargas de modelo) como con ejecución paralela de `Reviewer` + `Security` sin colisiones y respetando el presupuesto total de la sesión.
- **Pruebas requeridas:** Tests de ejecución monomodelo secuencial, paralelismo read-only, prevención de colisión en `FileLockManager` y techo de presupuesto compartido.
- **Evidencias esperadas:** `pytest apps/agents/tests/test_multiagent_coordinator.py` en verde.
- **Definition of Done:** Cumple Sección 14 y `DoD-01` a `DoD-10`.
- **Prioridad:** `P1`
- **Story Points:** `8` (`XL`)
- **Skills requeridas:** `Agentic AI Architect`, `Software Architect`, `Python/Django Engineer`.

#### `KC-10-T03` — Asignación flexible de modelos distintos por rol de agente y pipeline automático de revisión cruzada (`Developer → Reviewer/Security/QA`)
- **Identificador único:** `KC-10-T03`
- **Título:** Asignación flexible de modelos distintos por rol de agente y pipeline automático de revisión cruzada (`Developer → Reviewer/Security/QA`)
- **Descripción:** Extender `RoleModelBinding` en `apps/models_registry` y `InferenceGateway` para permitir mapear opcionalmente cada uno de los 10 roles a un modelo específico (con herencia limpia hacia el modelo `Coding Agent` predeterminado cuando no se personalice), e implementar el pipeline verificador post-ejecución donde `Reviewer`, `Security` y `QA` evalúan el diff generado por `Developer` emitiendo veredicto estructurado (`APPROVED` o `CHANGES_REQUESTED` con hallazgos accionables por archivo:línea) antes de pasar a `PRESENTAR`.
- **Objetivo:** Elevar la tasa de éxito de tareas agénticas detectando bugs, omisiones de tests o fallos de seguridad antes de entregárselos al desarrollador humano.
- **Justificación técnica:** La separación entre modelo generador y pasada crítica de revisión reduce drásticamente errores de regresión y alucinaciones.
- **Estado inicial:** `Por hacer`
- **Dependencias:** `KC-10-T02`, `KC-04-T05`.
- **Archivos o componentes afectados:** `apps/models_registry/models.py`, `apps/inference/gateway.py`, `apps/agents/multiagent/review_pipeline.py`, `apps/agents/tests/test_cross_review_pipeline.py`.
- **Cambios requeridos:** Herencia jerárquica de binding de modelos (`Rol específico → Rol general Agent → Modelo activo global`) y bucle acotado de corrección tras `CHANGES_REQUESTED` (máximo 2 rondas internas).
- **Riesgos:** Si el usuario asigna dos modelos GGUF locales distintos que no caben juntos en VRAM, el `ModelManager` realiza *hot-swap* secuencial controlado advirtiendo en UI el tiempo extra de intercambio, o recomienda usar el mismo GGUF en memoria.
- **Consideraciones de seguridad:** Si el workspace es `STRICT_LOCAL_ONLY`, ningún rol secundario (`Architect` o `Reviewer`) puede vincularse a un proveedor remoto.
- **Criterios de aceptación:** Soporta configuración monomodelo y heterogénea; cuando `Security` o `QA` rechaza un parche con un defecto detectado, `Developer` recibe el hallazgo exacto y lo corrige dentro del presupuesto.
- **Pruebas requeridas:** Tests del pipeline de revisión cruzada, herencia de modelos por rol y respeto a `STRICT_LOCAL_ONLY`.
- **Evidencias esperadas:** `pytest apps/agents/tests/test_cross_review_pipeline.py` en verde.
- **Definition of Done:** Cumple `DoD-01` a `DoD-10`.
- **Prioridad:** `P2`
- **Story Points:** `5` (`L`)
- **Skills requeridas:** `Agentic AI Architect`, `AI Engineer`, `QA Engineer`.

#### `KC-10-T04` — Vista de topología y supervisión multiagente en el Panel Agéntico (trazabilidad por subagente, costos desglosados y resolución de conflictos)
- **Identificador único:** `KC-10-T04`
- **Título:** Vista de topología y supervisión multiagente en el Panel Agéntico (trazabilidad por subagente, costos desglosados y resolución de conflictos)
- **Descripción:** Actualizar el Panel Agéntico (`static/js/ide/agent-panel.js`) y el **Model Manager** para visualizar en vivo qué agente especialista está actuando en cada paso (badge de rol e icono SVG), filtrar la línea de tiempo por rol, inspeccionar los paquetes `AgentHandoffPacket`, ver el desglose de tokens/tiempo/costo por agente y configurar la matriz de asignación `Rol ↔ Modelo` (con preset de 1 clic *"Modo Ligero Monomodelo"* para equipos con poca RAM).
- **Objetivo:** Hacer completamente comprensible y controlable la actividad multiagente sin cajas negras.
- **Justificación técnica:** Mantiene la regla de honestidad visual del sistema de diseño BLANDSKRON.
- **Estado inicial:** `Por hacer`
- **Dependencias:** `KC-10-T03`, `KC-07-T07`.
- **Archivos o componentes afectados:** `static/js/ide/agent-panel.js`, `templates/ide/partials/_agent_panel.html`, `templates/models_registry/roles_tab.html`, `tests/e2e/test_multiagent_ui.py`.
- **Cambios requeridos:** Tarjetas agrupadas por delegación de subagente, badges semánticos de veredicto (`Reviewer`, `Security`, `QA`) y preset monomodelo.
- **Riesgos:** Saturación visual en pantallas pequeñas (colapsar automáticamente los pasos internos de subagentes ya completados mostrando su resumen y veredicto).
- **Consideraciones de seguridad:** Toda salida de subagentes saneada con `DOMPurify`.
- **Criterios de aceptación:** El usuario distingue claramente las intervenciones de cada rol, sus veredictos, consumo individual y puede activar/desactivar el modo multiagente o fijar el preset monomodelo en 1 clic.
- **Pruebas requeridas:** Test E2E de sesión multiagente verificando renderizado de roles, veredictos y desglose de métricas.
- **Evidencias esperadas:** `pytest tests/e2e/test_multiagent_ui.py` en verde.
- **Definition of Done:** Cumple `DoD-01` a `DoD-10`.
- **Prioridad:** `P2`
- **Story Points:** `3` (`M`)
- **Skills requeridas:** `UX/UI Engineer`, `Agentic AI Architect`.
