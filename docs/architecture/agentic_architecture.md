# Arquitectura del Motor Agéntico, Multiagente, Skills y MCP — KronCode

> **Documento:** Diseño del Secure Agentic Core, Modos de Operación, Checkpoints, Orquestación Multiagente, Sistema de Skills y Model Context Protocol (MCP)
> **Versión:** 1.0 (Etapa 0 — Discovery & Architecture)
> **Fecha:** 2026-12-10

---

## 1. Ciclo de Vida del `Secure Agentic Core`

El orquestador actual (`apps/agents/orchestrator.py`) evoluciona desde un bucle síncrono unipaso hacia una **máquina de estados asíncrona persistente** ejecutada en el `Runtime Manager`, capaz de completar de extremo a extremo el ciclo de 7 fases:

```mermaid
stateDiagram-v2
    [*] --> COMPRENDER: Solicitud del usuario
    COMPRENDER --> EXPLORAR: Analiza intención, modo activo, skills y restricciones
    EXPLORAR --> PLANIFICAR: Context Engine + herramientas Read-Only (AST, FTS5, Git status)
    PLANIFICAR --> PRESENTAR: Si modo == Ask o Plan (entrega respuesta / artefacto Plan)
    PLANIFICAR --> ESPERANDO_APROBACION_PLAN: Si política exige validar plan antes de mutar
    ESPERANDO_APROBACION_PLAN --> EJECUTAR: Usuario aprueba o ajusta plan
    PLANIFICAR --> EJECUTAR: Modo Agent/Autonomous con plan directo
    EJECUTAR --> ESPERANDO_APROBACION_PASO: PermissionEngine == REQUIRE_APPROVAL
    ESPERANDO_APROBACION_PASO --> EJECUTAR: Aprobado -> CheckpointManager.snapshot() -> Tool
    ESPERANDO_APROBACION_PASO --> PLANIFICAR: Rechazado con feedback humano (re-planifica)
    EJECUTAR --> VALIDAR: Mutación aplicada -> corre tests, linter, compilación o diff check
    VALIDAR --> CORREGIR: Fallo en pruebas o diagnóstico LSP (dentro de presupuesto)
    CORREGIR --> EJECUTAR: Propone parche correctivo focalizado
    VALIDAR --> PRESENTAR: Criterios de aceptación verificados
    EJECUTAR --> PAUSADO_PRESUPUESTO: Límite de iteraciones / tokens / USD alcanzado
    PAUSADO_PRESUPUESTO --> EJECUTAR: Usuario amplía presupuesto
    PAUSADO_PRESUPUESTO --> ROLLBACK: Usuario solicita revertir
    CORREGIR --> ROLLBACK: Fallo irrecuperable y usuario solicita restaurar
    ROLLBACK --> PRESENTAR: Checkpoint restaurado limpiamente
    PRESENTAR --> [*]: Resumen ejecutivo + Diffs + Evidencias de tests + Auditoría
```

---

## 2. Los Cuatro Modos de Operación (Enforcement Técnico Verificable)

> [!CAUTION]
> **Principio de Seguridad Inquebrantable:** Los permisos de cada modo **NUNCA** se delegan únicamente al *system prompt*. El `PermissionEngine` (`apps/tools/permissions.py`) intercepta el 100 % de las llamadas a herramientas en Python y rechaza a nivel de código cualquier operación fuera del contrato del modo activo, incluso si el modelo sufre un *prompt injection*.

