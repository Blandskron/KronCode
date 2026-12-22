# Etapa 8 — Git & Change Management

> **Estado de la Etapa:** `En progreso` (`21 SP` · 5 tareas · Hito objetivo: `v0.8.0-beta.3`)
> **Objetivo de la Etapa:** Proveer una integración completa, visual y segura con Git dentro del IDE KronCode para inspeccionar estado, ramas, historial, diferencias, staging granular, revisión dedicada de modificaciones del agente, gestión asistida de conflictos y compatibilidad opcional con estándares GitFlow/BLANDSKRON sin ejecutar jamás operaciones destructivas sin autorización explícita.

---

## Épica E8.1 — Servicio `GitManager` Seguro y Herramientas de Control de Versiones
### Historia Técnica H8.1 — Wrapper Tipado Git CLI (`shell=False`) y Gobernanza de Operaciones Git

#### `KC-08-T01` — Construir `GitManager` seguro sobre Git CLI (`shell=False`): estado, ramas, checkout, staging parcial, log, diff y clonación
- **Estado actual:** Terminado (2026-12-22). `.venv/Scripts/python.exe manage.py test --noinput` completó 636 pruebas en 575,929 s, 620 aprobadas y 16 omitidas.
- **Evidencia en Windows:** `.venv/Scripts/python.exe manage.py test apps.projects.tests.test_git_manager` para reproducir la suite con Django. Con pytest, Django inicializado y base temporal, 4 pruebas aprobadas en 6,61 s. Incluye clonación local sin red, índice antes del primer commit, renombrado Unicode, archivo `-f`, validación de rutas, opciones y credenciales, ausencia del binario y control de propietario. El transporte HTTPS no se probó en red.
- **Identificador único:** `KC-08-T01`
- **Título:** Construir `GitManager` seguro sobre Git CLI (`shell=False`): estado, ramas, checkout, staging parcial, log, diff y clonación
- **Descripción:** Implementar `apps/projects/git_manager.py` sobre el binario `git` del sistema usando exclusivamente listas `argv` con `shell=False`, `GIT_TERMINAL_PROMPT=0` (evita cuelgues esperando input oculto) y parsers deterministas (`git status --porcelain=v2 -b -z`, `git branch`, `git switch` / `checkout -b`, `git log`, `git diff`, `git add`, `git restore --staged`, `git commit`, `git clone` con validación de URL y directorio destino).
- **Objetivo:** Disponer de un motor Git robusto, libre de fugas de descriptores en Windows (`GitPython`) y 100 % inmune a inyección de comandos.
- **Justificación técnica:** Usar `--porcelain=v2 -z` maneja correctamente rutas con espacios, caracteres Unicode y renombrados en cualquier sistema operativo.
- **Estado inicial:** `Por hacer`
- **Dependencias:** `KC-01-T01`, `KC-05-T02`.
- **Archivos o componentes afectados:** `apps/projects/git_manager.py`, `apps/projects/git_api.py`, `apps/projects/urls.py`, `apps/projects/tests/test_git_manager.py`.
- **Cambios requeridos:** Detección elegante de repositorios sin Git (ofreciendo `git init` opcional), manejo de argumentos con `--` (`["git", "add", "--", rel_path]`) para impedir que un archivo llamado `-f` sea interpretado como flag de Git (*argument injection*).
- **Riesgos:** Entornos donde `git` no esté instalado en el sistema (detectar `shutil.which("git") is None` y mostrar estado informativo claro en el Panel Git sin romper el resto del IDE).
- **Consideraciones de seguridad:** Uso obligatorio del separador `--` antes de rutas de archivos para prevenir *Git option injection* (`CVE` clásico con nombres de archivo que inician con `-`); sanitización de credenciales en URLs remotas (`https://token@github.com/...`).
- **Criterios de aceptación:** Todas las operaciones (`status`, `branches`, `create/switch branch`, `stage/unstage`, `commit`, `log`, `diff`, `clone`) funcionan sobre repositorios reales con nombres de archivo con espacios/acentos y rechazan inyección de flags `--upload-pack`.
- **Pruebas requeridas:** Suite con repositorios Git temporales (`tempfile.TemporaryDirectory`) probando todas las operaciones, archivos con prefijo `-` y ausencia simulada del binario `git`.
- **Evidencias esperadas:** `pytest apps/projects/tests/test_git_manager.py` en verde.
- **Definition of Done:** Cumple `RF-GIT-01` y `DoD-01` a `DoD-10`.
- **Prioridad:** `P0`
- **Story Points:** `5` (`L`)
- **Skills requeridas:** `Python/Django Engineer`, `Cybersecurity Engineer`, `DevOps Engineer`.

