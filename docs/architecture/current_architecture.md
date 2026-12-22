# Arquitectura actual de KronCode

> **Documento:** Arquitectura operativa de KronCode
> **Última actualización:** 2026-12-15 (`KC-06-T05`)
> **Importante:** Este documento describe **lo que el código fuente realmente ejecuta hoy**. El trabajo pendiente está en el [roadmap](../roadmap/ROADMAP.md).

---

## 1. Vista General del Estado Real

El sistema usa **Django 5.2 LTS**, Uvicorn en loopback y SQLite en el directorio de datos del usuario que resuelve `platformdirs`. `KRONCODE_DATA_DIR` permite elegir otra ubicación. La interfaz usa el [Kron Design System](../design-system/DESIGN_SYSTEM.md) (`static/kds/`), la identidad de `static/css/brand.css` y temas claro, oscuro y del sistema. Sus secciones son **Panel** (`/accounts/profile/`), **Conversaciones** (`/chat/`), **Workspaces** (`/projects/`), **Agente de código** (`/agents/`), **Modelos** (`/models/`) y **Auditoría** (`/audit/`).

Las pantallas de aplicación, autenticación y error comparten el isotipo, el favicon y el manifiesto locales. La página 500 se renderiza sin contexto de petición y toma el tema del navegador. En las vistas con sesión, el tema de la cuenta prevalece sobre `kroncode.theme`. El navegador conserva la lectura de `blandskron.theme` y `blandskron.sidebar` como respaldo.

```mermaid
flowchart TD
    subgraph Browser["Navegador web o ventana pywebview"]
        UI["Django Templates + Vanilla JS\n(theme.js, app.js, chat.js, ide/*.js)"]
    end

    subgraph Desktop["Paquete desktop/ (kroncode_app.py)"]
        Shell["DesktopShell\n(ventana, js_api, recuperación)"]
        Server["desktop_server\n(bootstrap, Uvicorn embebido, ProcessSupervisor)"]
    end

    subgraph DjangoProc["Proceso Django ASGI (Uvicorn en loopback)"]
        URLs["config.urls\n(core, accounts, chat, projects, agents, models, runtime, audit)"]
        ViewsChat["apps.chat.views\n(StreamingHttpResponse SSE)"]
        ViewsProj["apps.projects.views\n(WorkspaceService)"]
        ViewsAgent["apps.agents.views\n(AgentRunner en hilos y SSE)"]
        ViewsModels["apps.models_registry.views\n(ModelManager, proveedores y tareas)"]
        InfReg["apps.inference\n(InferenceGateway y adaptadores)"]
        ToolReg["apps.tools\n(ToolRegistry + builtins.py)"]
        AuditUI["apps.audit\n(AuditEvent y /audit/)"]
        Static["STATIC_ROOT\n(archivos locales de collectstatic)"]
    end

    subgraph Workers["Procesos supervisados"]
        Runtime["apps.runtime\n(worker de InferenceJob vía run_local_web)"]
        Shells["Shells de terminal\n(ConPTY o PTY, una por WebSocket)"]
    end

    subgraph Storage["Sistema de Archivos Local"]
        SQLite[("kroncode.sqlite3 en el directorio de datos del usuario")]
        GGUF[("Modelos locales o LLM_MODEL_PATH")]
        WS[("Carpeta Workspace del Usuario")]
    end

    Shell -->|"Carga la sesión y el puente js_api"| UI
    Shell --> Server
    Server -->|"Sirve la aplicación ASGI"| URLs
    UI -->|"Carga recursos locales"| Static
    UI -->|"HTTP POST / GET / SSE"| URLs
    URLs --> ViewsChat
    URLs --> ViewsProj
    URLs --> ViewsAgent
    URLs --> ViewsModels
    URLs --> AuditUI

    ViewsChat -->|"Pide la respuesta en streaming"| InfReg
    ViewsAgent -->|"Bloquea HTTP durante run_step()"| InfReg
    ViewsAgent -->|"Valida argumentos, propietario y aprobación en ToolRegistry.execute_tool"| ToolReg
    ToolReg -->|"Registra ejecuciones y vistas previas"| AuditUI

    ViewsProj -->|"Consulta el modelo elegido"| InfReg
    ViewsModels -->|"Carga, libera, mide y comprueba"| InfReg
    ViewsModels --> GGUF
    ViewsModels --> SQLite
    InfReg --> GGUF
    ViewsProj --> WS
    ToolReg -->|"subprocesos con argv y E/S con rutas canónicas"| WS
    ViewsChat --> SQLite
    ViewsAgent --> SQLite
    ViewsProj --> SQLite
    AuditUI --> SQLite
    Runtime -.->|"Polling de InferenceJob"| SQLite
```

---

## 2. Mapa Real de Aplicaciones Django (`apps/`)

