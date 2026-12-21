# Etapa 7 — Secure Agentic Core

> **Estado de la Etapa:** `Terminado` (`0 SP` pendientes · 0 tareas pendientes · Hito objetivo: `v0.7.0-beta.2`)
> **Objetivo de la Etapa:** Construir el motor agéntico autónomo y supervisable de KronCode (`ADR-0010`), implementando el `PermissionEngine` determinista en código, los **4 modos de operación** (`Ask`, `Plan`, `Agent`, `Autonomous`), el ciclo asíncrono completo de 7 fases fuera del hilo HTTP, herramientas de parcheo precisas, `CheckpointManager` con rollback no destructivo, presupuestos duros y sandboxing honesto de procesos por sistema operativo.

---

## Épica E7.1 — Gobernanza en Código, Herramientas Precisas y Checkpoints Seguros
### Historia Técnica H7.1 — Permission Engine, Catálogo Expandido de Tools y Rollback No Destructivo

#### `KC-07-T01` — Construir `PermissionEngine` determinista en código y enforcement estricto de los 4 modos (`Ask`, `Plan`, `Agent`, `Autonomous`)
- **Identificador único:** `KC-07-T01`
- **Título:** Construir `PermissionEngine` determinista en código y enforcement estricto de los 4 modos (`Ask`, `Plan`, `Agent`, `Autonomous`)
- **Descripción:** Implementar `apps/tools/permissions.py` (`PermissionEngine`, `OperationMode`, `PermissionPolicy`, `PermissionDecision`) según `docs/security/permission_model.md`: evalúa en Python cada invocación `(session_mode, workspace_policy, tool_risk_level, canonical_paths, executable_argv, network_flag)` devolviendo `ALLOW`, `REQUIRE_APPROVAL` o `DENY` inapelable. Bloquea por código toda escritura/ejecución en `Ask Mode` y `Plan Mode` (permitiendo en `Plan Mode` únicamente persistir el artefacto estructurado `AgentPlan`), gobierna aprobaciones granulares por workspace/herramienta en `Agent Mode` y verifica elegibilidad de aislamiento antes de permitir `Autonomous Mode`.
- **Objetivo:** Garantizar que la seguridad y los modos de operación sean leyes verificables en Python y jamás sugerencias vulnerables en el prompt.
- **Justificación técnica:** Cumple las Secciones 12, 13 y 17 (`ADR-0010`).
- **Estado:** `Terminado`
- **Dependencias:** `KC-01-T01`, `KC-01-T02`.
- **Archivos o componentes afectados:** `apps/tools/permissions.py`, `apps/tools/registry.py`, `apps/projects/models.py` (política de permisos por workspace), `tests/security/test_permission_engine.py`.
- **Cambios requeridos:** Integración obligatoria dentro de `ToolRegistry.execute_tool()`; registro en `AuditEngine` de toda decisión (`ALLOWED`, `APPROVAL_REQUESTED`, `DENIED`).
- **Riesgos:** Ninguno funcional si la matriz de herramientas está tipada con su `RiskLevel` (`R0` a `R5`).
- **Consideraciones de seguridad:** `Fail-closed` estricto: cualquier herramienta no registrada o sin clasificación de riesgo explícita recibe `DENY` automático.
- **Criterios de aceptación:** `100 %` de herramientas mutantes o de comandos son rechazadas con `PermissionDeniedError` auditado en `Ask` y `Plan`; comandos envolventes de shell (`cmd /c`, `powershell -c`, `sh -c`) y escrituras en `.git/hooks` son bloqueados según matriz `R4`/`R5`.
- **Pruebas requeridas:** Matriz exhaustiva de pruebas combinando los 4 modos × niveles `R0..R5` × rutas válidas/inválidas/sensibles.
- **Evidencias esperadas:** `pytest tests/security/test_permission_engine.py` al 100 %.
- **Definition of Done:** Cumple `RF-AGT-02`, `ADR-0010` y `DoD-01` a `DoD-10`.
- **Prioridad:** `P0`
- **Story Points:** `8` (`XL`)
- **Skills requeridas:** `Cybersecurity Engineer`, `Agentic AI Architect`, `Python/Django Engineer`.

##### Evidencias de KC-07-T01

- `python manage.py test tests.security.test_permission_engine --noinput` pasó las 12 pruebas sin omisiones. La matriz cubre 144 combinaciones. En Windows se usaron junctions NTFS para comprobar tanto escapes del workspace como alias de la configuración Git.
- `python manage.py test --noinput` completó 542 pruebas sin fallos, con 14 omisiones. Una de ellas correspondía a la creación de enlaces simbólicos en Windows y quedó cubierta en la ejecución específica posterior con junctions.
- `python tests/smoke/ui_quality.py --modules ../KronDesignSystem/node_modules` pasó 472 combinaciones y 28 flujos sin fallos. `python .agents/skills/kron-design-system/scripts/kds.py check` pasó.
- En una base temporal se aplicaron las migraciones, se revirtieron agents a 0002, audit a 0002 y projects a 0004 y se aplicaron de nuevo. No quedaron cambios de esquema pendientes.
- [Alcance operativo y límites de aislamiento](../../security/permission_model.md). Autonomous sigue deshabilitado. La selección visual de modos se mantiene en el panel previsto para una tarea posterior.