| Dimensión Técnica | 1. `Ask Mode` | 2. `Plan Mode` | 3. `Agent Mode` *(Predeterminado IDE)* | 4. `Autonomous Mode` |
|---|---|---|---|---|
| **Propósito** | Conversar, explorar arquitectura, explicar código y diagnosticar dudas. | Investigar a fondo un requerimiento y producir un plan ejecutable verificable sin tocar el código. | Implementar funcionalidades, editar archivos, correr tests y colaborar con supervisión humana. | Ejecutar tareas completas de principio a fin dentro de un entorno aislado con límites preacordados. |
| **Herramientas de Lectura (`list_dir`, `read_file`, `grep`, `symbols`, `git_status`, `git_diff`)** | `ALLOW` (dentro del workspace, excluyendo secretos) | `ALLOW` (dentro del workspace, excluyendo secretos) | `ALLOW` (dentro del workspace, excluyendo secretos) | `ALLOW` (dentro del workspace aislado, excluyendo secretos) |
| **Escritura de Artefacto de Plan (`.kroncode/plans/` / BD)** | `DENY` | `ALLOW` (únicamente en tabla `AgentPlan` / artefacto de sesión) | `ALLOW` | `ALLOW` |
| **Edición / Creación de Archivos en Workspace** | **`DENY` (Hard-blocked)** | **`DENY` (Hard-blocked)** | `ALLOW` o `REQUIRE_APPROVAL` según política del usuario + Checkpoint obligatorio | `ALLOW` sobre worktree/clon aislado + Checkpoint obligatorio |
| **Eliminación de Archivos (`delete_file`)** | **`DENY`** | **`DENY`** | **`REQUIRE_APPROVAL` (Siempre)** | `ALLOW` solo dentro del worktree aislado (reversible) |
| **Ejecución de Comandos (`run_command`, `run_tests`)** | **`DENY`** | **`DENY`** | Comandos seguros de test en allowlist según política; resto **`REQUIRE_APPROVAL`** (`shell=False`) | Solo comandos permitidos dentro de **Sandbox OS / Git Worktree aislado** con timeout y sin red por defecto |
| **Instalación de Dependencias / Operaciones Git Mutantes** | **`DENY`** | **`DENY`** | **`REQUIRE_APPROVAL` (Siempre)** | Restringido a entorno virtual aislado si fue preautorizado explícitamente |
| **Requisito de Plataforma** | Todas | Todas | Todas | **Habilitado solo si el aislamiento (Git Worktree + Sandbox de proceso) pasa el autotest en el SO host** |

---

## 3. Controles de Ejecución, Presupuestos y Checkpoints Seguros

### 3.1 Presupuestos y Resiliencia
Cada `AgentSession` mantiene contadores atómicos verificados antes de cada llamada a inferencia y a herramienta:
- **`max_iterations`:** Tope duro de ciclos de herramientas (ej. 25 en `Agent Mode`, configurable).
- **`max_tokens_budget`:** Suma máxima de `prompt_tokens + completion_tokens` de la sesión.
- **`max_cost_usd`:** Techo económico para proveedores remotos; al llegar al 80 % emite alerta preventiva y al 100 % pausa la sesión antes de enviar la petición HTTP.
- **`loop_detector`:** Si el agente invoca la misma herramienta con argumentos idénticos o recibe el mismo error 3 veces consecutivas, inyecta una directiva de reflexión forzada o pausa para evitar quemar tokens en bucle.
- **Persistencia y Reanudación:** Todo el estado (plan, pasos, checkpoints, mensajes de contexto resumidos) reside en SQLite (`AgentSession`, `AgentPlan`, `AgentStep`, `SessionCheckpoint`). Si la aplicación se cierra a mitad de tarea, al reabrir KronCode las sesiones en curso pasan a estado `paused_recoverable` listas para reanudarse.

### 3.2 `Checkpoint Manager` (Restauración Sin Destruir Cambios del Usuario)
Uno de los mayores defectos del actual `git_restore` es que ejecutar `git restore .` borra cambios previos no confirmados (*dirty working tree*) que el desarrollador humano tenía antes de lanzar al agente.
- **Solución técnica en KronCode:**
  1. Antes de la primera mutación de una sesión (y antes de cada paso mutante), `CheckpointManager` utiliza un **índice Git sombra dedicado** (`GIT_INDEX_FILE = <user_data_dir>/checkpoints/<ws_id>/index` y `GIT_DIR` sombra o backup por bloques SHA-256 si la carpeta no es un repositorio Git) para capturar el **estado exacto previo de cada archivo específico que el agente va a tocar**.
  2. **Rollback por paso o por sesión:** Al deshacer un paso o toda la sesión, `CheckpointManager` restaura exclusivamente los archivos registrados en ese checkpoint a su contenido exacto previo a la intervención del agente, verificando hashes para advertir si el humano editó ese mismo archivo manualmente después del agente.
  3. **Modo Aislado con `git worktree` (para `Autonomous Mode`):** Crea automáticamente un `git worktree` temporal en una rama dedicada `kroncode/auto-<session_id>`, de forma que el agente edita, compila y corre pruebas sin tocar en absoluto los archivos abiertos del desarrollador hasta que este revise el diff completo y pulse *"Integrar cambios"*.