| App Django | Modelos en BD | Rutas Expuestas | Estado Operativo Real |
|---|---|---|---|
| `apps.core` | Ninguno | `/api/core/ping/`, `/api/core/health/`, `/api/core/hardware/` | Expone disponibilidad mínima. La sesión autenticada habilita las métricas de CPU y RAM vía `psutil` y el estado del modelo del chat, sin rutas del equipo. `hardware.py` describe procesador, memoria, disco y gráficas; los motores locales lo consultan antes de cargar un modelo y `/models/` lo muestra en vivo. |
| `apps.accounts` | `User`, `UserPreferences` | `/accounts/login/`, `logout/`, `register/`, `profile/`, `settings/`, `settings/theme/`, `settings/password/` | Autenticación y cambio de contraseña. La preferencia de tema persistida prevalece sobre la del navegador. |
| `apps.chat` | `ChatThread`, `ChatMessage` | `/chat/`, `new/`, `<id>/`, `<id>/settings/`, `<id>/delete/`, `<id>/messages/delete/`, `<id>/stream/`, `<id>/cancel/<request_id>/`, `models/` | Edición de título e instrucciones, borrado de hilos y mensajes, streaming SSE con cancelación en el servidor, métricas por respuesta y selector de modelo. |
| `apps.projects` | `Workspace` | `/projects/`, `<pk>/` (IDE), `<pk>/layout/`, `<pk>/privacy/`, `<pk>/delete/`; `/api/projects/<pk>/fs/` | Registra carpetas locales, perfila su stack en `Workspace.profile` (`context_engine/`) y abre cada una en el IDE: barra de actividad, panel lateral, pestañas, panel inferior, Panel Agéntico y barra de estado. El explorador abre carpetas sin recargar, crea, renombra y elimina; los archivos se editan en Monaco con pestañas y se comparan con la versión del disco; `Ctrl+P` abre cualquiera por su nombre; la búsqueda global respeta `.gitignore` con `ripgrep` o Python multihilo (`pathspec`), filtra por regex/mayúsculas/glob y ofrece reemplazo multi-archivo con vista previa diff; y el Panel de Problemas reúne errores vivos del editor y fallos parseados de pruebas y linters (sección 3.7). La terminal interactiva abre shells del sistema en el panel inferior (sección 3.8). `context_engine/` filtra el workspace con `.gitignore`/`.kronignore` y `PrivacyGuard` inmutable, indexa de forma diferencial en SQLite `FTS5` + AST **Tree-sitter** (`code_symbols`, `ast_chunks` y `module_edges` con grafo dirigido y puente Frontend ↔ Backend), genera el *Repo-Map* estructural compacto y la compresión incremental de historial (`repomap.py`), indexa embeddings locales en **`sqlite-vec`** con recuperación híbrida **RRF** `FTS5 + AST + Vec` (`vector_store.py`, `hybrid_retriever.py`) y vigila cambios externos con `watchdog` (sección 3.9). Git y Skills y MCP tienen su sitio reservado e indican que aún no están disponibles. La disposición se guarda en `Workspace.layout` y no en el navegador, porque el puerto de la aplicación de escritorio cambia en cada arranque. |
| `apps.agents` | `AgentSession`, `AgentStep`, `AgentPlan`, `AgentEvent`, `SessionCheckpoint` (`checkpoints.py`) | `/agents/`, `new/`, `<pk>/`, `<pk>/approve/`, `<pk>/reject/`, `<pk>/resume/`, `<pk>/events/` | `runner.py` ejecuta cada sesión en un hilo de fondo con la máquina de 7 fases de `state_machine.py`; las vistas sólo cambian el estado. `<pk>/events/` transmite los eventos por SSE. Consulta la política por sesión y workspace en cada invocación. Guarda un checkpoint antes de cada cambio de archivo aprobado y permite revertirlo sin tocar las ediciones ajenas al agente. |
| `apps.tools` | Ninguno | Ninguna | Registra 19 herramientas desde `apps/tools/builtins.py`. Las implementaciones residen en `catalog/filesystem.py`, `code_intel.py`, `execution.py` y `planning.py`. |
| `apps.inference` | Ninguno | Ninguna | Define contratos Pydantic, errores normalizados, cancelación y los adaptadores: `LlamaCppBackend` / `MockBackend` en el proceso llamador, `LlamaServerAdapter` en un proceso supervisado y los clientes `httpx` de proveedores (`openai_compatible.py`, `anthropic.py`, `gemini.py`). `optimizer.py` valida el GGUF, ajusta la carga a la memoria libre y repite en el procesador si falla la gráfica. `InferenceGateway` elige el modelo por tarea, aplica la política del workspace y mantiene un único modelo local cargado. El chat y los agentes lo usan. |
| `apps.models_registry` | `ProviderConfig`, `ModelRoleAssignment`, `LocalModel` | `/models/`, `<id>/`, `explore/`, `tasks/`, `providers/` y sus acciones por POST | `manager.py` mantiene el catálogo de modelos GGUF: los de la carpeta de KronCode, visibles para todas las cuentas, y los enlazados desde otra carpeta, visibles sólo para quien los enlazó. Busca y descarga de Hugging Face (`hf_client.py`), carga, libera, asigna por tarea, mide la velocidad (`benchmark.py`), elimina y comprueba proveedores. `gguf_inspector.py` lee cabeceras GGUF, agrupa modelos divididos y marca plantillas peligrosas; los motores locales lo usan antes de cargar un modelo. El chat permite elegir su modelo, también entre los registrados en el catálogo (`selection.py`). Cada acción es un formulario que funciona sin JavaScript; `static/js/ide/model-manager.js` añade la memoria y las descargas en vivo. El rol `Embeddings` alimenta la indexación vectorial opcional del `Context Engine` (`vector_store.py`); la tarea `Rápido` se puede asignar, pero ninguna función la usa todavía. |
| `apps.runtime` | `InferenceJob`, `DownloadTask` | `/runtime/downloads/` (JSON y SSE) | `downloader.py` descarga modelos en hilos del servidor, con pausa, reanudación y verificación SHA-256. Se inician y controlan desde `/models/`. `run_local_web` inicia un worker supervisado que procesa `InferenceJob`. Las vistas de chat y agentes aún ejecutan inferencia por sus propios flujos. `terminal.py` abre la terminal de cada workspace por WebSocket (sección 3.8). |
| `apps.audit` | `AuditEvent` | `/audit/` | Registra login, logout, decisiones de permiso y ejecuciones de herramientas. La vista paginada muestra eventos propios y permite a superusuarios consultar por usuario. |

---

## 3. Flujos de Ejecución Actuales y Cuellos de Botella

