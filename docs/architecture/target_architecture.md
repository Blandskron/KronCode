# Arquitectura Objetivo — KronCode

> **Documento:** Diseño Arquitectónico Maestro del Sistema Objetivo
> **Versión:** 1.0 (Etapa 0 — Discovery & Architecture)
> **Fecha:** 2026-12-10
> **Principio Estructural:** Monolito Modular Django en Escritorio con Subprocesos Locales Supervisados (*Local Modular Monolith + Supervised Worker Processes*). Cero microservicios distribuidos; cero dependencias de servidores externos.

---

## 1. Estrategia de Organización de Dominios (Evolución sin Proliferación de Apps)

Respetando la restricción obligatoria de **reutilizar las aplicaciones existentes y no crear una app Django independiente por cada componente interno sin justificación arquitectónica**, los **22 subsistemas requeridos** se organizan limpiamente sobre las **10 aplicaciones Django existentes** más **1 paquete de arranque Desktop** (`desktop/`) y **1 aplicación nueva estrictamente justificada** (`apps/skills_mcp`, para desacoplar el protocolo MCP, catálogos externos y gestión de skills de la ejecución pura de tools internas):

| Capa / Paquete | Estado | Componentes Arquitectónicos Alojados | Justificación de Agrupación |
|---|---|---|---|
| `desktop/` *(Paquete Python raíz, no app Django)* | **CREATE** | **Desktop Shell**, **Desktop Launcher**, **Update Manager** | Ejecuta *antes* de inicializar Django: prepara `platformdirs`, genera/lee `SECRET_KEY`, migra SQLite, levanta `Uvicorn` ASGI, supervisa procesos hijos y abre la ventana `pywebview`. |
| `apps/core` | **IMPROVE** | **Django Core**, **Hardware Manager** | Servicios transversales del host: detección CPU/RAM/GPU/VRAM/disco, cálculo de perfiles de hardware, healthchecks internos y configuración base. |
| `apps/accounts` | **IMPROVE** | **Local Auth & Session Bridge**, **Keyring Vault Service** | Identidad local del usuario, auto-login seguro por token de escritorio, preferencias de interfaz/IDE y puente hacia `keyring` del SO para API keys. |
| `apps/projects` | **IMPROVE** | **Workspace Manager**, **Editor Engine (Backend API)**, **Git Manager**, **Context Engine** | Todo lo relativo al código fuente del usuario: ciclo de vida del workspace, CRUD seguro de archivos para Monaco, operaciones Git (`shell=False`), `watchdog`, índice AST `tree-sitter`, `FTS5` y `sqlite-vec`. |
| `apps/runtime` | **REFACTOR** | **Runtime Manager**, **Terminal Engine (PTY/ConPTY)**, **Download Manager** | Gestión unificada de procesos e I/O de larga duración: subproceso `llama-server`, workers asíncronos de tareas, sesiones WebSocket PTY para `xterm.js` y descargas HTTP reanudables. |
| `apps/models_registry` | **IMPROVE** | **Model Manager**, **Provider Registry** | Inventario persistente de modelos GGUF locales (metadatos binarios, hashes, cuantizaciones, roles), perfiles de proveedores remotos/locales y benchmarks. |
| `apps/inference` | **REFACTOR** | **Inference Gateway** (+ Adaptadores Locales y Remotos) | Capa de ejecución agnóstica del proveedor: enrutamiento BYOM/BYOK/BYOE, streaming unificado, detección de capacidades, conteo de tokens, costos y cancelación. |
| `apps/tools` | **REFACTOR** | **Tool Registry**, **Permission Engine** | Catálogo tipado Pydantic de herramientas nativas y motor determinista de autorización por modo (`Ask`, `Plan`, `Agent`, `Autonomous`), rutas canónicas y políticas de comandos. |
| `apps/agents` | **REFACTOR** | **Agent Orchestrator**, **Checkpoint Manager** | Máquina de estados del ciclo agéntico de 7 fases, coordinación multiagente por roles, presupuestos y creación/restauración atómica de checkpoints antes de mutar el workspace. |
| `apps/skills_mcp` | **CREATE** | **Skills Manager**, **MCP Manager** | *Única app Django nueva:* posee modelos propios (`SkillEntry`, `MCPServerConfig`, `MCPToolGrant`), descubridor jerárquico (`AGENTS.md`/`SKILL.md`/`CLAUDE.md`/`GEMINI.md`) y gestor de sesiones cliente/servidor MCP. |
| `apps/chat` | **IMPROVE** | **Conversational Surface & Streaming Controller** | Hilos conversacionales integrados en el IDE, menciones contextuales (`@file`, `@symbol`, `@diff`), streaming de bloques de pensamiento/herramientas y métricas por turno. |
| `apps/audit` | **IMPROVE** | **Audit Engine & Privacy Inspector** | Registro inmutable de herramientas, decisiones de permisos, cambios en archivos y auditoría transparente de payloads enviados a modelos locales o remotos con censura de secretos. |

