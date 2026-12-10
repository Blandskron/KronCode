# Arquitectura Actual Documentada — Blandskron AI (Baseline v1.0 / Ciclo 12)

> **Documento:** Fotografía Arquitectónica Real del Sistema Antes de la Evolución a KronCode
> **Fecha:** 2026-12-10
> **Importante:** Este documento describe **lo que el código fuente realmente ejecuta hoy**, diferenciándolo explícitamente de las intenciones no conectadas de `ARCHITECTURE.md` inicial.

---

## 1. Vista General del Estado Real

El sistema actual es un **monolito web Django 5.0** con base de datos `db.sqlite3` en la raíz del repositorio y diez aplicaciones registradas en `INSTALLED_APPS`. A nivel de interfaz cuenta con un sistema de diseño moderno con tokens CSS propios (`static/css/base.css`), soporte de temas claro/oscuro/sistema y cuatro secciones visibles: **Panel** (`/accounts/profile/`), **Conversaciones** (`/chat/`), **Workspaces** (`/projects/`) y **Agente de código** (`/agents/`).

```mermaid
flowchart TD
    subgraph Browser["Navegador Web (Usuario Local)"]
        UI["Django Templates + Vanilla JS\n(theme.js, app.js, chat.js)"]
        CDN["CDNs Externos\n(marked.min.js, highlight.min.js)"]
    end

    subgraph DjangoProc["Proceso Web Django (manage.py runserver)"]
        URLs["config.urls\n(core, accounts, chat, projects, agents)"]
        ViewsChat["apps.chat.views\n(StreamingHttpResponse SSE)"]
        ViewsProj["apps.projects.views\n(WorkspaceService)"]
        ViewsAgent["apps.agents.views\n(AgentOrchestrator síncrono)"]
        InfReg["apps.inference\n(LlamaCppBackend / MockBackend in-process)"]
        ToolReg["apps.tools\n(ToolRegistry + builtins.py con shell=True)"]
    end

    subgraph DeadSurface["Superficie Declarada pero Desconectada"]
        ModReg["apps.models_registry\n(LocalModel sin rutas/vistas)"]
        Runtime["apps.runtime\n(InferenceJob + run_ai_worker --backend mock)"]
        AuditUI["apps.audit\n(AuditEvent puenteado por Orchestrator)"]
        SkillsDir["skills/*.md\n(Nunca leídas en runtime)"]
        ChannelsPkg["channels / daphne\n(En requirements.txt, fuera de settings/asgi)"]
    end

    subgraph Storage["Sistema de Archivos Local"]
        SQLite[("db.sqlite3 en BASE_DIR")]
        GGUF[("models/*.gguf via .env LLM_MODEL_PATH")]
        WS[("Carpeta Workspace del Usuario")]
    end

    CDN -.->|"Falla si está offline"| UI
    UI -->|"HTTP POST / GET / SSE"| URLs
    URLs --> ViewsChat
    URLs --> ViewsProj
    URLs --> ViewsAgent

    ViewsChat -->|"Instancia y llama load() por request"| InfReg
    ViewsAgent -->|"Bloquea HTTP durante run_step()"| InfReg
    ViewsAgent -->|"Llama tool['func'] directo (salta execute_tool)"| ToolReg

    InfReg --> GGUF
    ViewsProj --> WS
    ToolReg -->|"subprocess(shell=True) / IO"| WS
    ViewsChat --> SQLite
    ViewsAgent --> SQLite
    ViewsProj --> SQLite
    Runtime -.->|"Polling cada 2s sobre tabla vacía"| SQLite
```

---

## 2. Mapa Real de Aplicaciones Django (`apps/`)