---

## 4. Arquitectura Multiagente Especializada (Escalable desde 1 Modelo Local)

KronCode soporta un catálogo de **10 roles especializados**, diseñados para operar tanto en equipos modestos con **un único modelo GGUF local de 7B–8B** (ejecución secuencial compartiendo el mismo motor en memoria mediante cambio de perfil de contexto/herramientas) como en estaciones avanzadas o configuraciones híbridas (asignando distintos modelos por rol):

| Rol Especializado | Responsabilidad Acotada | Conjunto de Herramientas Permitidas | Modelo Recomendado (Ejemplo Híbrido / Local) |
|---|---|---|---|
| **1. Orchestrator** | Descompone objetivo complejo, delega subtareas a especialistas, consolida resultados y resuelve conflictos. | Delegación interna + Lectura de resumen | Modelo con buen razonamiento (Local 8B–14B+ o Remoto) |
| **2. Architect** | Analiza impacto entre módulos, dependencias, contratos y genera ADRs o diseños. | Solo lectura + Grafo AST (`Context Engine`) | Modelo de contexto amplio |
| **3. Planner** | Construye la lista ordenada de pasos verificables, archivos afectados y pruebas requeridas. | Solo lectura + Escritura de `AgentPlan` | Modelo principal |
| **4. Developer** | Implementa creación/edición de código y parches atómicos siguiendo el plan aprobado. | Lectura + Edición de código (`apply_patch`, `create_file`) | Modelo especializado en código (ej. Qwen2.5-Coder / DeepSeek-Coder GGUF) |
| **5. Reviewer** | Inspecciona el diff generado contra convenciones del proyecto, legibilidad y regresiones lógicas. | Solo lectura + `git_diff` + Diagnósticos LSP | Modelo distinto o pasada crítica independiente |
| **6. Security** | Audita el diff buscando inyecciones, path traversal, secretos expuestos o dependencias riesgosas. | Solo lectura + Escáner de políticas y secretos | Modelo con checklist `SECURITY` |
| **7. QA** | Diseña casos borde, escribe pruebas unitarias/integración y ejecuta `run_tests`. | Lectura + Edición en `tests/` + `run_tests` | Modelo de código |
| **8. DevOps** | Revisa scripts de build, CI/CD, empaquetado y configuraciones de entorno. | Lectura + Edición de configs CI/build (con aprobación) | Modelo de código |
| **9. UX/UI** | Valida plantillas HTML, tokens CSS BLANDSKRON, estados vacíos y accesibilidad ARIA. | Lectura + Edición en `templates/` y `static/` | Modelo principal / multimodal opcional |
| **10. Documentation** | Sincroniza Markdown, docstrings, `CHANGELOG.md` y `asset-catalog.json`. | Lectura + Edición en `docs/` y `.md` | Modelo ligero/rápido |