#### `KC-07-T02` — Ampliar catálogo seguro de herramientas tipadas (`create_file`, `apply_patch`, `delete_file`, `glob_files`, `search_symbols`, `diagnostics`)
- **Identificador único:** `KC-07-T02`
- **Título:** Ampliar catálogo seguro de herramientas tipadas (`create_file`, `apply_patch`, `delete_file`, `glob_files`, `search_symbols`, `diagnostics`)
- **Descripción:** Expandir `apps/tools/builtins.py` organizándolo modularmente en `apps/tools/catalog/` (`filesystem.py`, `code_intel.py`, `execution.py`, `planning.py`): lectura por rangos de líneas (`start_line`/`end_line`), `glob_files`, `search_symbols` y `get_file_outline` (conectados al `Context Engine`), `create_file` atómico, `apply_patch` multi-bloque con tolerancia controlada de indentación y previsualización unified diff (`dry_run`), `delete_file` (siempre `R4 REQUIRE_APPROVAL`), `install_dependencies` (`R4 REQUIRE_APPROVAL`, detectando `venv` del proyecto con `shell=False`), `run_linter_or_build` y `write_plan`.
- **Objetivo:** Dotar al agente de herramientas quirúrgicas para comprender, planificar, refactorizar, compilar y validar software real sin recurrir a comandos arbitrarios de consola.
- **Justificación técnica:** Con solo 9 herramientas básicas (sin `create_file`, sin `search_symbols` ni `apply_patch` multi-hunk), el agente actual falla en refactorizaciones medianas.
- **Estado:** `Terminado`
- **Dependencias:** `KC-05-T02`, `KC-06-T03`.
- **Archivos o componentes afectados:** `apps/tools/catalog/*.py`, `apps/tools/builtins.py` (re-export retrocompatible), `apps/tools/tests/test_catalog_tools.py`.
- **Cambios requeridos:** Esquemas Pydantic v2 claros y concisos (optimizados en tokens para modelos locales), previsualización de diff unificado en toda mutación de archivos y límites de tamaño de salida para no saturar el contexto.
- **Riesgos:** Parches con líneas de contexto ligeramente desplazadas por modelos locales 7B (implementar búsqueda difusa acotada por líneas cercanas solo si la coincidencia sigue siendo única e inequívoca; si es ambigua, devolver error claro con las líneas actuales reales).
- **Consideraciones de seguridad:** Todas las herramientas usan `CanonicalPathGuard`, `shell=False`, timeouts duros y clasificación `RiskLevel`.
- **Criterios de aceptación:** El catálogo completo genera JSON Schemas válidos, ejecuta `dry_run` produciendo diffs exactos sin tocar el disco y aplica mutaciones atómicas verificadas.
- **Pruebas requeridas:** Tests unitarios para cada herramienta nueva (casos felices, ambigüedad de parche, archivos binarios, timeouts y validación Pydantic).
- **Evidencias esperadas:** `pytest apps/tools/tests/test_catalog_tools.py` en verde.
- **Definition of Done:** Cumple `DoD-01` a `DoD-10`.
- **Prioridad:** `P0`
- **Story Points:** `5` (`L`)
- **Skills requeridas:** `Agentic AI Architect`, `Python/Django Engineer`.

##### Evidencias de KC-07-T02

- El registro contiene 19 herramientas. Las cuatro operaciones de edición de texto comparten la vista previa y verifican el original y la propuesta antes de escribir. El catálogo conserva las importaciones públicas de `apps.tools.builtins`.
- `python manage.py test apps.tools.tests.test_catalog_tools --noinput` pasó 15 de 15 casos con el ejecutor de Django. Las pruebas originales siguen en `apps/tools/tests/test_existing_tools.py`.
- `python manage.py test --noinput` completó 557 pruebas con 13 omisiones y cero fallos. `python manage.py makemigrations --dry-run --check` no detectó cambios.
- `python tests/smoke/ui_quality.py --modules ../KronDesignSystem/node_modules` pasó 472 combinaciones y 28 flujos sin fallos. `python .agents/skills/kron-design-system/scripts/kds.py check` pasó.
- Se verificó la compilación de un archivo Python en un entorno virtual temporal sin pip. Los casos de instalación de wheels locales y análisis con Ruff simularon el subproceso. No se instalaron paquetes. Consulta los [límites de ejecución](../../security/permission_model.md).