---

## 2. Diagrama General de Arquitectura Objetivo

```mermaid
flowchart TB
    subgraph DesktopProcess["Proceso Principal: Desktop Shell & Launcher (desktop/)"]
        WebView["Desktop Shell (pywebview)\nDjango Templates + BLANDSKRON CSS\nMonaco Editor | xterm.js | Diff Viewer | Panels"]
        Launcher["Desktop Launcher & Process Supervisor\nplatformdirs | Dynamic Loopback Port | Update Manager"]
    end

    subgraph ASGIServer["Servidor Local: Uvicorn + Django Core ASGI (127.0.0.1:PORT)"]
        AuthCSP["Security Boundary\nLoopback Host/Origin Guard | Desktop Token | CSRF | CSP"]

        subgraph DomainApps["Monolito Modular Django (apps/)"]
            WS_CTX["Workspace & Context Engine\n(apps.projects)\nFile API | Git Manager | Tree-sitter | FTS5/Vec"]
            AGENT["Agent Orchestrator & Checkpoints\n(apps.agents)\nAsk / Plan / Agent / Autonomous | Multi-Agent"]
            PERM_TOOL["Permission Engine & Tool Registry\n(apps.tools)\nPolicy Enforcement | shell=False | Path Resolve"]
            SKILLS_MCP["Skills & MCP Manager\n(apps.skills_mcp)\nAGENTS.md / SKILL.md | MCP Client"]
            INF_GW["Inference Gateway\n(apps.inference)\nUnified Stream | Capabilities | Cancellation"]
            MOD_HW["Model, Provider & Hardware Manager\n(apps.models_registry + apps.core)"]
            RUNTIME["Runtime, PTY & Download Manager\n(apps.runtime)"]
            AUDIT["Audit Engine & Privacy Inspector\n(apps.audit + apps.accounts Keyring)"]
        end
    end

    subgraph SupervisedProcs["Subprocesos Locales Supervisados (Sin Huérfanos)"]
        LlamaSrv["llama-server / Local GGUF Worker\n(CPU / CUDA / ROCm / Vulkan / Metal)"]
        PTYProc["Shell Interactiva Usuario\n(ConPTY Windows / POSIX PTY)"]
        ToolSub["Ejecutor Efímero de Tools\n(Sandboxed / Env-Sanitized, shell=False)"]
        MCPSub["Servidores MCP Locales\n(stdio supervisado)"]
    end

    subgraph UserStorage["Datos Locales del Usuario (platformdirs + Keyring)"]
        MainDB[("kroncode.sqlite3\n(WAL Mode)")]
        IdxDB[("workspace_index.sqlite3\n(FTS5 + sqlite-vec)")]
        ModelsDir[("Directorio Modelos GGUF\nFuera de instalación y Git")]
        OSKeyring[["OS Keyring\n(API Keys & HF Tokens)"]]
    end

    subgraph OptionalExternal["Proveedores Externos Explícitos (Solo con Consentimiento / BYOK)"]
        LocalExt["Ollama / LM Studio\n(127.0.0.1)"]
        CloudAPIs["OpenAI | Anthropic | Gemini | Groq\nDeepSeek | OpenRouter | Azure | HF Hub"]
    end

    WebView <-->|"HTTP / SSE / WebSocket (127.0.0.1)"| AuthCSP
    Launcher -->|"Inicia, monitorea y cierra"| ASGIServer
    Launcher -->|"Job Objects / Process Groups"| SupervisedProcs

    AuthCSP --> WS_CTX
    AuthCSP --> AGENT
    AuthCSP --> MOD_HW
    AuthCSP --> RUNTIME

    AGENT --> SKILLS_MCP
    AGENT --> WS_CTX
    AGENT -->|"Solicita acción"| PERM_TOOL
    AGENT -->|"Solicita inferencia"| INF_GW
    PERM_TOOL -->|"Registra decisión y redacción"| AUDIT
    PERM_TOOL --> ToolSub
    SKILLS_MCP --> MCPSub
    RUNTIME <--> PTYProc
    RUNTIME -->|"Descarga GGUF SHA-256"| ModelsDir
    RUNTIME -->|"Descarga HTTPS"| CloudAPIs

    INF_GW --> MOD_HW
    INF_GW --> AUDIT
    INF_GW -->|"HTTP Loopback"| LlamaSrv
    INF_GW -.->|"Opcional Local"| LocalExt
    INF_GW -.->|"Explícito BYOK (httpx)"| CloudAPIs

    MOD_HW <--> OSKeyring
    LlamaSrv --> ModelsDir
    DomainApps <--> MainDB
    WS_CTX <--> IdxDB
```