#### `KC-08-T02` — Herramientas Git seguras para el agente con bloqueo de operaciones destructivas y soporte opcional GitFlow/estándares BLANDSKRON
- **Estado actual:** Terminado con reintento (2026-12-22). `.venv/Scripts/python.exe manage.py test --noinput` ejecutó 643 pruebas, 625 aprobadas, 16 omitidas y 2 fallidas (terminal y tiempo de FTS). Las dos pasaron en 15,394 s sin modificar límites con `.venv/Scripts/python.exe manage.py test apps.projects.tests.test_incremental_fts.IncrementalFTSIndexTests.test_1000_files_second_sync_reprocesses_zero_files_under_150ms apps.runtime.tests.test_terminal_pty.TerminalWebSocketTests.test_real_shell_runs_commands_in_workspace_root --noinput`.
- **Evidencias en Windows:** `pytest apps/tools/tests/test_git_agent_tools.py` con Django inicializado y base temporal, 8 aprobadas. `.venv/Scripts/python.exe manage.py test tests.security.test_permission_engine apps.agents.tests.test_checkpoints --noinput`, 30 aprobadas. Las 10 pruebas de `AsyncOrchestratorTests` pasan con los esquemas compactados.
- **Identificador único:** `KC-08-T02`
- **Título:** Herramientas Git seguras para el agente con bloqueo de operaciones destructivas y soporte opcional GitFlow/estándares BLANDSKRON
- **Descripción:** Actualizar las herramientas Git del `ToolRegistry` (`apps/tools/catalog/git_tools.py`): añadir lectura rica (`git_status`, `git_diff`, `git_log`, `git_branches` como `R0`), operaciones gobernadas (`git_create_branch`, `git_stage`, `git_commit` como `R4 REQUIRE_APPROVAL`), bloqueo duro en código de operaciones destructivas (`reset --hard`, `clean -fd`, `push --force`, `checkout -- .` sobre cambios ajenos), y soporte **configurable por workspace** de plantillas de commit Conventional Commits, flujo de ramas GitFlow (`feature/*`, `hotfix/*`, `develop`, `main`) y tráilers de coautoría personalizados (como el estándar BLANDSKRON, desactivado por defecto en proyectos externos salvo que el proyecto o el usuario lo habilite).
- **Objetivo:** Permitir que el agente colabore ordenadamente en Git respetando tanto estándares corporativos BLANDSKRON como repositorios externos con convenciones propias.
- **Justificación técnica:** Cumple íntegramente la Sección 16 de la misión.
- **Estado inicial:** `Por hacer`
- **Dependencias:** `KC-08-T01`, `KC-07-T01`.
- **Archivos o componentes afectados:** `apps/tools/catalog/git_tools.py`, `apps/projects/models.py` (preferencias Git opcionales por workspace), `apps/tools/tests/test_git_agent_tools.py`.
- **Cambios requeridos:** Reemplazo definitivo de las antiguas funciones `git_*` de `builtins.py` por llamadas a `GitManager` bajo `PermissionEngine`.
- **Riesgos:** Que el agente haga stage accidental de todos los archivos (`git add .`) incluyendo cambios no relacionados del usuario (obligar a que `git_commit` del agente especifique la lista explícita de archivos modificados en la sesión salvo indicación contraria del usuario).
- **Consideraciones de seguridad:** El agente **no dispone** de herramienta `git_push` automática en `Agent Mode` / `Autonomous Mode` sin acción humana directa desde el Panel Git.
- **Criterios de aceptación:** El agente puede consultar diffs/ramas libremente, requiere aprobación para crear rama o commit de archivos específicos, respeta el perfil opcional GitFlow/tráiler cuando está activo y tiene bloqueadas todas las operaciones destructivas.
- **Pruebas requeridas:** Tests de políticas Git por modo, bloqueo de borrado de cambios previos del usuario y aplicación opcional de perfil GitFlow/Conventional Commits.
- **Evidencias esperadas:** `pytest apps/tools/tests/test_git_agent_tools.py` en verde.
- **Definition of Done:** Cumple `RF-GIT-01` y `DoD-01` a `DoD-10`.
- **Prioridad:** `P1`
- **Story Points:** `3` (`M`)
- **Skills requeridas:** `Agentic AI Architect`, `DevOps Engineer`, `Python/Django Engineer`.