### 3.1 Flujo Real de Chat (`chat_stream`)
1. El navegador envía `POST /chat/<id>/stream/` con `{"message": "..."}` vía `fetch()`.
2. `apps.chat.views.chat_stream` guarda `ChatMessage(role='user')` y crea un `request_id`. El primer evento SSE lo entrega al navegador antes de cargar el modelo.
3. `apps.chat.services.stream_reply` pide la respuesta a `InferenceGateway`. Con el modelo ya disponible, `fit_history` conserva los mensajes más recientes que caben en su ventana. La mitad de la ventana, hasta 4.096 tokens, queda reservada para la respuesta. El conteo usa el tokenizador del motor local y una estimación prudente en los demás casos. Si la ventana es desconocida supone 4.096 tokens en un servidor local y 32.768 en uno remoto.
4. Los eventos siguientes son `notice` si la carga del modelo dejó un aviso, `token`, `error` si lo hay, `metrics` y `done`. La respuesta se guarda con el modelo, los tokens, el TTFT, la velocidad, el costo si se conoce el precio y `finish_reason`. Si el motor no informa el uso, los tokens se aproximan y se marcan con `≈`.
5. "Detener" envía `POST /chat/<id>/cancel/<request_id>/`, que sólo acepta al dueño de la conversación. Cancela el `CancellationToken`, cierra la conexión con el proveedor o interrumpe el motor local y guarda el texto parcial. Cerrar la página tiene el mismo efecto. La carga de un modelo con `llama-cpp-python` no se puede interrumpir: la cancelación se aplica al terminar.
6. Bajo ASGI, un iterador asíncrono entrega los eventos a medida que se generan. Las operaciones síncronas y la base de datos permanecen en el hilo de la petición.

El historial, los mensajes nuevos y cada actualización SSE pasan por el mismo renderizador de `static/js/chat.js`. Marked convierte el Markdown a HTML y DOMPurify devuelve un fragmento saneado antes de insertarlo en el documento. Se conservan las tablas, las listas, los enlaces de navegación y el resaltado. Se eliminan las imágenes del Markdown para evitar cargas automáticas desde el contenido de un mensaje. Si falta el renderizador o falla el saneamiento, el chat presenta texto plano.