---

## 3. Responsabilidades, Contratos y Límites de los 22 Componentes

| # | Componente | Módulo Destino | Responsabilidad Principal y Contrato Clave |
|---:|---|---|---|
| 1 | **Desktop Shell** | `desktop/shell.py` + `templates/ide/` | Ventana nativa `pywebview`, puente seguro JS↔Python mínimo (solo diálogos nativos de abrir carpeta/archivo y controles de ventana) y renderizado offline del IDE. |
| 2 | **Desktop Launcher** | `desktop/launcher.py` | Secuencia determinista de arranque: directorios `platformdirs`, `SECRET_KEY`, migraciones SQLite WAL, puerto libre loopback, arranque `Uvicorn`, supervisión de workers y apagado limpio. |
| 3 | **Django Core** | `config/` + `apps/core/` | Núcleo ASGI/ORM, autenticación local, enrutamiento HTTP/SSE/WebSocket, middleware de seguridad loopback y gestión de configuración. |
| 4 | **Workspace Manager** | `apps/projects/workspace_manager.py` | Apertura, creación, clonación y cambio de workspaces; validación canónica de rutas (`Path.resolve()`), bloqueo de directorios críticos del SO y vigilancia con `watchdog`. |
| 5 | **Editor Engine** | `apps/projects/editor_api.py` + `static/js/ide/editor.js` | Integración offline de **Monaco Editor**: lectura/escritura atómica con detección de conflictos (`etag`/`mtime`), pestañas múltiples, Diff Editor, búsqueda/reemplazo y puente LSP. |
| 6 | **Terminal Engine** | `apps/runtime/terminal.py` + `static/js/ide/terminal.js` | Sesiones interactivas **xterm.js** sobre WebSocket ASGI conectadas a `pywinpty` (ConPTY) o `ptyprocess` (POSIX PTY) con control de tamaño (`resize`) y limpieza al desconectar. |
| 7 | **Git Manager** | `apps/projects/git_manager.py` | Servicio tipado sobre Git CLI (`shell=False`): `status`, `branches`, `checkout`, `diff`, `stage/unstage`, `commit`, `log`, resolución asistida de conflictos y soporte opcional GitFlow. |
| 8 | **Agent Orchestrator** | `apps/agents/orchestrator.py` | Ejecución asíncrona del ciclo `COMPRENDER → EXPLORAR → PLANIFICAR → EJECUTAR → VALIDAR → CORREGIR → PRESENTAR`, coordinación multiagente por roles y control de presupuestos. |
| 9 | **Tool Registry** | `apps/tools/registry.py` | Catálogo único de herramientas internas y MCP con validación estricta Pydantic v2, timeout obligatorio, normalización de errores y serialización JSON Schema. |
| 10 | **Permission Engine** | `apps/tools/permissions.py` | Guardián determinista en código (nunca en prompt): evalúa `(modo_actual, herramienta, argumentos, workspace, red)` y retorna `ALLOW`, `REQUIRE_APPROVAL` o `DENY`. |
| 11 | **Context Engine** | `apps/projects/context_engine/` | Indexador incremental por SHA-256: filtrado `.gitignore`/secretos, AST `tree-sitter`, grafo de dependencias, búsqueda `FTS5`, vectores `sqlite-vec` y empaquetador por presupuesto de tokens. |
| 12 | **Inference Gateway** | `apps/inference/gateway.py` | Punto único de acceso a LLMs: unifica `chat`, `chat_stream`, `embed`, `count_tokens`, `cancel` y `health`, adaptando tool-calling según capacidades reales del modelo. |
| 13 | **Provider Registry** | `apps/models_registry/providers.py` | Catálogo y configuración de proveedores locales (`llama_server`, `llamacpp_python`, `ollama`, `lmstudio`) y remotos (`openai`, `anthropic`, `gemini`, `groq`, `deepseek`, `openrouter`, `azure`, `custom`). |
| 14 | **Model Manager** | `apps/models_registry/manager.py` | Explorador Hugging Face, importador de archivos/carpetas GGUF externos y multi-shard, lector binario de cabeceras GGUF, asignación de modelos por rol y benchmarks locales. |
| 15 | **Hardware Manager** | `apps/core/hardware.py` | Detección de CPU, RAM, GPU, VRAM, memoria unificada, disco y backends (`CUDA`, `ROCm`, `Vulkan`, `Metal`, `SYCL`, `CPU`); cálculo anti-OOM de `n_ctx`/`n_gpu_layers` y fallback a CPU. |
| 16 | **Skills Manager** | `apps/skills_mcp/skills.py` | Descubrimiento, resolución de prioridades, CRUD visual e inyección segura de `AGENTS.md`, `CLAUDE.md`, `GEMINI.md`, `SKILL.md` y paquetes `KronForge`. |
| 17 | **MCP Manager** | `apps/skills_mcp/mcp_client.py` | Cliente Model Context Protocol (`stdio` y `HTTP/SSE`) con aislamiento de entorno, registro dinámico de tools bajo namespace `mcp__<server>__<tool>` y gobernanza en `Permission Engine`. |
| 18 | **Runtime Manager** | `apps/runtime/supervisor.py` | Supervisor central de workers asíncronos, procesos `llama-server`, colas de trabajo con heartbeats y apagado coordinado mediante grupos de procesos / Windows Job Objects. |
| 19 | **Download Manager** | `apps/runtime/downloader.py` | Motor asíncrono de descargas grandes (GGUF / runtimes) con soporte HTTP `Range` (pausa/reanudación), cálculo de ETA/velocidad, pre-chequeo de disco libre y validación SHA-256. |
| 20 | **Audit Engine** | `apps/audit/engine.py` | Registro append-only de acciones de usuario/agente, cambios en archivos, decisiones de permisos y tráfico hacia proveedores externos, con redacción avanzada de secretos. |
| 21 | **Checkpoint Manager** | `apps/agents/checkpoints.py` | Instantáneas atómicas previas a ediciones del agente (árbol Git sombra en `.kroncode/checkpoints/` o backup por contenido) que restauran cambios del agente sin tocar trabajo previo del humano. |
| 22 | **Update Manager** | `desktop/updater.py` | Verificador opt-in de nuevas versiones firmadas, validación criptográfica de checksums/firmas, respaldo automático de `kroncode.sqlite3` antes de migrar y preservación de modelos. |