#### `KC-07-T03` — Construir `CheckpointManager` no destructivo (índice Git sombra por archivo + `git worktree` aislado) con rollback atómico
- **Identificador único:** `KC-07-T03`
- **Título:** Construir `CheckpointManager` no destructivo (índice Git sombra por archivo + `git worktree` aislado) con rollback atómico
- **Descripción:** Implementar `apps/agents/checkpoints.py` y modelo `SessionCheckpoint`: antes de aplicar cualquier creación, edición o eliminación de archivo por el agente, almacena de forma direccionada por contenido (`SHA-256` blob store comprimido en `user_data_dir/checkpoints/<ws_uuid>/` o árbol Git sombra) el estado previo exacto de cada ruta afectada; permite **revertir un paso individual o toda la sesión** restaurando únicamente los archivos modificados por el agente **sin tocar ni destruir ediciones locales previas no confirmadas (*unstaged*) del desarrollador humano**, advirtiendo si el humano editó posteriormente esas mismas líneas; e incluye creación/limpieza de `git worktree` aislado para `Autonomous Mode`.
- **Objetivo:** Garantizar reversibilidad 100 % segura ante cualquier error del agente (`RF-AGT-03`, `RSK-07`).
- **Justificación técnica:** Ejecutar `git restore .` destruye el trabajo previo del desarrollador; el `CheckpointManager` por blobs previos funciona incluso en carpetas que aún no han inicializado Git y jamás borra archivos ajenos a la sesión del agente.
- **Estado:** `Terminado`
- **Dependencias:** `KC-05-T02`.
- **Archivos o componentes afectados:** `apps/agents/checkpoints.py`, `apps/agents/models.py`, `apps/agents/migrations/0002_*.py`, `apps/agents/tests/test_checkpoints.py`.
- **Cambios requeridos:** Captura pre-imagen (`existed_before: bool`, `sha256_before`, `mode_before`) y post-imagen (`sha256_after`), restauración atómica en orden inverso y gestor de `git worktree` efímero.
- **Riesgos:** Si el agente creó un archivo nuevo (`existed_before=False`), el rollback debe eliminarlo limpiamente (y limpiar directorios padres vacíos creados en ese paso) únicamente si su hash coincide con `sha256_after` (o tras confirmación si el usuario lo editó después).
- **Consideraciones de seguridad:** Los blobs de checkpoint se guardan en `user_data_dir/checkpoints/` con permisos `0o700` y se purgan según política de retención configurable.
- **Criterios de aceptación:** Dado un workspace con `archivo_usuario.py` modificado sin commit por el humano, si el agente modifica `archivo_agente.py`, crea `nuevo.py` y edita otro bloque, hacer Rollback de la sesión deja `archivo_agente.py` en su estado original, borra `nuevo.py` y conserva **intacto** `archivo_usuario.py`.
- **Pruebas requeridas:** Pruebas con árbol Git sucio (*dirty working tree*), workspace sin Git, rollback parcial de un paso, rollback completo de sesión y detección de edición humana posterior.
- **Evidencias esperadas:** `pytest apps/agents/tests/test_checkpoints.py` pasando al 100 %.
- **Definition of Done:** Cumple `RF-AGT-03`, `ADR-0010` y `DoD-01` a `DoD-10`.
- **Prioridad:** `P0`
- **Story Points:** `8` (`XL`)
- **Skills requeridas:** `Software Architect`, `Python/Django Engineer`, `Cybersecurity Engineer`.

##### Evidencias de KC-07-T03

- `apps/agents/checkpoints.py` guarda el contenido anterior y posterior de cada archivo en `<datos>/checkpoints/<id del workspace>/`, comprimido y direccionado por SHA-256, con carpetas `0o700`. `SessionCheckpoint` (migración `0004`) enlaza cada registro con su sesión y su paso. El registro se crea antes de escribir y se descarta si la escritura falla. Sólo las herramientas del agente con sesión crean checkpoints; las ediciones del editor no.
- La reversión comprueba todos los archivos antes de escribir. Si alguno cambió después del agente, no toca ninguno e informa el conflicto con el diff entre la versión del agente y la actual. Con confirmación (`force=True`), guarda primero la versión de la persona en el almacén. Si falla una escritura a mitad, devuelve los archivos ya escritos a su estado. Permite revertir la sesión, un paso o desde un paso hasta el final.
- El aviso de edición posterior se calcula por archivo, no por línea: cualquier cambio en un archivo tocado por el agente bloquea su reversión sin confirmación. `create_file` exige que la carpeta exista, así que la reversión no elimina carpetas.
- `create_worktree()` y `remove_worktree()` crean y eliminan un `git worktree` desacoplado de HEAD en `<datos>/worktrees/`, sin hooks ni fsmonitor y con `shell=False`. Autonomous sigue deshabilitado, así que nada los usa todavía. `CheckpointManager.purge()` aplica la retención (`KRONCODE_CHECKPOINT_RETENTION_DAYS`, 30 días por defecto), pero aún no se ejecuta de forma programada.
- `python manage.py test apps.agents.tests.test_checkpoints --noinput` pasó 18 de 18 casos en Windows con Git 2.54: árbol Git sucio, workspace sin Git, reversión de un paso, desde un paso y de la sesión, edición humana posterior, archivo eliminado y recreado, fallo parcial, blob dañado, retención, paso de otra sesión, vista de aprobación y worktree. Las comprobaciones de permisos POSIX se omiten en Windows.
- `python manage.py test --noinput` completó 575 pruebas con 13 omisiones y cero fallos. `python manage.py makemigrations --dry-run --check` no detectó cambios. No hay cambios visibles: la reversión desde la interfaz corresponde a `KC-07-T07`.

---

## Épica E7.2 — Máquina de Estados Asíncrona, Presupuestos, Sandboxing y Panel UI
### Historia Técnica H7.2 — Ciclo Agéntico de 7 Fases en Segundo Plano y Supervisión Interactiva