---

## Épica E8.2 — Panel Visual de Git, Revisión de Cambios del Agente y Conflictos
### Historia Técnica H8.2 — Superficie Visual de Control de Cambios en el IDE

#### `KC-08-T03` — Panel visual de Git en el IDE: staging por archivo/bloque, selector/creador de ramas, historial de commits y visor de diffs en Monaco
- **Identificador único:** `KC-08-T03`
- **Título:** Panel visual de Git en el IDE: staging por archivo/bloque, selector/creador de ramas, historial de commits y visor de diffs en Monaco
- **Descripción:** Implementar `static/js/ide/git-panel.js` y vistas parciales en el IDE: secciones *Staged Changes*, *Changes* y *Untracked* con acciones rápidas (`Stage`, `Unstage`, `Abrir Diff en Monaco`, `Descartar con confirmación`), caja de mensaje de commit (con botón opcional *"Generar mensaje Conventional Commit sugerido desde el diff staged"*), selector/creador de ramas en la barra de estado inferior y explorador de historial reciente de commits con inspección de archivos modificados por commit.
- **Objetivo:** Integrar el flujo diario completo de Git en el IDE sin obligar a salir a herramientas externas.
- **Justificación técnica:** Completa la experiencia visual de control de versiones exigida en las Secciones 10 y 16.
- **Estado inicial:** `Por hacer`
- **Dependencias:** `KC-05-T04`, `KC-08-T01`.
- **Archivos o componentes afectados:** `static/js/ide/git-panel.js`, `templates/ide/partials/_git_panel.html`, `tests/e2e/test_git_panel.py`.
- **Cambios requeridos:** Sincronización reactiva del contador de archivos modificados en el icono Git del *Activity Bar* al guardar archivos en Monaco o ejecutar herramientas.
- **Riesgos:** Descartar cambios no confirmados por clic accidental (usar obligatoriamente el `<dialog id="confirm-dialog">` accesible del sistema BLANDSKRON advirtiendo que es irreversible si no tiene checkpoint).
- **Consideraciones de seguridad:** Validar CSRF en todas las acciones mutantes del panel Git y escapar nombres de ramas/mensajes de commit contra XSS.
- **Criterios de aceptación:** El usuario puede ver estado, abrir diff `HEAD ↔ Working Tree` y `HEAD ↔ Index` en Monaco, hacer stage/unstage selectivo, crear/cambiar de rama, hacer commit e inspeccionar historial 100 % offline.
- **Pruebas requeridas:** Test E2E sobre workspace Git temporal probando edición → diff → stage → commit → cambio de rama.
- **Evidencias esperadas:** `pytest tests/e2e/test_git_panel.py` en verde.
- **Definition of Done:** Cumple `RF-GIT-01` y `DoD-01` a `DoD-10`.
- **Prioridad:** `P0`
- **Story Points:** `5` (`L`)
- **Skills requeridas:** `UX/UI Engineer`, `Python/Django Engineer`.