---

## 4. Estrategias de Comunicación Interna y Concurrencia

1. **Frontend Desktop ↔ Django Core:**
   - **HTTP JSON / HTML Templates (`127.0.0.1:<port>`):** Navegación base, CRUD de configuraciones, lectura/escritura de archivos del editor y operaciones Git.
   - **Server-Sent Events (SSE asíncrono):** Streaming unidireccional de tokens de chat, progreso de descargas de modelos y flujo de eventos del `Agent Orchestrator` (reconexión automática nativa del navegador).
   - **WebSockets ASGI (servidos directamente por `Uvicorn`):** Reservados estrictamente donde se requiere **baja latencia bidireccional full-duplex**: sesiones interactivas de terminal (`xterm.js` ↔ `PTY/ConPTY`) y canal JSON-RPC de `Monaco` ↔ `LSP`. *No requiere Redis.*
2. **Django Core ↔ Subproceso de Inferencia Local (`llama-server`):**
   - Comunicación HTTP/SSE sobre loopback (`127.0.0.1:<inference_port>`) gestionada por `httpx.AsyncClient` con token interno efímero (`--api-key`). Elimina bloqueos del GIL de Python, aísla fallos de memoria C++ y permite cancelar generaciones instantáneamente cerrando el stream TCP.
3. **Concurrencia en SQLite:**
   - Activación obligatoria al conectar (`connection_created` signal) de:
     ```sql
     PRAGMA journal_mode = WAL;
     PRAGMA synchronous = NORMAL;
     PRAGMA busy_timeout = 5000;
     PRAGMA foreign_keys = ON;
     ```
   - El índice pesado de código (`FTS5` + `sqlite-vec`) se almacena en una base SQLite **separada por workspace** en `user_cache_dir/indexes/<workspace_hash>.sqlite3`, evitando contención de escritura con la base transaccional principal (`kroncode.sqlite3`) y permitiendo regenerar el índice en cualquier momento sin afectar conversaciones ni auditoría.

---

## 5. Diagrama de Secuencia End-to-End (Arranque Desktop + Ciclo Agéntico Seguro)