El [manifiesto de `static/vendor/`](../../static/vendor/manifest.json) registra el paquete, la versión, la licencia, la integridad SHA-512 del archivo npm y los hashes SHA-256 de cada bundle y licencia. Las versiones locales son [DOMPurify 3.5.1](https://github.com/cure53/DOMPurify/releases/tag/3.5.1), [marked 18.4.1](https://github.com/markedjs/marked/releases/tag/v18.4.1) , [highlight.js 11.12.0](https://github.com/highlightjs/highlight.js/releases/tag/11.12.0) y [Monaco Editor 0.58.0](https://github.com/microsoft/monaco-editor/releases/tag/v0.58.0). De Monaco se incluye `min/vs` con la traducción al español y sin los demás idiomas. `.gitattributes` lo excluye de la conversión de finales de línea para que sus hashes coincidan en todos los sistemas. El punto de entrada ASGI sirve los archivos recopilados por `collectstatic` con `DEBUG=False`. La CSP de las páginas admite scripts del mismo origen, incluido el arranque del tema antes de las hojas de estilo.

### 3.2 Flujo Real del Agente (`AgentRunner` y `AgentOrchestrator.advance`)
1. El usuario crea sesión (`POST /agents/new/`). La vista crea `AgentSession` en `queued` con el contexto de la tarea, registra el evento y encola la sesión en `AgentRunner` (`apps/agents/runner.py`). Responde el redirect sin esperar al modelo. El worker es un hilo del mismo proceso, para compartir el modelo local ya cargado (`InferenceGateway.engine`).
   - Sólo una sesión `Agent` o `Autonomous` trabaja a la vez en cada workspace; las de `Ask` y `Plan` no esperan.
   - `advance()` hace una unidad de trabajo: ejecutar un paso aprobado, pasar de COMPRENDER a EXPLORAR o pedir al modelo la siguiente acción. Repite hasta que la sesión espera una aprobación, termina o falla.
   - La fase la decide el código (`state_machine.py`), no el modelo: guardar un plan lleva a PLANIFICAR, proponer un cambio a EJECUTAR, ejecutar `run_tests`, `run_linter_or_build` o `get_diagnostics` a VALIDAR, una validación fallida (`Exit code` distinto de 0 o un error de sintaxis) a CORREGIR, `TERMINADO:` a PRESENTAR y un rechazo a PLANIFICAR. Tres correcciones fallidas seguidas detienen la sesión. Cada cambio de fase es un `UPDATE` condicional sobre la fase anterior.
   - Cada paso guarda fase, estado (`proposed`, `approved`, `executing`, `done`, `rejected`, `failed`), duración, tokens, motivo de rechazo y código de error. `AgentEvent` guarda `phase_changed`, `thought_delta`, `plan_updated`, `tool_proposed`, `tool_executed`, `validation_result`, `step_approved`, `step_rejected`, `session_status` y `session_completed`, redactados. `GET /agents/<pk>/events/` los transmite por SSE desde `Last-Event-ID` y termina cuando la sesión deja de estar activa.
   - Aprobar o rechazar es una transición atómica de `proposed` a `approved` o `rejected` y de `waiting_approval` a `queued`; el worker ejecuta el paso aprobado. Un paso rechazado no se aplica y el modelo recibe el motivo en el historial.
   - Al arrancar, la primera petición del agente pasa a `paused_recoverable` las sesiones que quedaron `queued` o `running`. Un paso aprobado sin ejecutar vuelve a pedir aprobación y uno en ejecución queda con error `interrupted`. `POST /agents/<pk>/resume/` reanuda.
2. Cada consulta envía los esquemas de `ToolRegistry` en `ChatRequest.tools`, la fase y el modo en el mensaje de sistema, el historial (incluidos los rechazos) y el contexto de la tarea, y recorre `InferenceGateway.stream_events`.
3. Si el texto resultante comienza por `TERMINADO:`, cierra la sesión; si es un JSON exacto `{"tool_name": ..., "tool_args": ...}`, busca la herramienta:
   - `PermissionEngine` aplica el [modelo de permisos](../security/permission_model.md) al modo almacenado en `AgentSession.mode` y a la política vigente en `Workspace.permission_policy`. `write_plan` actualiza el objetivo y la lista de pasos en un único `AgentPlan` por sesión.
   - El registro valida los argumentos y usa el workspace asociado al usuario de la sesión. `CanonicalPathGuard` comprueba la raíz, el destino resuelto y las rutas sensibles.
   - `read_file` admite rangos inclusivos desde la línea 1 y hasta 2000 líneas. `glob_files` consulta el inventario del editor. `search_symbols` y `get_file_outline` usan el índice AST del Context Engine. `get_diagnostics` comprueba sintaxis de Python y JSON sin ejecutar el archivo.
   - `create_file`, `replace_file_content`, `apply_patch` y `delete_file` comparten una vista previa sin escritura. El orquestador solicita el diff antes de la aprobación. La huella SHA-256 incluye operación, ruta canónica, bytes originales y propuesta. Al aprobar se recalcula y se comprueba el archivo bajo el bloqueo de escritura. Crear publica un temporal sin sobrescribir, editar usa el reemplazo atómico del editor y borrar se limita a un archivo de texto.
   - Cada bloque de `apply_patch` indica `start_line`, `old` y `new` sobre líneas completas del original. Se acepta una sola coincidencia en un margen de cinco líneas, con desplazamiento uniforme de sangría de hasta ocho caracteres. Se rechazan solapamientos. El registro limita la salida a 24 000 caracteres y rechaza los diffs que excedan ese tamaño para evitar aprobaciones parciales.
   - En Agent, los subprocesos de escritura y ejecución de pruebas pasan a `waiting_approval` salvo que el usuario haya autorizado el ejecutor de pruebas del workspace. Usan `shell=False`, reciben un entorno filtrado y se ejecutan en un Job Object o grupo de procesos que termina el árbol completo al vencer el timeout o al cancelar. `run_command` admite `python --version` y `git --version`. Las consultas Git son R0. Crear ramas, preparar archivos y confirmar cambios requiere aprobación por paso. `run_tests` puede ejecutar código del proyecto aprobado por el usuario.
   - Aislamiento (`apps/runtime/sandbox.py`): `current_report()` guarda el nivel que comprobó el autotest al arrancar. En una sesión `Autonomous`, `ToolRegistry` usa el worktree como raíz, pasa el nivel a `PermissionEngine` y lanza los procesos con `bubblewrap`, Seatbelt o un Job Object con límites. Las vistas todavía no permiten crear esas sesiones.
4. Presupuestos (`apps/agents/budgets.py`): antes de cada paso se comprueban iteraciones, tokens, costo y tiempo activo, y antes de cada llamada al modelo se estima si podría superar tokens o costo. Al alcanzar un límite la sesión pasa a `paused_budget` con `pause_reason`; `POST /agents/<pk>/extend/` amplía ese límite y reanuda, y `POST /agents/<pk>/rollback/` revierte con `CheckpointManager` y cierra. El detector de bucles pausa con motivo `loop` en la 3.ª llamada idéntica con el mismo resultado o la 3.ª respuesta idéntica sin acción.
   - Cancelación: `POST /api/agents/sessions/<pk>/cancel/` y `POST /agents/<pk>/cancel/` cancelan el `CancellationToken` de la sesión. Cada paso usa un token hijo que también vence al agotarse el tiempo restante; `InferenceGateway` corta el streaming y `apps/runtime/tool_process.py` termina el árbol de procesos de la herramienta en curso (Job Object en Windows, grupo de procesos en POSIX).
5. Panel Agéntico del IDE (`static/js/ide/agent-panel.js`, `plan-viewer.js`): crea sesiones con su modo y las sigue por SSE. Usa la API JSON `/api/agents/sessions/` (`apps/agents/api.py` y `panel.py`): estado completo, aprobar, rechazar, detener, reanudar, ampliar, restaurar desde un paso, guardar y ejecutar el plan, y los textos de un cambio para el Diff Editor. Tras una escritura del agente o una restauración recarga las pestañas sin cambios propios. El modelo recibe en cada paso el `AgentPlan` vigente, también el que la persona editó.
6. La página de la sesión muestra la fase, el estado de cada paso, el consumo de cada límite, la aprobación o el rechazo con comentario, la reanudación, *Detener ahora* y, tras un límite, *Ampliar presupuesto y reanudar* o *Revertir y cerrar*. Todavía no consume el SSE: se actualiza al recargar. El panel en vivo del IDE corresponde a `KC-07-T07`. El chat todavía no usa herramientas ni modos.

### 3.3 Auditoría

El orquestador y la vista de aprobación llaman a `ToolRegistry.execute_tool()` para las lecturas, vistas previas y acciones aprobadas. Cada llamada válida escribe un evento antes de ejecutar la herramienta. El resultado se redacta antes de guardar el paso y el evento guarda la operación y su estado. La vista de auditoría también redacta al mostrar descripciones históricas. Las señales de autenticación registran inicios y cierres de sesión.

### 3.4 Base de datos y arranque local

`prepare_local_data` prepara los directorios y puede adoptar la base anterior mediante un respaldo de SQLite. La base original se conserva. Cada conexión activa las claves foráneas y espera hasta 5 segundos por un bloqueo. Las bases persistentes usan WAL y `synchronous=NORMAL` en runtimes corregidos. Las versiones afectadas por el fallo de reinicio usan el journal de reversión y `synchronous=FULL`. [Documentación de SQLite](https://sqlite.org/wal.html#the_wal_reset_bug)

### 3.5 Seguridad web local

El punto de entrada ASGI valida host, puerto y origen antes de servir archivos estáticos o delegar a Django. Los formularios y las solicitudes mutantes requieren su origen local y un token CSRF válido. Si el usuario omite la clave de firma de Django, la aplicación crea y reutiliza una clave privada en su directorio de configuración.

### 3.6 Aplicación de escritorio

`python kroncode_app.py` abre la ventana `pywebview`. Un hilo de arranque ejecuta `desktop_server()`. Esa función toma el bloqueo de instancia única, resuelve la clave de Django en el llavero del sistema o en un archivo privado y respalda SQLite antes de migrar. Después inicia Uvicorn sobre un puerto loopback reservado y autentica la ventana con un código de un solo uso. El puente `js_api` sólo ofrece diálogos de carpeta y de modelo GGUF y abre carpetas de KronCode por nombre. Si el arranque falla, la ventana muestra la pantalla de recuperación con el registro redactado y los respaldos de la base. Al cerrar, se detienen Uvicorn y el `ProcessSupervisor`, que en Windows usa Job Objects y en POSIX grupos de procesos con guardián.

`packaging/build_bundle.py` compila el bundle `PyInstaller --onedir`. En el bundle, las plantillas y los estáticos precompilados se leen de `sys._MEIPASS` y los datos siguen en los directorios del usuario. El workflow `Desktop smoke` compila y arranca el bundle en Windows y Ubuntu.

### 3.7 API de Archivos del IDE (`/api/projects/<id>/fs/`)

| Ruta | Método | Función |
|---|---|---|
| `tree/?path=` | GET | Contenido de una carpeta, un nivel cada vez. Marca con `sensitive` los archivos con credenciales |
| `paths/` | GET | Todas las rutas de archivo, para `Ctrl+P`: sin lo que ignoran los `.gitignore` (también los de subcarpetas, con `pathspec`) ni `.git`, `node_modules`, `venv` o `__pycache__`. No sigue enlaces a carpetas; un enlace a un archivo sólo aparece si apunta dentro. Hasta 20 000, recorriendo por niveles (`truncated`) |
| `file/?path=` | GET | Texto, `etag` (SHA-256), codificación, finales de línea, `sensitive` y `read_only` |
| `file/` | PUT | Guarda `content` si `etag` coincide con el archivo en disco |
| `create/`, `rename/`, `delete/` | POST | Crear archivo o carpeta, renombrar o mover, y eliminar de forma permanente |
| `search/?q=&regex=&case=&glob=` | GET | Búsqueda global en el workspace (`ripgrep` con `shell=False` y `--no-follow` o motor Python multihilo con `pathspec`), informando `total`, `file_count`, `scanned_files` y `truncated` |
| `replace/` | POST | Vista previa (`dry_run: true`, opcional `detail_path` para diff completo) y aplicación atómica multi-archivo (`dry_run: false`, `targets` con `etag`) bajo `WRITE_LOCK` |

- **Acceso:** exige sesión y ser dueño del workspace; los cambios exigen además CSRF. Los errores son JSON con `code` y `error`.
- **Conflictos (409):** `conflict` si el archivo cambió en disco, `deleted` si ya no está, `exists` si el destino está ocupado y `not_empty` si una carpeta con contenido se elimina sin `recursive`. Nunca se sobrescribe.
- **Guardado:** conserva la codificación (UTF-8, UTF-16, UTF-32 o Windows-1252) y los finales de línea. Un archivo que mezcla ambos finales se guarda como lo envía el editor. Si el texto no cabe en la codificación, responde `encoding` y se puede repetir con `"encoding": "utf-8"`. La escritura es atómica y comparte un bloqueo con la edición del agente.
- **Límites:** 5 MB por archivo (`too_large`) y sólo texto (`binary`).
- **Protecciones:** rutas canónicas dentro del workspace y `.git` inaccesible. Los enlaces no se renombran ni se eliminan, y tampoco una carpeta que contenga un repositorio. Los archivos con credenciales responden `sensitive` hasta que la petición incluye `acknowledge`. Abrirlos, renombrar y eliminar queda en la auditoría.

**Editor.** `static/js/ide/` divide el trabajo en `files.js` (cliente de la API y diálogos), `editor.js` (Monaco y emisión de marcadores), `tabs.js` (pestañas, guardado y conflictos), `diff-viewer.js` (comparaciones), `explorer.js` (árbol), `global-search.js` (búsqueda y reemplazo global), `quick-open.js` (`Ctrl+P` y `Ctrl+G`), `problems-panel.js` (Panel de Problemas unificado) y `terminal.js` (terminal y consola de ejecución, sección 3.8). Monaco se carga al abrir el primer archivo y sus procesos auxiliares son archivos locales: no hace peticiones externas. Los temas claro y oscuro se calculan desde los tokens del KDS y cambian con el de la interfaz.

- **Cambios sin guardar:** cada pestaña los marca. Cerrarla, salir de la página, enviar un formulario o cerrar la ventana de escritorio pregunta antes. Al recargar vuelven las pestañas, salvo las de archivos con credenciales; sólo se guardan rutas, en `sessionStorage`.
- **Guardado:** `Ctrl+S`. Si el archivo cambió en el disco, se elige entre compararlas, cargar esa versión o sobrescribirla; si se eliminó, se puede volver a crear; si el texto no cabe en su codificación, se ofrece UTF-8.
- **Comparación:** *Comparar con el disco* abre en otra pestaña el Diff Editor de Monaco, lado a lado o en línea (en línea si no caben dos columnas de 600 px), con las regiones sin cambios plegadas y botones para ir al cambio anterior o siguiente. El lado del editor se puede seguir editando. Los colores salen de los tokens `--kron-diff-*`.
- **Apertura rápida:** `Ctrl+P` busca entre las rutas de `paths/` por letras en orden, con más peso a las del nombre del archivo, y muestra las 50 mejores; `ruta:12` abre en la línea 12 y `Ctrl+G` va a una línea del archivo activo. La lista se pide al abrir el diálogo y otra vez tras cambios en el explorador; filtrar no hace peticiones.
- **Búsqueda y reemplazo global:** `Ctrl+Shift+F` busca en todo el workspace respetando los `.gitignore` anidados, con distinción opcional de mayúsculas, expresiones regulares (con tiempo máximo frente a backtracking patológico) y filtros `glob` (`*.py, !tests/**`), excluyendo `.git` y archivos con credenciales. El modo *Reemplazar* previsualiza los archivos y líneas afectadas, abre cualquier archivo en el Diff Editor (`Actual ↔ Con reemplazo`) y aplica el lote de forma atómica verificando el `etag`, la codificación y los finales de línea de cada archivo, con registro en auditoría y sincronización de pestañas abiertas.
- **Panel de Problemas:** la pestaña *Problemas* del panel inferior reúne en vivo los diagnósticos de sintaxis de los archivos abiertos en Monaco y los errores o advertencias parseados de tracebacks de Python, `unittest`/`pytest` y linters (`ruff`, `flake8`, `mypy`, `pyright`, `eslint`, `tsc`) emitidos en la terminal o en la consola de ejecución, con filtro por severidad, contador en la pestaña y salto directo `archivo:línea:columna` en Monaco. Expone `KronCode.ide.problems` para futuros clientes como LSP.
- **Archivos con credenciales:** se abren tras un aviso y muestran *Excluido del contexto de la IA*. Sus palabras no se sugieren en otros archivos.
- **Lenguajes:** resaltado, autocompletado por palabras y búsqueda y reemplazo para todos los de Monaco. JavaScript y TypeScript sólo validan la sintaxis, porque el editor no conoce el resto del proyecto.

### 3.8 Terminal del workspace (`/ws/projects/<id>/terminal/`)

`config/asgi.py` y el servidor Desktop envían las conexiones WebSocket a `terminal_router` antes de Django, que sólo atiende HTTP. Uvicorn usa `wsproto`. Cada conexión abre una shell en la raíz del workspace: PowerShell 7, Windows PowerShell o CMD sobre ConPTY (`pywinpty`) en Windows, y `$SHELL` sobre un PTY (`ptyprocess`) en Linux y macOS, donde es shell de login.

- **Protocolo:** JSON. El cliente envía `{"type": "input", "data"}` y `{"type": "resize", "cols", "rows"}`; el tamaño inicial va en `?cols=&rows=`. El servidor envía `{"type": "output", "data"}` y, cuando la shell termina, `{"type": "exit", "code"}` y un cierre `1000`.
- **Acceso:** antes de aceptar exige `Origin` igual a `http://<Host>`, la cookie de una sesión activa (en Desktop, la de este arranque) y que el workspace sea del usuario. Sin aceptar la conexión se rechaza con `4403` (origen o sesión) y `4404` (workspace o ruta); el navegador sólo ve un fallo de conexión. Tras aceptar se cierra con `4429` (ya hay 8 terminales), `1011` (no se pudo abrir la shell) y `4400` (mensaje no válido), y el IDE explica el motivo. El guardián ASGI rechaza con `4403` cualquier WebSocket de otro host u origen.
- **Procesos:** en Windows la shell queda en un Job Object que termina su árbol al cerrar la conexión o el servidor; ConPTY la crea un instante antes de la asignación. En POSIX la shell lidera su sesión y se cierra con `SIGKILL` a su grupo; los procesos que el usuario mueve a otra sesión (`setsid`, `nohup`) quedan fuera. El `ProcessSupervisor` del servidor custodia cada shell (`adopt`/`release`) y la detiene al apagarse.
- **Entorno:** el del usuario, sin las variables `KRONCODE_*`, `DJANGO_*`, `LLAMA_API_KEY` ni las del bundle, con `TERM=xterm-256color`. Si KronCode ignora `Ctrl+C`, la shell lo recibe igualmente.
- **Flujo:** la salida se lee en hilos propios por bloques de 16 KB y no se lee el siguiente hasta enviar el anterior.
- **Interfaz:** `static/js/ide/terminal.js` carga xterm.js 6.0.0 (`static/vendor/xterm/`) la primera vez que se ve la terminal, ocultando `define.amd` para que el cargador de Monaco no lo capture. Cada pestaña es una conexión; el tamaño sigue al panel con `addon-fit`. Con el foco en la terminal, `Ctrl+C` copia si hay selección, `Ctrl+V` pega, `Ctrl+F` busca y `Ctrl+S`, `Ctrl+G` y `Alt+W` van a la shell; `Ctrl+P`, `Ctrl+B`, `Ctrl+J` y `` Ctrl+` `` siguen siendo del IDE. Las rutas `archivo:línea` y `File "archivo", line N` dentro del workspace se abren en Monaco; nunca se ejecutan. Los colores ANSI son `--term-*` de `css/code-theme.css`.
- **Consola de ejecución:** la pestaña *Ejecución* es una xterm.js de sólo lectura que se crea con el primer `KronCode.ide.console.write()`. Aún nada escribe en ella.

### 3.9 Perfilado, `PrivacyGuard`, `FTS5`, AST Tree-sitter, *Repo-Map* y RAG híbrido `sqlite-vec` (`apps/projects/context_engine/`)

- **`PrivacyGuard` (`scanner.py`):** capa inmutable que prevalece sobre `.gitignore` y `.kronignore` (incluso ante reglas `!archivo`). Bloquea por ruta `.git`, directorios de llaves (`.ssh`, `.gnupg`, `.aws`, `.kube`), `.env` y `.env.*` (salvo plantillas `.env.example`/`.sample`/`.template`/`.dist`), llaves y certificados (`*.pem`, `*.key`, `*.pfx`, `*.p12`, `id_rsa*`, `id_ed25519*`), credenciales conocidas (`.npmrc`, `.pypirc`, `.netrc`, `credentials.json`, `secrets.*`, `client_secret*.json`, `service-account*.json`) y bases SQLite locales (`*.sqlite*`, `*.db*`). Sobre el contenido decodificado bloquea claves privadas PEM, tokens con prefijo verificable (`sk-*`, `AKIA*`, `ghp_*`, `github_pat_*`, `AIza*`, `hf_*`, `xox*`, `glpat-*`, `rk_live_*`), URLs con credenciales y asignaciones secretas con entropía de Shannon `>= 3.6` bits/carácter, registrando sólo la ruta y el `rule_id`.
- **`WorkspaceScanner` (`scanner.py`):** recorre la carpeta con `CanonicalPathGuard` sin seguir junctions ni enlaces a directorios, compone `.gitignore` y `.kronignore` en cada subcarpeta con `pathspec.GitIgnoreSpec` (prevaleciendo `.kronignore` en el mismo nivel) y excluye binarios, archivos mayores de 2 MB y bundles JS/CSS minificados. Acepta un mapa de metadatos conocidos (`mtime_ns`, `size`) para omitir la apertura de archivos regulares sin cambios.
- **`WorkspaceProfile` (`project_analyzer.py`):** `analyze_workspace()` inspecciona de forma determinista manifiestos (`pyproject.toml`, `requirements*.txt`, `package.json`, `Cargo.toml`, `go.mod`, `composer.json`, `pom.xml`, `build.gradle*`, `.editorconfig`) sin ejecutar código del proyecto, identificando lenguajes (excluyendo `vendor/`/`third_party/`), frameworks, gestores de paquetes, runners de prueba, linters, puntos de entrada, archivos de instrucciones (`AGENTS.md`, `SKILL.md`, `CLAUDE.md`, `GEMINI.md`) y el resumen auditable de exclusiones de privacidad. Se persiste en `Workspace.profile` al registrar el workspace.
- **Índice SQLite `FTS5` y vigilancia `watchdog` (`index_store.py`, `watcher.py`):** cada workspace mantiene una base SQLite dedicada en `local_cache_path() / "indexes" / "<ws_uuid>.sqlite3"` en modo WAL (`busy_timeout=5000`), separada de `kroncode.sqlite3` y fuera del repositorio. `sync_workspace_index()` y `sync_paths()` actualizan de forma diferencial `indexed_files` (`mtime_ns`, `size`, `sha256`), `privacy_blocked_files`, la tabla virtual `files_fts` (`FTS5` BM25 con `unicode61 tokenchars '_.'` sobre términos de ruta y contenido) y las tablas sintácticas AST, purgando de inmediato vectores huérfanos o recién bloqueados por privacidad; `search_fts()` devuelve coincidencias ordenadas por BM25 con fragmento contextual y número de línea. `WorkspaceIndexWatcher` y `watcher_manager` observan cambios externos con `watchdog`, filtran carpetas excluidas y temporales `.kroncode-*` antes de encolar, agrupan ráfagas con *debounce* de 400 ms y cierran el observador al cambiar o eliminar un workspace y al detener el servidor Desktop.
- **Indexador sintáctico AST y grafo de dependencias (`ast_indexer.py`, `dependency_graph.py`):** parsea en memoria de sólo lectura con `tree-sitter` y `tree-sitter-language-pack (<1.0)` (wheels precompilados offline con parsers cacheados por hilo, sin importar ni ejecutar código del repositorio, omitiendo archivos con líneas > 10 000 caracteres y recuperando declaraciones válidas incluso ante errores de sintaxis con paréntesis/llaves sin cerrar). Persiste en la base SQLite del workspace las tablas `code_symbols` (clases, funciones, métodos, interfaces/tipos, bloques de plantilla, reglas CSS, objetos SQL, constantes sin valores literales, endpoints web y llamadas `fetch`), `ast_chunks` (bloques sintácticos completos con `content_sha256` sin partir funciones a la mitad) y `module_edges` (resolución interna multi-lenguaje en Python, JS/TS/IIFE, HTML/plantillas Django, CSS/SCSS, Rust, Go, Java/Kotlin/C# y C/C++, conectando además Frontend ↔ Backend entre `urlpatterns`/`include`, vistas `render()`, etiquetas `{% extends %}`/`{% include %}`/`{% static %}`/`{% url %}` y llamadas cliente `fetch('/api/...')`). Expone `search_symbols()`, `get_file_outline()`, `get_ast_chunks()`, `get_file_neighbors()` y `get_dependency_graph()`.
- ***Repo-Map* estructural compacto y compresión incremental (`repomap.py`):** `compute_personalized_pagerank()` puntúa de forma iterativa y sin recursión la centralidad amortiguada (`damping=0.85`) sobre `module_edges`, manejando ciclos de importación, auto-referencias y nodos sumidero, y combinando cercanía en el grafo a `focus_files` con coincidencias de consulta (`query`) y rendimientos decrecientes por archivo para preservar amplitud arquitectónica. `sanitize_signature_for_map()` garantiza defensa en profundidad eliminando cualquier literal de constantes o defaults sensibles, y `build_repo_map()` ajusta por búsqueda binaria exacta el árbol jerárquico de rutas + firmas cumpliendo siempre `count_tokens(repomap.text) <= max_map_tokens`. `compress_conversation_history()` resume incrementalmente sólo los turnos antiguos recién desplazados fuera de `max_history_tokens` (colapsando bloques de código extensos y aplicando `redact_secrets`).
- **Almacén vectorial `sqlite-vec` y fusión híbrida RRF (`vector_store.py`, `hybrid_retriever.py`):** carga `sqlite-vec` (`vec0` con distancia coseno) en la misma base SQLite del workspace (`SCHEMA_VERSION = "4"`). `sync_vector_index()` y `schedule_vector_sync()` generan embeddings por lotes sobre `ast_chunks` cuando existe un modelo asignado al rol `Embeddings` (sin descargar el modelo local del chat si el rol no está asignado ni generar contención en segundo plano contra `kroncode.sqlite3`), reutilizan vectores por `content_sha256` (`vector_hash_cache`) ante desplazamientos de líneas, reconstruyen únicamente `vec_chunks` al cambiar dimensión o modelo conservando `FTS5` y `AST` intactos, y bloquean con `PrivacyPolicyViolationError` auditado cualquier proveedor remoto en workspaces `local_only`. `search_hybrid()` fusiona rankings de `FTS5` BM25, símbolos `AST` y `sqlite-vec` KNN mediante **Reciprocal Rank Fusion (`reciprocal_rank_fusion`)**, degradando de forma transparente a `AST + FTS5` cuando `sqlite-vec` o el modelo de embeddings no están activos.

---

## 4. Activos Sólidos que se Conservan como Cimiento de KronCode

1. **Monolito Django limpio y bien particionado por dominios** (`ADR-0001`), fácil de razonar y sin sobreingeniería de microservicios.
2. **Contratos conversacionales tipados en Pydantic v2** (`ChatTurn`, `ChatRequest`, `GenerationResult`, `HealthResult` en `apps/inference/contracts.py`) y corrección probada de plantillas de chat GGUF (Sprint 14.0).
3. **Registro declarativo de herramientas con esquemas JSON automáticos** (`apps/tools/registry.py`).
4. **Kron Design System** (`static/kds/`, `brand.css`, `code-theme.css`, `theme.js`, `app.js`, `templates/components/`): accesible, rápido, sin frameworks pesados y con soporte impecable de temas claro/oscuro/sistema.

## Contexto del workspace en chat y agente

El IDE abre conversaciones mediante la relación opcional entre ChatThread y Workspace. El chat vinculado y el formulario de tarea comparten el autocompletado y el inspector de static/js/ide/context-inspector.js. Las rutas context/suggest/ y context/preview/ validan la pertenencia al usuario. La vista previa devuelve metadatos sin el cuerpo de los archivos.

En apps/projects/context_engine/assembler.py, assemble_context prioriza la selección y las menciones explícitas, recupera vecinos y resultados híbridos y aprovecha el espacio restante para el mapa del repositorio. El chat incorpora el historial comprimido. El primer paso del agente incluye la selección y reserva espacio para las herramientas. La estimación previa usa bytes UTF-8 cuando no hay tokenizador. El gateway permite validar la petición con el backend activo antes de inferir.

Las excepciones de PrivacyGuard se limitan a la petición. Para un destino remoto se exige además un desbloqueo explícito. La política local_only del workspace sigue vigente. Las aprobaciones del primer paso no se guardan en la sesión.

## Git del workspace

`apps/projects/git_api.py` usa la sesión, la comprobación de propietario y los errores JSON del editor en `/projects/<pk>/git/`. GET devuelve el estado (`git_missing`, `not_repository` o `ready`). POST acepta JSON con `action` y devuelve `result`. Las operaciones de escritura requieren CSRF.

| Acción | Parámetros |
|---|---|
| status, init, branches, log | Ninguno. El historial devuelve hasta 50 entradas. |
| switch | name y create opcional para crear la rama |
| stage, unstage, diff | path relativo de un archivo. diff admite staged para comparar el índice. |
| commit | message. Confirma todo el índice. |
| clone | source HTTPS sin credenciales o nombre de un repositorio hijo y destination, nombre de una carpeta nueva dentro del workspace |

`GitManager` opera sobre repositorios de confianza con directorio .git propio. No admite worktrees con archivo .git. Usa Git CLI sin shell, desactiva hooks, prompts y herramientas externas de diff, filtra el entorno y limita cada llamada a 30 segundos (120 para clone). La configuración Git local y del usuario puede incluir filtros que ejecutan programas. Este servicio no aísla un repositorio hostil. El panel del IDE corresponde a KC-08-T03.

### Herramientas Git del agente

`apps/tools/catalog/git_tools.py` utiliza el mismo servicio con el ejecutor supervisado. El agente puede consultar `git_status`, `git_branches`, `git_log` (limit de 1 a 100) y `git_diff` (filepath y staged opcional). El registro limita y censura el resultado. Los esquemas enviados al modelo omiten los títulos redundantes de Pydantic para reservar contexto al historial.

Sólo Agent puede proponer `git_create_branch` (crea y cambia a la rama), `git_stage` y `git_commit`. Cada operación exige aprobación. Las dos últimas aceptan una lista files de 1 a 32 rutas literales. La cadena de checkpoints activos debe ser continua y concordar con HEAD y el contenido actual. Se rechazan versiones distintas en el índice. El commit prepara los archivos seleccionados y usa `--only` para conservar los demás cambios preparados. Si falla el commit tras preparar los archivos, éstos quedan en el índice. No se exponen push, reset, clean, checkout ni restore al agente.

La migración `projects.0006_workspace_git_preferences` añade `Workspace.git_preferences`. El valor inicial es `{}`. Desde el shell Django, con el workspace ya seleccionado, se puede activar cada opción por separado.

```python
workspace.git_preferences = {
    "gitflow": True,
    "conventional_commits": True,
    "coauthors": ["Nombre Apellido <persona@example.org>"],
}
workspace.save(update_fields=["git_preferences"])
```

GitFlow valida los nombres main, develop, feature/* y hotfix/*. Conventional Commits valida el encabezado, por ejemplo `fix(editor): conserva la selección`. Los tráileres Co-authored-by sólo proceden de la configuración. El agente ignora la configuración global y de sistema de Git, de modo que la identidad para confirmar cambios debe estar configurada en el repositorio. Rechaza configuraciones locales con filtros, includes y otros controladores externos. Mantiene la restricción del servicio a repositorios con directorio .git propio.