| App Django | Modelos en BD | Rutas Expuestas | Estado Operativo Real |
|---|---|---|---|
| `apps.core` | Ninguno | `/api/core/health/` | Devuelve JSON público con `% CPU` y `% RAM` vía `psutil`. |
| `apps.accounts` | `User`, `UserPreferences` | `/accounts/login/`, `logout/`, `register/`, `profile/` | Autenticación funcional y dashboard real; `UserPreferences` nunca se consulta ni actualiza. |
| `apps.chat` | `ChatThread`, `ChatMessage` | `/chat/`, `new/`, `<id>/`, `<id>/delete/`, `<id>/stream/` | Hilos y streaming SSE funcionales con turnos tipados (`ChatRequest`). Sin herramientas, métricas ni cancelación en backend. |
| `apps.projects` | `Workspace` | `/projects/`, `<pk>/`, `<pk>/delete/` | Registra carpetas locales, navega árbol de directorios y ejecuta búsqueda lineal en Python. No abre contenido de archivos. |
| `apps.agents` | `AgentSession`, `AgentStep` | `/agents/`, `new/`, `<pk>/`, `<pk>/approve/` | Ejecuta una iteración ReAct síncrona por cada POST HTTP. Pausa solo en `replace_file_content` (`dry_run=True`). |
| `apps.tools` | Ninguno | Ninguna | Registra 9 herramientas en memoria al iniciar Django (`ToolsConfig.ready`). |
| `apps.inference` | Ninguno | Ninguna | Define contratos Pydantic y adaptadores `LlamaCppBackend` / `MockBackend` cargados dentro del mismo proceso llamador. |
| `apps.models_registry` | `LocalModel` | Ninguna | Inactivo; tabla vacía no conectada al motor ni a la UI. |
| `apps.runtime` | `InferenceJob` | Ninguna | Desconectado del flujo web; `run_ai_worker` procesa `InferenceJob`, que nadie crea. |
| `apps.audit` | `AuditEvent` | Ninguna | `redact_secrets` operativo, pero `AuditEvent` solo se invoca en `ToolRegistry.execute_tool`, método que el orquestador actual omite. |

---

## 3. Flujos de Ejecución Actuales y Cuellos de Botella

### 3.1 Flujo Real de Chat (`chat_stream`)
1. El navegador envía `POST /chat/<id>/stream/` con `{"message": "..."}` vía `fetch()`.
2. `apps.chat.views.chat_stream` guarda `ChatMessage(role='user')`, instancia `LlamaCppBackend()` **nuevo** y llama a `backend.load(settings.LLM_MODEL_PATH)` dentro del hilo de la vista.
3. Recupera los últimos 10 mensajes (`order_by('-created_at')[:10]`), construye `ChatRequest` y devuelve `StreamingHttpResponse` con `backend.chat_stream(req)`.
4. Al terminar el bucle, guarda `ChatMessage(role='assistant')`. Si el usuario pulsa "Detener", `AbortController` corta en el cliente, pero el generador no persiste la respuesta parcial ni expone cancelación explícita del cómputo.

### 3.2 Flujo Real del Agente (`AgentOrchestrator.run_step`)
1. El usuario crea sesión (`POST /agents/new/`). La vista crea `AgentSession`, instancia `AgentOrchestrator(session)` (que vuelve a cargar el modelo GGUF desde disco) y llama sincrónicamente a `run_step()` antes de responder el redirect HTTP.
2. `run_step()` serializa los 9 esquemas JSON de `ToolRegistry` en el mensaje `system`, concatena todos los pasos previos aprobados en el mensaje `user` e invoca `self.backend.chat(req)`.
3. Si el texto resultante comienza por `TERMINADO:`, cierra la sesión; si es un JSON exacto `{"tool_name": ..., "tool_args": ...}`, busca la herramienta:
   - Si es `replace_file_content`, fuerza `dry_run=True`, guarda el diff en `tool_result` y pasa a `waiting_approval`.
   - Para **cualquier otra herramienta** (incluido `run_command` con `shell=True`), la ejecuta **de inmediato sin aprobación humana** y sin pasar por `ToolRegistry.execute_tool()`.
4. Si la sesión queda en `running`, el usuario debe pulsar manualmente el botón *"Ejecutar siguiente iteración"* en `templates/agents/detail.html` para avanzar un paso más.

---

## 4. Activos Sólidos que se Conservan como Cimiento de KronCode

1. **Monolito Django limpio y bien particionado por dominios** (`ADR-0001`), fácil de razonar y sin sobreingeniería de microservicios.
2. **Contratos conversacionales tipados en Pydantic v2** (`ChatTurn`, `ChatRequest`, `GenerationResult`, `HealthResult` en `apps/inference/contracts.py`) y corrección probada de plantillas de chat GGUF (Sprint 14.0).
3. **Registro declarativo de herramientas con esquemas JSON automáticos** (`apps/tools/registry.py`).
4. **Sistema de diseño visual BLANDSKRON** (`static/css/base.css`, `code-theme.css`, `theme.js`, `app.js`, `_icons.html`): accesible, rápido, sin frameworks pesados y con soporte impecable de temas claro/oscuro/sistema.