#### `KC-07-T04` — Rediseñar `AgentOrchestrator` asíncrono en worker con máquina de estados de 7 fases, persistencia y reanudación de sesiones
- **Identificador único:** `KC-07-T04`
- **Título:** Rediseñar `AgentOrchestrator` asíncrono en worker con máquina de estados de 7 fases, persistencia y reanudación de sesiones
- **Descripción:** Reescribir `apps/agents/orchestrator.py` (cerrando Sprints 14.1, 15.1 y 15.2) como un motor asíncrono ejecutado fuera de la petición HTTP por el `Runtime Manager`: implementa la máquina de estados `COMPRENDER → EXPLORAR → PLANIFICAR → EJECUTAR → VALIDAR → CORREGIR → PRESENTAR`, consume `ContextEngine` + `InferenceGateway` + `PermissionEngine` + `CheckpointManager`, emite eventos SSE en tiempo real (`phase_changed`, `thought_delta`, `plan_updated`, `tool_proposed`, `tool_executed`, `validation_result`, `session_completed`), soporta **aprobar o rechazar individualmente cada paso** (re-planificando con el motivo del rechazo del usuario) y permite reanudar sesiones interrumpidas tras reiniciar KronCode. Unifica además el uso opcional de herramientas en conversaciones de chat según el modo elegido (`Ask` / `Plan` / `Agent`).
- **Objetivo:** Convertir al agente en un ingeniero colaborador autónomo, fluido, no bloqueante y auditable.
- **Justificación técnica:** El bucle síncrono actual congela las peticiones HTTP, carece de fases de validación/corrección y no permite rechazar un paso sin abortar todo.
- **Estado:** `Terminado`
- **Dependencias:** `KC-03-T05`, `KC-06-T06`, `KC-07-T01`, `KC-07-T02`, `KC-07-T03`.
- **Archivos o componentes afectados:** `apps/agents/orchestrator.py`, `apps/agents/state_machine.py`, `apps/agents/models.py`, `apps/agents/views.py`, `apps/agents/urls.py`, `apps/agents/tests/test_orchestrator_async.py`.
- **Cambios requeridos:** Modelos `AgentPlan` y enriquecimiento de `AgentStep` (`phase`, `status`, `rejection_feedback`, `duration_ms`, `tokens_used`, `checkpoint_id`, `error_code`); cola asíncrona con control de concurrencia por workspace (evita que dos sesiones mutantes pisen el mismo workspace a la vez).
- **Riesgos:** Condiciones de carrera al aprobar/cancelar mientras el worker escribe (usar transiciones atómicas de estado en SQLite WAL).
- **Consideraciones de seguridad:** Ningún paso rechazado se aplica en disco; al iniciar la aplicación, cualquier sesión que hubiera quedado en `running` por apagado súbito pasa limpiamente a `paused_recoverable` sin auto-ejecutar acciones mutantes sin confirmación.
- **Criterios de aceptación:** El agente completa de forma asíncrona el ciclo completo (explora → genera plan → edita archivo con checkpoint → ejecuta `run_tests` → detecta fallo simulado → corrige → vuelve a pasar tests → presenta evidencias) transmitiendo progreso en vivo sin recargar la página; soporta rechazo de paso con replanificación y reanudación tras reinicio.
- **Pruebas requeridas:** Pruebas de integración extremo a extremo con `DeterministicMockAdapter` simulando éxito directo, ciclo fallo-corrección de test, rechazo humano de un paso y recuperación post-reinicio.
- **Evidencias esperadas:** `pytest apps/agents/tests/test_orchestrator_async.py` en verde.
- **Definition of Done:** Cumple `RF-AGT-01` a `RF-AGT-03` y `DoD-01` a `DoD-10`.
- **Prioridad:** `P0`
- **Story Points:** `8` (`XL`)
- **Skills requeridas:** `Agentic AI Architect`, `Python/Django Engineer`, `AI Engineer`.

##### Evidencias de KC-07-T04

- `apps/agents/runner.py` (`AgentRunner`) ejecuta cada sesión en un hilo de fondo del proceso de KronCode, como las descargas. Así el agente comparte el modelo local cargado con el chat en lugar de cargar otra copia en el worker de `run_ai_worker`. Crear, aprobar, rechazar y reanudar sólo cambian el estado y encolan. Una sesión `Agent` o `Autonomous` ocupa su workspace mientras trabaja; las demás esperan `En cola`.
- `apps/agents/state_machine.py` define las 7 fases y sus transiciones. El código decide la fase según la herramienta y el resultado, y cada cambio es un `UPDATE` condicional. Tres correcciones fallidas seguidas detienen la sesión. La migración `0005` añade fase, correcciones y contexto a `AgentSession`; fase, estado, motivo de rechazo, duración, tokens y código de error a `AgentStep`; y el modelo `AgentEvent`. El checkpoint de cada paso se enlaza desde `SessionCheckpoint.step`, sin columna `checkpoint_id`. La migración deja en pausa las sesiones `running` anteriores y marca como pendientes sus pasos sin aprobar.
- `GET /agents/<pk>/events/` transmite por SSE los eventos persistidos desde `Last-Event-ID`. La página de la sesión muestra fase y estado de cada paso, permite rechazar con comentario y reanudar, y ya no tiene el botón de siguiente iteración. Todavía no consume el SSE: el panel en vivo es `KC-07-T07`.
- Al arrancar, la primera petición del agente deja en pausa las sesiones activas. Un paso aprobado sin ejecutar vuelve a pedir aprobación y uno a medias queda con error `interrupted`.
- **Fuera de esta entrega:** el uso de herramientas y modos dentro del chat (Ask/Plan/Agent en conversaciones) no se implementó. El chat sigue sin herramientas.
- `python manage.py test apps.agents.tests.test_orchestrator_async --noinput` pasó 15 de 15 casos con `DeterministicMockAdapter` servido por el `InferenceGateway` real. Cubren el ciclo completo con fallo y corrección de pruebas, el rechazo con replanificación, la recuperación tras reinicio y su reanudación, el modo Plan, el error del modelo, el límite de iteraciones, el bloqueo por workspace, la redacción del pensamiento en streaming, la repetición SSE desde un evento y el worker en un hilo real. La salida de `run_tests` se simuló para provocar el fallo.
- `python manage.py test --noinput` completó 590 pruebas con 13 omisiones y cero fallos. `python manage.py makemigrations --dry-run --check` no detectó cambios. `kds.py check` pasó. `python tests/smoke/ui_quality.py --modules ../KronDesignSystem/node_modules` pasó 480 combinaciones y 28 flujos sin fallos, con la nueva pantalla de sesión en pausa.