```mermaid
sequenceDiagram
    autonumber
    actor Dev as Desarrollador
    participant DL as Desktop Launcher
    participant UV as Django ASGI (Uvicorn)
    participant Shell as Desktop Shell (pywebview)
    participant Agt as Agent Orchestrator
    participant Perm as Permission Engine
    participant Ckp as Checkpoint Manager
    participant Ctx as Context Engine
    participant GW as Inference Gateway
    participant LLM as Local GGUF / Remote API
    participant Tool as Tool Executor (shell=False)
    participant Aud as Audit Engine

    Dev->>DL: Ejecuta KronCode
    DL->>DL: Inicializa platformdirs, SECRET_KEY, SQLite WAL & migrate
    DL->>UV: Inicia Uvicorn en 127.0.0.1:<free_port> + Desktop Session Token
    UV-->>DL: /api/core/ping -> 200 OK
    DL->>Shell: Abre ventana nativa pywebview
    Dev->>Shell: Solicita tarea en Agent Mode ("Refactoriza validador y corre tests")
    Shell->>UV: POST /api/agents/sessions/ (SSE Stream)
    UV->>Agt: Encola sesión asíncrona en Runtime Manager
    Agt->>Ctx: Consulta símbolos AST + FTS5 dentro de presupuesto n_ctx
    Ctx-->>Agt: Contexto relevante (excluyendo .env y secretos)
    Agt->>GW: ChatRequest (turnos + tools + CancellationToken)
    GW->>Aud: Registra metadatos de contexto (Local vs Remoto)
    GW->>LLM: Stream inferencia
    LLM-->>GW: ToolCall: replace_file_content("services.py", ...)
    GW-->>Agt: ToolCall estructurado
    Agt->>Perm: Evalúa (mode=AGENT, tool=replace_file_content, path)
    Perm-->>Agt: REQUIRE_APPROVAL (ruta canónica verificada)
    Agt-->>Shell: Evento SSE: step_waiting_approval + Diff Preview
    Dev->>Shell: Revisa Diff en Monaco y pulsa "Aprobar paso"
    Shell->>UV: POST /api/agents/steps/<id>/approve/
    UV->>Ckp: Crea snapshot previo de "services.py"
    Ckp-->>UV: checkpoint_id
    UV->>Tool: Ejecuta escritura atómica
    Tool->>Aud: Registra AuditEvent redactado + checkpoint_id
    UV->>Agt: Reanuda bucle -> Ejecuta run_tests (shell=False) -> Valida -> Presenta
    Agt-->>Shell: Evento SSE: session_completed + evidencias de tests
```

---

## 6. Diagrama de Despliegue Local Multiplataforma

```mermaid
flowchart LR
    subgraph HostOS["Equipo del Usuario (Windows x64/ARM64 | Linux x64/ARM64 | macOS Apple Silicon/Intel)"]
        subgraph InstallDir["Directorio de Instalación (Solo Lectura)\nEj: Program Files/KronCode | /opt/kroncode | KronCode.app"]
            Exe["KronCode Executable\n(PyInstaller --onedir + Python 3.12 Runtime)"]
            DjangoBundle["Django Core + Apps + Static Vendor\n(Monaco, xterm.js, DOMPurify, Icons)"]
        end

        subgraph UserData["Directorio de Datos del Usuario (platformdirs)\nEj: %LOCALAPPDATA%/KronCode | ~/.local/share/kroncode"]
            DB[("kroncode.sqlite3")]
            Cache[("indexes/*.sqlite3\nlogs/")]
            Runtimes["runtimes/llama-server/\n(CPU / Vulkan / CUDA / Metal)"]
            Models[("models/*.gguf\n(O rutas externas registradas)")]
        end

        subgraph NativeOS["Servicios Nativos del SO"]
            WV["Motor Web Nativo\n(Edge WebView2 / WKWebView / WebKitGTK)"]
            KR["Llavero Seguro del SO\n(Credential Manager / Keychain / SecretService)"]
            GitBin["Git CLI / Herramientas del Proyecto"]
        end

        subgraph UserRepos["Repositorios del Desarrollador"]
            Repo["Carpeta Workspace Local\n(+ .kroncode/checkpoints/)"]
        end
    end

    Exe --> DjangoBundle
    Exe <--> WV
    Exe <--> DB
    Exe <--> Cache
    Exe --> Runtimes
    Runtimes --> Models
    Exe <--> KR
    Exe --> GitBin
    Exe <--> Repo
```