#### `KC-08-T04` — Flujo de revisión dedicada de cambios del agente (*Agent Review Inbox*) e integración con `CheckpointManager`
- **Identificador único:** `KC-08-T04`
- **Título:** Flujo de revisión dedicada de cambios del agente (*Agent Review Inbox*) e integración con `CheckpointManager`
- **Descripción:** Construir la vista **Revisión de Cambios del Agente** que distingue claramente en el Panel Git y en las pestañas de Monaco qué archivos/bloques fueron modificados por una `AgentSession` frente a los editados manualmente por el desarrollador, permitiendo recorrer archivo por archivo (*Next/Prev Change*) con acciones **Mantener cambio del agente**, **Revertir solo este archivo al Checkpoint previo** o **Integrar / Descartar `git worktree` de sesión autónoma**.
- **Objetivo:** Evitar que una sesión agéntica sobre 10 archivos deje al desarrollador a ciegas mezclando sus propios cambios con los generados por la IA.
- **Justificación técnica:** Conecta `GitManager` con `CheckpointManager` (`KC-07-T03`) cerrando el ciclo seguro de revisión humana.
- **Estado inicial:** `Por hacer`
- **Dependencias:** `KC-07-T03`, `KC-08-T03`.
- **Archivos o componentes afectados:** `apps/agents/review_service.py`, `static/js/ide/agent-review.js`, `apps/agents/tests/test_agent_change_review.py`.
- **Cambios requeridos:** Etiquetado de archivos tocados por `session_id` activo, aceptación/reversión granular por archivo e integración limpia de rama `worktree` mediante merge fast-forward o squash revisado. También habilita iniciar sesiones `Autonomous`, cerradas en `KC-07-T06`: crear el worktree al empezar, aplicar sin pausa los cambios que `PermissionEngine` permite e indexar el worktree por separado (hoy `search_symbols` comparte el índice del workspace).
- **Riesgos:** Conflictos al integrar un `worktree` autónomo si el humano editó la rama principal mientras el agente trabajaba en segundo plano (delegar la detección de conflicto a `KC-08-T05` sin forzar sobrescritura).
- **Consideraciones de seguridad:** Jamás borrar el `worktree` temporal hasta que el usuario haya aceptado o descartado explícitamente sus cambios.
- **Criterios de aceptación:** El usuario visualiza por separado los cambios de la sesión agéntica, puede aceptar 2 archivos y revertir 1 archivo específico a su estado pre-agente con un clic sin afectar sus ediciones propias.
- **Pruebas requeridas:** Tests de integración `AgentSession + CheckpointManager + GitManager` con aceptación parcial y reversión selectiva.
- **Evidencias esperadas:** `pytest apps/agents/tests/test_agent_change_review.py` en verde.
- **Definition of Done:** Cumple `RF-AGT-03`, `RF-GIT-01` y `DoD-01` a `DoD-10`.
- **Prioridad:** `P0`
- **Story Points:** `5` (`L`)
- **Skills requeridas:** `UX/UI Engineer`, `Agentic AI Architect`, `Python/Django Engineer`.

#### `KC-08-T05` — Asistente visual seguro para detección y resolución de conflictos de merge en Monaco
- **Identificador único:** `KC-08-T05`
- **Título:** Asistente visual seguro para detección y resolución de conflictos de merge en Monaco
- **Descripción:** Implementar en `GitManager` y `static/js/ide/merge-conflict.js` la detección de archivos en estado `unmerged` (`UU`, `AA`), resaltando en Monaco Editor los bloques delimitados por `<<<<<<<`, `=======`, `>>>>>>>` con acciones *CodeLens* rápidas: **Aceptar actual (Ours)**, **Aceptar entrante (Theirs)**, **Aceptar ambos** o **Solicitar propuesta de fusión asistida en Diff Preview** (nunca aplicada sin revisión humana).
- **Objetivo:** Resolver conflictos de ramas o de integración de worktrees de forma visual y controlada dentro del IDE.
- **Justificación técnica:** Completa los requisitos de gestión de conflictos de la Sección 16.
- **Estado inicial:** `Por hacer`
- **Dependencias:** `KC-08-T03`.
- **Archivos o componentes afectados:** `apps/projects/git_manager.py`, `static/js/ide/merge-conflict.js`, `apps/projects/tests/test_merge_conflicts.py`.
- **Cambios requeridos:** Parser de marcadores de conflicto Git, decoraciones y widgets de acción en Monaco, validación que impide marcar como `staged` un archivo que aún conserva marcadores `<<<<<<<` sin resolver salvo confirmación explícita.
- **Riesgos:** Falsos positivos en archivos de documentación que contengan `=======` Markdown (activar decoraciones de conflicto solo cuando `GitManager` reporte el archivo en estado `unmerged` real).
- **Consideraciones de seguridad:** Si el usuario pide sugerencia al LLM para resolver un conflicto, mostrarla exclusivamente como Diff de propuesta para aprobación manual.
- **Criterios de aceptación:** Detecta conflictos reales de `git merge`, ofrece botones de resolución por bloque en Monaco y previene staging accidental con marcadores residuales.
- **Pruebas requeridas:** Tests unitarios con conflicto `git merge` real entre dos ramas en repositorio temporal.
- **Evidencias esperadas:** `pytest apps/projects/tests/test_merge_conflicts.py` en verde.
- **Definition of Done:** Cumple `RF-GIT-01` y `DoD-01` a `DoD-10`.
- **Prioridad:** `P2`
- **Story Points:** `3` (`M`)
- **Skills requeridas:** `UX/UI Engineer`, `Python/Django Engineer`.