#### `KC-07-T05` — Controles de presupuestos duros (tokens, iteraciones, USD), timeouts, cancelación cooperativa y detector de bucles
- **Identificador único:** `KC-07-T05`
- **Título:** Controles de presupuestos duros (tokens, iteraciones, USD), timeouts, cancelación cooperativa y detector de bucles
- **Descripción:** Implementar `apps/agents/budgets.py`: verificación previa a cada paso de `max_iterations`, `max_tokens_budget`, `max_cost_usd` y `session_timeout_sec`; endpoint de cancelación inmediata `POST /api/agents/sessions/<id>/cancel/` que propaga `CancellationToken` tanto al `InferenceGateway` como al subproceso de herramienta activo; y `LoopDetector` que identifica repeticiones estériles de llamadas/errores idénticos para frenar desperdicio de cómputo o dinero.
- **Objetivo:** Evitar agentes desbocados quemando batería, GPU o saldo de API keys del usuario (`RF-AGT-04`).
- **Justificación técnica:** Esencial especialmente cuando se usan modelos locales pequeños propensos a repetir una llamada fallida o modelos remotos de pago por token.
- **Estado:** `Terminado`
- **Dependencias:** `KC-07-T04`.
- **Archivos o componentes afectados:** `apps/agents/budgets.py`, `apps/agents/orchestrator.py`, `apps/agents/views.py`, `apps/agents/tests/test_budgets_and_loops.py`.
- **Cambios requeridos:** Contadores acumulados en `AgentSession`, transición a `paused_budget` con opción en UI de *"Ampliar presupuesto y reanudar"* o *"Revertir y cerrar"*, y cancelación limpia.
- **Riesgos:** Estimación de costo USD desactualizada en modelos nuevos (permitir tabla de precios editable en `ProviderConnection` y basarse siempre además en el techo duro de `max_tokens_budget`).
- **Consideraciones de seguridad:** Garantizar que un timeout en una herramienta termine todo su subárbol de procesos vía `ProcessSupervisor`.
- **Criterios de aceptación:** La sesión se pausa con precisión antes de superar `max_iterations`, `max_tokens_budget` o `max_cost_usd`, frena al 3.er intento repetitivo idéntico y se cancela en < 500 ms ante orden del usuario.
- **Pruebas requeridas:** Tests unitarios y de integración para los 4 topes (iteraciones, tokens, USD, timeout), detector de bucle y cancelación en vuelo.
- **Evidencias esperadas:** `pytest apps/agents/tests/test_budgets_and_loops.py` en verde.
- **Definition of Done:** Cumple `RF-AGT-04` y `DoD-01` a `DoD-10`.
- **Prioridad:** `P0`
- **Story Points:** `3` (`M`)
- **Skills requeridas:** `Agentic AI Architect`, `QA Engineer`.

##### Evidencias de KC-07-T05

- `apps/agents/budgets.py` comprueba antes de cada paso las iteraciones (`budget`), `max_tokens_budget`, `max_cost_usd` y `session_timeout_sec`. Antes de cada llamada al modelo estima la entrada (mensajes y esquemas de herramientas) más el máximo de salida y no llama si podría superar tokens o costo. Después suma el uso real que informa el backend, o la estimación si no lo informa. La migración `0006` añade a `AgentSession` los límites, los contadores `tokens_used`, `cost_usd` y `active_ms`, `pause_reason` y el estado `paused_budget`. Límites por defecto: 10 iteraciones, 200 000 tokens, 1 USD y 30 minutos de trabajo activo.
- El costo usa los precios por millón de la tarea `agent` (`ModelRoleAssignment.input_price` y `output_price`, editables en Modelos → Tareas) o el que informe el proveedor. Un modelo local cuesta 0. Si un modelo remoto no tiene precio, sólo lo frena el techo de tokens. Los precios no se guardan en `ProviderConfig`, a diferencia de lo que sugería la especificación.
- El tiempo cuenta el trabajo del modelo y de las herramientas, no la espera de una aprobación. Cada paso recibe un `CancellationToken` hijo que se cancela con la sesión o al agotar el tiempo restante.
- `apps/runtime/tool_process.py` ejecuta las herramientas de `apps/tools/catalog/execution.py` en un Job Object de Windows o en un grupo de procesos POSIX, con `shell=False`. Un timeout o una cancelación terminan el árbol completo, incluidos los nietos. La salida se guarda en un archivo temporal y conserva los primeros y los últimos 64 KB. No pasa por `ProcessSupervisor`, que gestiona procesos de larga vida, sino por las mismas primitivas `JobProcess` y `GroupProcess`.
- `POST /api/agents/sessions/<id>/cancel/` (JSON) y `POST /agents/<id>/cancel/` (botón *Detener ahora*) cancelan el token: el `InferenceGateway` corta el streaming y la herramienta en curso termina su árbol. Los pasos pendientes o aprobados quedan con error `cancelled`.
- El detector de bucles no ejecuta la 3.ª llamada idéntica (herramienta y argumentos normalizados) cuyas dos anteriores dieron el mismo resultado, y detecta 3 respuestas de texto idénticas seguidas sin acción. Pausa la sesión con motivo `loop`; al reanudar, las repeticiones anteriores dejan de contar.
- Con `paused_budget`, la página de la sesión muestra el límite alcanzado, *Ampliar presupuesto y reanudar* (amplía sólo ese límite en su valor por defecto) y *Revertir y cerrar* (`CheckpointManager.rollback_session()`; si una persona editó después un archivo, no revierte nada y lo indica). También muestra tokens, costo y tiempo activo.
- `python manage.py test apps.agents.tests.test_budgets_and_loops --noinput` pasó 17 de 17 casos, tres veces seguidas. Cubren los cuatro límites, la ampliación, el detector de bucles (llamadas, texto y resultados distintos que no son bucle), el timeout con un árbol real de hijo y nieto, la cancelación en espera de aprobación y la cancelación en vuelo con el worker en otro hilo: la herramienta y su nieto se detienen en menos de 500 ms. El costo se probó con precios simulados, sin un proveedor remoto real.
- `python manage.py test --noinput` completó 607 pruebas con 13 omisiones y cero fallos. `python manage.py makemigrations --dry-run --check` no detectó cambios. `kds.py check` pasó. `python tests/smoke/ui_quality.py --modules ../KronDesignSystem/node_modules` pasó 488 combinaciones y 28 flujos sin fallos, con la nueva pantalla de límite alcanzado.


