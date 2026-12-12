# Arquitectura actual de KronCode

> **Documento:** Arquitectura operativa de KronCode
> **Última actualización:** 2026-12-11 (`KC-03-T05`)
> **Importante:** Este documento describe **lo que el código fuente realmente ejecuta hoy**. El diseño futuro está en la [arquitectura objetivo](target_architecture.md).

---

## 1. Vista General del Estado Real

El sistema usa **Django 5.2 LTS**, Uvicorn en loopback y SQLite en el directorio de datos del usuario que resuelve `platformdirs`. `KRONCODE_DATA_DIR` permite elegir otra ubicación. La interfaz usa tokens CSS propios (`static/css/base.css`) y temas claro, oscuro y del sistema. Sus secciones son **Panel** (`/accounts/profile/`), **Conversaciones** (`/chat/`), **Workspaces** (`/projects/`), **Agente de código** (`/agents/`) y **Auditoría** (`/audit/`).

Las pantallas de aplicación, autenticación y error comparten el isotipo, el favicon y el manifiesto locales. La página 500 se renderiza sin contexto de petición y toma el tema del navegador. En las vistas con sesión, el tema de la cuenta prevalece sobre `kroncode.theme`. El navegador conserva la lectura de `blandskron.theme` y `blandskron.sidebar` como respaldo.