### Protocolo de Coordinación y Resolución de Conflictos
- **Transferencia de Contexto Compacta (*Structured Handoff*):** Al delegar de `Orchestrator` a `Developer` o `Reviewer`, **no se copia el historial completo de mensajes** (lo cual agotaría la ventana `n_ctx` de un modelo local). Se transfiere un paquete `AgentHandoffPacket` estructurado (`objetivo_subtarea`, `archivos_relevantes`, `restricciones`, `criterios_aceptacion`, `checkpoint_base`).
- **Prevención de colisiones de escritura:** En modo local con 1 GPU/CPU, los subagentes se ejecutan en cola secuencial determinista; cuando se habilite paralelismo con proveedores remotos, un *File Lock Manager* a nivel de sesión impide que dos agentes editen simultáneamente el mismo archivo, serializando o aislando en ramas/worktrees separados.
- **Relación con `Agnara`:** El contrato interno `CapabilityDescriptor` de los agentes y herramientas de KronCode sigue una separación limpia entre lógica de dominio y transporte compatible conceptualmente con `Agnara`, permitiendo incorporar un adaptador opcional hacia `Agnara` en la Etapa 13 sin introducir dependencias obligatorias en el núcleo Python 3.12.

---

## 5. Sistema de Skills, Instrucciones Jerárquicas y MCP (`apps/skills_mcp`)

### 5.1 Compatibilidad y Orden Estricto de Precedencia de Instrucciones
KronCode descubre y ensambla instrucciones respetando un orden jerárquico inmutable donde **ningún archivo externo puede anular la seguridad del sistema**:

1. **Nivel 0 — Políticas Duras del Sistema y `PermissionEngine` *(Máxima Autoridad Inviolable)*:** Reglas en código Python (`Ask`/`Plan`/`Agent`/`Autonomous`, fronteras de workspace, prohibición `shell=True`, exclusión de secretos).
2. **Nivel 1 — Solicitud Explícita y Políticas de Sesión del Usuario:** Restricciones definidas por el desarrollador en la UI de KronCode para la tarea actual.
3. **Nivel 2 — Instrucciones Globales del Usuario en KronCode:** Reglas personales almacenadas en `user_config_dir/global_rules.md` y skills globales activadas.
4. **Nivel 3 — Instrucciones por Subdirectorio Cercano al Archivo Editado:** Archivos `AGENTS.md` (o `CLAUDE.md` / `GEMINI.md` si la compatibilidad multi-estándar está habilitada) ubicados en el subdirectorio específico sobre el que opera la tarea.
5. **Nivel 4 — Instrucciones Raíz del Workspace:** `AGENTS.md` raíz del repositorio, seguido de `CLAUDE.md` y `GEMINI.md` (deduplicados y visibles en el *Context Inspector*).
6. **Nivel 5 — Skills Activadas (`SKILL.md`):** Skills cargadas bajo demanda (desde `.agents/skills/*/SKILL.md`, `skills/*.md`, biblioteca global del usuario o paquetes importados compatibles con **KronForge**).

*Nota de eficiencia de tokens:* Para no saturar modelos GGUF locales, KronCode utiliza **carga progresiva de Skills**: en el prompt base solo inyecta el índice compacto (`nombre` + `descripción` de 1 línea de cada `SKILL.md` activa) y proporciona al agente la herramienta de lectura `activate_skill(skill_id)` (o pre-inyecta el cuerpo completo cuando el usuario selecciona explícitamente la skill con `/skill` en el composer).

### 5.2 Integración con Model Context Protocol (MCP)
- **KronCode como Cliente MCP (Etapa 9):**
  - Soporta servidores locales por **`stdio`** (lanzados por el `Runtime Manager` con `shell=False` y **variables de entorno filtradas por lista blanca**, nunca exponiendo secretos ajenos) y servidores remotos/locales por **`Streamable HTTP / SSE`**.
  - Todas las herramientas descubiertas (`tools/list`) se registran dinámicamente con prefijo `mcp__<servidor>__<tool>` y se clasifican por defecto como **`UNTRUSTED / REQUIRE_APPROVAL`** en el `PermissionEngine` hasta que el usuario configure permisos específicos por herramienta y workspace.
  - Los resultados devueltos por un servidor MCP pasan por `redact_secrets()` y se envuelven como datos externos no confiables para mitigar *indirect prompt injection*.
- **KronCode como Servidor MCP Opcional (Etapa 13 / Futuro):**
  - Diseño preparado para exponer de forma opt-in (desactivada por defecto) capacidades seguras del `Context Engine` (búsqueda AST/símbolos del workspace) hacia otras herramientas locales autorizadas por el usuario.