#### `KC-07-T06` — Adaptadores honestos de sandboxing de procesos por SO (`bubblewrap`/Landlock Linux, `sandbox-exec` macOS, Job Objects Windows + autotest)
- **Identificador único:** `KC-07-T06`
- **Título:** Adaptadores honestos de sandboxing de procesos por SO (`bubblewrap`/Landlock Linux, `sandbox-exec` macOS, Job Objects Windows + autotest)
- **Descripción:** Implementar `apps/runtime/sandbox.py` siguiendo estrictamente el diseño de `docs/security/permission_model.md`: wrappers de ejecución aislada para `Autonomous Mode` (`BwrapLinuxSandbox` con `--ro-bind / /`, `--bind <worktree> <worktree>`, `--unshare-net`; `SeatbeltMacOSSandbox` negando red y escrituras externas; `WindowsJobWorktreeGuard` con límites de RAM/procesos + restricción explícita de comandos no aprobados) junto con `run_sandbox_selftest()` al arranque que verifica empíricamente si el sandbox bloquea de verdad escribir fuera del worktree y abrir red; si el autotest falla o la plataforma no soporta aislamiento completo, **deshabilita la ejecución autónoma libre de comandos** e informa la limitación con total honestidad en la UI.
- **Objetivo:** Cumplir la exigencia de seguridad de la Sección 17: jamás confundir `cwd` con un sandbox real y restringir capacidades autónomas cuando el SO no garantice aislamiento.
- **Justificación técnica:** Previene daños catastróficos en `Autonomous Mode` (`TM-20`, `ADR-0010`).
- **Estado:** `Terminado`
- **Dependencias:** `KC-02-T03`, `KC-07-T01`.
- **Archivos o componentes afectados:** `apps/runtime/sandbox.py`, `apps/tools/permissions.py`, `tests/security/test_os_sandbox.py`.
- **Cambios requeridos:** Generadores de perfiles `bwrap` y `Seatbelt`, autotest real de intento de escritura en carpeta temporal externa prohibida y intento de socket saliente, e integración de capacidades verificadas en `PermissionEngine`.
- **Riesgos:** `bwrap` no instalado en algunas distros Linux o bloqueado por `apparmor_restrict_unprivileged_userns` en Ubuntu 24.04 (el autotest lo detecta limpiamente en 50 ms y degrada la política de comandos de `Autonomous Mode` a `REQUIRE_APPROVAL` explicando cómo instalar/habilitar o continuar en `Agent Mode`).
- **Consideraciones de seguridad:** Prohibido simular o reportar `sandbox_active=True` si `run_sandbox_selftest()` no verificó empíricamente el bloqueo.
- **Criterios de aceptación:** El autotest reporta con veracidad el nivel real de aislamiento del host (`FULL_FS_NET_SANDBOX`, `WORKTREE_PROCESS_GUARD` o `UNAVAILABLE`) y `PermissionEngine` restringe automáticamente `Autonomous Mode` acorde al resultado real.
- **Pruebas requeridas:** Tests del autotest, verificación de bloqueo real cuando el mecanismo está disponible y verificación de degradación segura a `REQUIRE_APPROVAL` cuando no lo está.
- **Evidencias esperadas:** `pytest tests/security/test_os_sandbox.py` en verde.
- **Definition of Done:** Cumple `ADR-0010` y `DoD-01` a `DoD-10`.
- **Prioridad:** `P1`
- **Story Points:** `5` (`L`)
- **Skills requeridas:** `Cybersecurity Engineer`, `Desktop Application Engineer`.

##### Evidencias de KC-07-T06