```mermaid
flowchart TD
    subgraph Browser["Navegador web o ventana pywebview"]
        UI["Django Templates + Vanilla JS\n(theme.js, app.js, chat.js)"]
    end

    subgraph Desktop["Paquete desktop/ (kroncode_app.py)"]
        Shell["DesktopShell\n(ventana, js_api, recuperación)"]
        Server["desktop_server\n(bootstrap, Uvicorn embebido, ProcessSupervisor)"]
    end

    subgraph DjangoProc["Proceso Django ASGI (Uvicorn en loopback)"]
        URLs["config.urls\n(core, accounts, chat, projects, agents, audit)"]
        ViewsChat["apps.chat.views\n(StreamingHttpResponse SSE)"]
        ViewsProj["apps.projects.views\n(WorkspaceService)"]
        ViewsAgent["apps.agents.views\n(AgentOrchestrator síncrono)"]
        InfReg["apps.inference\n(LlamaCppBackend / MockBackend in-process)"]
        ToolReg["apps.tools\n(ToolRegistry + builtins.py)"]
        AuditUI["apps.audit\n(AuditEvent y /audit/)"]
        Static["STATIC_ROOT\n(archivos locales de collectstatic)"]
    end

    subgraph Workers["Procesos supervisados"]
        Runtime["apps.runtime\n(worker de InferenceJob vía run_local_web)"]
    end

    subgraph DeadSurface["Superficie Declarada pero Desconectada"]
        ModReg["apps.models_registry\n(proveedores y modelo por tarea, sin vistas)"]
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
    URLs --> AuditUI

    ViewsChat -->|"Instancia y llama load() por request"| InfReg
    ViewsAgent -->|"Bloquea HTTP durante run_step()"| InfReg
    ViewsAgent -->|"Valida argumentos, propietario y aprobación en ToolRegistry.execute_tool"| ToolReg
    ToolReg -->|"Registra ejecuciones y vistas previas"| AuditUI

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
| `apps.core` | Ninguno | `/api/core/ping/`, `/api/core/health/` | Expone disponibilidad mínima. La sesión autenticada habilita las métricas de CPU y RAM vía `psutil`. |
| `apps.accounts` | `User`, `UserPreferences` | `/accounts/login/`, `logout/`, `register/`, `profile/`, `settings/`, `settings/theme/`, `settings/password/` | Autenticación y cambio de contraseña. La preferencia de tema persistida prevalece sobre la del navegador. |
| `apps.chat` | `ChatThread`, `ChatMessage` | `/chat/`, `new/`, `<id>/`, `<id>/settings/`, `<id>/delete/`, `<id>/messages/delete/`, `<id>/stream/` | Edición de título e instrucciones, borrado de hilos y mensajes, y streaming SSE con turnos tipados (`ChatRequest`). |
| `apps.projects` | `Workspace` | `/projects/`, `<pk>/`, `<pk>/delete/` | Registra carpetas locales, navega árbol de directorios y ejecuta búsqueda lineal en Python. No abre contenido de archivos. |
| `apps.agents` | `AgentSession`, `AgentStep` | `/agents/`, `new/`, `<pk>/`, `<pk>/approve/` | Ejecuta una iteración ReAct síncrona por POST. Pide aprobación por paso para editar archivos y ejecutar subprocesos. |
| `apps.tools` | Ninguno | Ninguna | Registra 9 herramientas en memoria al iniciar Django (`ToolsConfig.ready`). |
| `apps.inference` | Ninguno | Ninguna | Define contratos Pydantic, errores normalizados, cancelación y los adaptadores: `LlamaCppBackend` / `MockBackend` en el proceso llamador, `LlamaServerAdapter` en un proceso supervisado y los clientes `httpx` de proveedores (`openai_compatible.py`, `anthropic.py`, `gemini.py`). `InferenceGateway` elige el modelo por tarea, aplica la política del workspace y mantiene un único modelo local cargado. Los agentes ya lo usan; el chat todavía crea su adaptador en cada petición. `stream_events` (eventos tipados) aún no tiene consumidores: el chat usa `chat_stream`. |
| `apps.models_registry` | `ProviderConfig`, `ModelRoleAssignment`, `LocalModel` | Ninguna | `InferenceGateway` lee los dos primeros; `LocalModel` sigue sin conectar. Aún no hay pantalla para editarlos. |
| `apps.runtime` | `InferenceJob` | Ninguna | `run_local_web` inicia un worker supervisado que procesa `InferenceJob`. Las vistas de chat y agentes aún ejecutan inferencia por sus propios flujos. |
| `apps.audit` | `AuditEvent` | `/audit/` | Registra login, logout y ejecuciones de herramientas. La vista paginada muestra eventos propios y permite a superusuarios consultar por usuario. |

---

## 3. Flujos de Ejecución Actuales y Cuellos de Botella

### 3.1 Flujo Real de Chat (`chat_stream`)
1. El navegador envía `POST /chat/<id>/stream/` con `{"message": "..."}` vía `fetch()`.
2. `apps.chat.views.chat_stream` guarda `ChatMessage(role='user')`, instancia `LlamaCppBackend()` **nuevo** y llama a `backend.load(settings.LLM_MODEL_PATH)` dentro del hilo de la vista.
3. Recupera los últimos 10 mensajes (`order_by('-created_at')[:10]`), construye `ChatRequest` y devuelve `StreamingHttpResponse` con `backend.chat_stream(req)`.
4. Al terminar el bucle, guarda `ChatMessage(role='assistant')`. Si el usuario pulsa "Detener", `AbortController` corta en el cliente, pero el generador no persiste la respuesta parcial ni expone cancelación explícita del cómputo.
5. Bajo ASGI, un iterador asíncrono entrega los eventos SSE a medida que se generan. Las operaciones síncronas del backend permanecen en un hilo.

El historial, los mensajes nuevos y cada actualización SSE pasan por el mismo renderizador de `static/js/chat.js`. Marked convierte el Markdown a HTML y DOMPurify devuelve un fragmento saneado antes de insertarlo en el documento. Se conservan las tablas, las listas, los enlaces de navegación y el resaltado. Se eliminan las imágenes del Markdown para evitar cargas automáticas desde el contenido de un mensaje. Si falta el renderizador o falla el saneamiento, el chat presenta texto plano.

El [manifiesto de `static/vendor/`](../../static/vendor/manifest.json) registra el paquete, la versión, la licencia, la integridad SHA-512 del archivo npm y los hashes SHA-256 de cada bundle y licencia. Las versiones locales son [DOMPurify 3.5.1](https://github.com/cure53/DOMPurify/releases/tag/3.5.1), [marked 18.4.1](https://github.com/markedjs/marked/releases/tag/v18.4.1) y [highlight.js 11.12.0](https://github.com/highlightjs/highlight.js/releases/tag/11.12.0). El punto de entrada ASGI sirve los archivos recopilados por `collectstatic` con `DEBUG=False`. La CSP de las páginas admite scripts del mismo origen, incluido el arranque del tema antes de las hojas de estilo.

### 3.2 Flujo Real del Agente (`AgentOrchestrator.run_step`)
1. El usuario crea sesión (`POST /agents/new/`). La vista crea `AgentSession`, instancia `AgentOrchestrator(session)` (que vuelve a cargar el modelo GGUF desde disco) y llama sincrónicamente a `run_step()` antes de responder el redirect HTTP.
2. `run_step()` serializa los 9 esquemas JSON de `ToolRegistry` en el mensaje `system`, concatena todos los pasos previos aprobados en el mensaje `user` e invoca `self.backend.chat(req)`.
3. Si el texto resultante comienza por `TERMINADO:`, cierra la sesión; si es un JSON exacto `{"tool_name": ..., "tool_args": ...}`, busca la herramienta:
   - El registro valida los argumentos y usa el workspace asociado al usuario de la sesión. `CanonicalPathGuard` comprueba la raíz, el destino resuelto y las rutas sensibles.
   - `replace_file_content` muestra un diff y asocia la aprobación a una versión del archivo. La escritura verifica esa versión y usa un reemplazo atómico.
   - Las herramientas de subprocesos pasan a `waiting_approval`. Usan `shell=False` y reciben un entorno filtrado. `run_command` admite `python --version` y `git --version`. `git_commit` y `git_restore` operan sobre un archivo indicado explícitamente. `run_tests` puede ejecutar código del proyecto aprobado por el usuario.
4. Si la sesión queda en `running`, el usuario debe pulsar manualmente el botón *"Ejecutar siguiente iteración"* en `templates/agents/detail.html` para avanzar un paso más.

### 3.3 Auditoría

El orquestador y la vista de aprobación llaman a `ToolRegistry.execute_tool()` para las lecturas, vistas previas y acciones aprobadas. Cada llamada válida escribe un evento antes de ejecutar la herramienta. El resultado se redacta antes de guardar el paso y el evento guarda la operación y su estado. La vista de auditoría también redacta al mostrar descripciones históricas. Las señales de autenticación registran inicios y cierres de sesión.

### 3.4 Base de datos y arranque local

`prepare_local_data` prepara los directorios y puede adoptar la base anterior mediante un respaldo de SQLite. La base original se conserva. Cada conexión activa las claves foráneas y espera hasta 5 segundos por un bloqueo. Las bases persistentes usan WAL y `synchronous=NORMAL` en runtimes corregidos. Las versiones afectadas por el fallo de reinicio usan el journal de reversión y `synchronous=FULL`. [Documentación de SQLite](https://sqlite.org/wal.html#the_wal_reset_bug)

### 3.5 Seguridad web local

El punto de entrada ASGI valida host, puerto y origen antes de servir archivos estáticos o delegar a Django. Los formularios y las solicitudes mutantes requieren su origen local y un token CSRF válido. Si el usuario omite la clave de firma de Django, la aplicación crea y reutiliza una clave privada en su directorio de configuración.

### 3.6 Aplicación de escritorio

`python kroncode_app.py` abre la ventana `pywebview`. Un hilo de arranque ejecuta `desktop_server()`. Esa función toma el bloqueo de instancia única, resuelve la clave de Django en el llavero del sistema o en un archivo privado y respalda SQLite antes de migrar. Después inicia Uvicorn sobre un puerto loopback reservado y autentica la ventana con un código de un solo uso. El puente `js_api` sólo ofrece diálogos de carpeta y de modelo GGUF y abre carpetas de KronCode por nombre. Si el arranque falla, la ventana muestra la pantalla de recuperación con el registro redactado y los respaldos de la base. Al cerrar, se detienen Uvicorn y el `ProcessSupervisor`, que en Windows usa Job Objects y en POSIX grupos de procesos con guardián. El [diseño de escritorio](desktop_architecture.md) detalla cada paso.

`packaging/build_bundle.py` compila el bundle `PyInstaller --onedir`. En el bundle, las plantillas y los estáticos precompilados se leen de `sys._MEIPASS` y los datos siguen en los directorios del usuario. El workflow `Desktop smoke` compila y arranca el bundle en Windows y Ubuntu.

---

## 4. Activos Sólidos que se Conservan como Cimiento de KronCode

1. **Monolito Django limpio y bien particionado por dominios** (`ADR-0001`), fácil de razonar y sin sobreingeniería de microservicios.
2. **Contratos conversacionales tipados en Pydantic v2** (`ChatTurn`, `ChatRequest`, `GenerationResult`, `HealthResult` en `apps/inference/contracts.py`) y corrección probada de plantillas de chat GGUF (Sprint 14.0).
3. **Registro declarativo de herramientas con esquemas JSON automáticos** (`apps/tools/registry.py`).
4. **Sistema de diseño visual BLANDSKRON** (`static/css/base.css`, `code-theme.css`, `theme.js`, `app.js`, `_icons.html`): accesible, rápido, sin frameworks pesados y con soporte impecable de temas claro/oscuro/sistema.