- `apps/runtime/sandbox.py` tiene un adaptador por sistema: `BwrapLinuxSandbox`, `SeatbeltMacOSSandbox` y `WindowsJobWorktreeGuard`. En Linux, la raíz es de sólo lectura; la carpeta personal, `/tmp`, `/run`, `/mnt`, `/media` y los datos de KronCode quedan ocultos; no hay red; y sólo se escribe en el worktree, salvo su `.git`. En Windows, el Job Object limita la memoria (4 GB), los procesos (128) y el acceso al portapapeles y al escritorio. No se implementó Landlock: sin `bubblewrap`, Linux queda en `UNAVAILABLE`.
- `run_sandbox_selftest()` lanza `sandbox_probe.py` con el mismo adaptador. La sonda intenta crear y sobrescribir archivos fuera, leer un secreto, cambiar `.git`, conectarse a un puerto local y dejar un hijo vivo. El nivel se decide por los efectos vistos desde el host. Si la sonda no termina o una comprobación exigida falla, el nivel es `UNAVAILABLE`. Se ejecuta en segundo plano al arrancar, y una vez por proceso.
- Resultados reales: `WORKTREE_PROCESS_GUARD` en Windows 11, donde el autotest registra que **no** se bloquean las escrituras externas, la lectura de datos privados ni la red. `FULL_FS_NET_SANDBOX` en Debian 12 con `bubblewrap`, en un contenedor sin perfil seccomp. `UNAVAILABLE` en ese mismo contenedor con el perfil seccomp por defecto, que impide crear namespaces: la degradación tardó 0,3 s.
- **Sin probar:** el perfil Seatbelt no se ha ejecutado en macOS. Si no aísla o impide arrancar el proceso, el autotest devuelve `UNAVAILABLE`. Tampoco se ejecutó el nuevo paso de CI ni la entrada `--sandbox-probe` del bundle de Windows.
- **Bundle de Linux:** el guardián de `posix_group.py` se relanzaba como si el ejecutable congelado fuera Python y no podía lanzar ningún proceso. Ahora usa `KronCode --process-guard`. `test_process_guard_launches_and_stops_a_tree` falla en un bundle con el guardián anterior y pasa en el corregido, donde el autotest da `FULL_FS_NET_SANDBOX` (contenedor Debian 12 con `bubblewrap` y seccomp sin restringir).
- `PermissionEngine` usa el nivel verificado en `Autonomous`. Con aislamiento completo permite R2 y R3, y en R4 sólo los comandos de `autonomous_commands`. En Windows permite editar el worktree y los comandos de esa lista; las pruebas y el resto piden aprobación, aunque el ejecutor de pruebas esté preautorizado. Sin aislamiento, toda edición o comando pide aprobación. Sin worktree se deniega todo.
- `ToolRegistry` ejecuta las herramientas de una sesión `Autonomous` sobre su worktree y lanza sus procesos con el adaptador verificado. `CheckpointManager` revierte sobre el mismo worktree.
- **`Autonomous` sigue sin poder iniciarse.** Falta el flujo para integrar o descartar el worktree (`KC-08-T04`): los cambios quedarían en una carpeta que la persona no ve. El panel y la API muestran el nivel comprobado en el equipo.
- `python manage.py test tests.security.test_os_sandbox --noinput` pasó en Windows y en Linux. En Linux se ejecutó con `KRONCODE_REQUIRE_SANDBOX=1`, que convierte la falta de aislamiento completo en un fallo. CI ejecuta lo mismo en `ubuntu-22.04`; ese paso aún no ha corrido.
- La suite se ejecutó por partes en Windows: 627 pruebas con 14 omisiones. La única que no pasó en esa ejecución fue `test_1000_files_second_sync_reprocesses_zero_files_under_150ms` (164 ms, con la CPU al 100 % por otros proyectos). Con esa carga fallaba igual sin estos cambios; repetida con menos carga, pasa. `makemigrations --dry-run --check` no detectó cambios y `kds.py check` pasó. `ui_quality.py` se ejecutó sobre el IDE (178 combinaciones) y los 28 flujos, no sobre las 504 combinaciones. Con la CPU saturada hubo 7 tiempos de espera agotados (6 pantallas y el flujo de la terminal); al repetir esas pantallas y ese flujo no hubo fallos.

#### `KC-07-T07` — Panel Agéntico e interfaz de Planificación en el IDE: streaming de pasos, revisión de planes, aprobar/rechazar por paso y botón Rollback
- **Identificador único:** `KC-07-T07`
- **Título:** Panel Agéntico e interfaz de Planificación en el IDE: streaming de pasos, revisión de planes, aprobar/rechazar por paso y botón Rollback
- **Descripción:** Construir `static/js/ide/agent-panel.js`, `static/js/ide/plan-viewer.js` y las plantillas parciales del Panel Agéntico dentro del IDE: selector visual de los 4 modos (`Ask`, `Plan`, `Agent`, `Autonomous` con indicador de nivel de sandbox verificado), barra en vivo de fases (`COMPRENDER → ... → PRESENTAR`), medidor de presupuesto (iteraciones, tokens, USD), visor editable/comentable de `AgentPlan`, tarjetas plegables de herramientas en streaming, apertura con 1 clic del cambio propuesto en el **Monaco Diff Editor**, botones **Aprobar paso**, **Rechazar con comentario**, **Detener ahora** y **Restaurar hasta este Checkpoint**.
- **Objetivo:** Ofrecer una experiencia de colaboración humano-agente transparente, ergonómica y bajo control total del desarrollador.
- **Justificación técnica:** Reemplaza el botón manual *"Ejecutar siguiente iteración"* de la vista antigua por supervisión en tiempo real integrada al editor de código.
- **Estado:** `Terminado`
- **Dependencias:** `KC-05-T04`, `KC-07-T04`, `KC-07-T05`.
- **Archivos o componentes afectados:** `static/js/ide/agent-panel.js`, `static/js/ide/plan-viewer.js`, `templates/ide/partials/_agent_panel.html`, `templates/agents/detail.html`, `tests/e2e/test_agent_ide_flow.py`.
- **Cambios requeridos:** Cliente SSE del flujo agéntico, sincronización automática con pestañas abiertas de Monaco cuando el agente edita o revierte un archivo en disco y diálogos de confirmación para Rollback.
- **Riesgos:** Desincronización si un archivo estaba abierto en Monaco mientras el agente aplica un parche aprobado (recargar modelo limpio en Monaco o bloquear edición simultánea si la pestaña tenía cambios sucios no guardados).
- **Consideraciones de seguridad:** Todo texto emitido por el agente o salida de herramienta en el panel pasa por `DOMPurify` / `textContent`.
- **Criterios de aceptación:** El usuario puede alternar modos, revisar un plan en `Plan Mode`, aprobar/rechazar pasos viendo el diff en Monaco, cancelar en vivo y revertir un checkpoint viendo el archivo restaurarse inmediatamente en el editor.
- **Pruebas requeridas:** Test E2E completo del flujo `Plan → Agent → Diff Review → Approve → Rollback` en modo offline con `DeterministicMockAdapter`.
- **Evidencias esperadas:** `pytest tests/e2e/test_agent_ide_flow.py` en verde.
- **Definition of Done:** Cumple `DoD-01` a `DoD-10`.
- **Prioridad:** `P0`
- **Story Points:** `5` (`L`)
- **Skills requeridas:** `UX/UI Engineer`, `Agentic AI Architect`.

##### Evidencias de KC-07-T07

- El panel del asistente del IDE es el Panel Agéntico (`templates/ide/partials/_agent_panel.html`, `static/js/ide/agent-panel.js`, `static/js/ide/plan-viewer.js`). Elige el modo con radios: Ask, Plan y Agent. Autonomous aparece deshabilitado con el motivo. Desde `KC-07-T06` ese texto indica el aislamiento comprobado en el equipo.
- Muestra en vivo, por SSE, las 7 fases, el consumo de iteraciones, tokens, costo y tiempo, el estado y cada paso como tarjeta plegable con su pensamiento, argumentos y resultado. Todo texto se pinta con `textContent`. El pensamiento en streaming aparece mientras el modelo escribe.
- Desde cada paso: *Ver el cambio en el editor* abre el texto actual frente al propuesto en el Diff Editor de Monaco, o el anterior frente al aplicado. También están *Aprobar paso*, *Rechazar con comentario* y *Restaurar hasta este checkpoint*, que revierte ese paso y los siguientes y nunca pisa ediciones posteriores. En la sesión: *Detener ahora*, *Ampliar presupuesto y reanudar*, *Reanudar* y *Revertir los cambios*. Restaurar pide confirmación.
- Cuando el agente escribe o se restaura un archivo, las pestañas abiertas sin cambios propios se recargan desde el disco y el explorador se actualiza. Una pestaña con cambios sin guardar los conserva. Antes de aprobar se avisa, y al guardar aparece el conflicto existente del editor.
- El plan de una sesión Plan terminada se edita: objetivo, pasos y un comentario. *Ejecutar con Agent* crea una sesión Agent con ese plan. El modelo recibe el plan revisado en cada paso.
- API JSON en `/api/agents/sessions/` (`apps/agents/api.py`, `apps/agents/panel.py`): crear, estado completo, aprobar, rechazar, detener, reanudar, ampliar, restaurar, guardar y ejecutar el plan, y los textos de un cambio. La página de la sesión se recarga sola con el SSE mientras el agente trabaja.
- La sesión que abre el panel es la última sin terminar del workspace, o la indicada con `?session=`. Las tareas de la vista Agente se abren en el panel.
- `python manage.py test tests.e2e --noinput` pasó 4 de 4 casos con el modelo de guion sobre `DeterministicMockAdapter`. Recorren el flujo `Plan → editar el plan → Agent → revisar el cambio → aprobar → restaurar hasta el checkpoint`, el rechazo con comentario y la detención, la negativa a restaurar sobre ediciones posteriores y las reglas de permisos y propiedad. La prueba recorre la API que usa el panel; el clic en el navegador se comprobó en `tests/browser/ui-quality.mjs` (pantallas `workspace-panel-agente` y `workspace-plan`) y a mano en la vista previa: aprobar recargó la pestaña de `calc.py` y restaurar devolvió su contenido.
- `python manage.py test --noinput` completó 611 pruebas con 13 omisiones y cero fallos. `python manage.py makemigrations --dry-run --check` no detectó cambios. `kds.py check` pasó. `python tests/smoke/ui_quality.py --modules ../KronDesignSystem/node_modules` pasó 504 combinaciones y 28 flujos sin fallos. Incluye las pantallas nuevas del panel con la revisión en Monaco y el plan editable, en móvil y con zoom. En una ventana estrecha, *Ver el cambio* cierra el panel para mostrar el editor. Los radios de modo miden 24 px.
