# Auditoría Integral del Repositorio Existente (Blandskron AI → KronCode)

> **Documento:** Diagnóstico Técnico 100 % Verificado contra Código Fuente
> **Fecha de auditoría:** 2026-12-10
> **Commit auditado:** `c3018d1` (rama `main`, post-Ciclo 12 y Sprint 14.0)
> **Alcance temporal:** Los hallazgos describen ese commit. Consulta la [arquitectura actual](../architecture/current_architecture.md) y las [tareas cerradas de Foundation](../roadmap/phases/phase_01_foundation.md) para ver las remediaciones.
> **Metodología:** Inspección directa de la totalidad de archivos Python, configuraciones, migraciones, pruebas, plantillas HTML, hojas CSS, scripts JavaScript, scripts PowerShell/Bash, skills y ADRs. Ninguna funcionalidad se dio por implementada por el solo hecho de figurar en `README.md`, `ARCHITECTURE.md` o `roadmap.md`.

---

## 1. Resumen Ejecutivo del Diagnóstico

El repositorio actual de **Blandskron AI** posee una **base arquitectónica limpia, bien intencionada y un sistema de diseño frontend de alta factura técnica** (renovado en el Ciclo 12), además de una corrección reciente crucial en el contrato conversacional de `llama-cpp-python` (Sprint 14.0).

Sin embargo, la auditoría de código revela una **brecha significativa entre la arquitectura declarada en `ARCHITECTURE.md` / `SECURITY.md` / `roadmap.md` (que marcan los Ciclos 7 a 11 como "COMPLETADOS" en v1.0) y la implementación real en ejecución**:

1. **Desconexión arquitectónica crítica (Servidor vs Worker):** `ARCHITECTURE.md` afirma que Django delega la inferencia al proceso `run_ai_worker` y transmite tokens vía Django Channels. **Realidad en código:** `channels` y `daphne` están en `requirements.txt`, pero **ni siquiera están en `INSTALLED_APPS` ni configurados en `config/asgi.py`**. Tanto `apps/chat/views.py` como `apps/agents/orchestrator.py` instancian el backend y cargan el modelo GGUF **dentro del propio proceso web en cada petición**, mientras `run_ai_worker` hace polling sobre `InferenceJob`, tabla en la que ninguna vista escribe jamás.
2. **Cuatro aplicaciones desconectadas de la interfaz:** `apps/models_registry`, `apps/runtime`, `apps/inference` y `apps/audit` carecen de `urls.py` y sus `views.py` son archivos stub vacíos de 66 bytes.
3. **Vulnerabilidades de seguridad activas que contradicen `SECURITY.md` y `ADR-0004`:**
   - `SECURITY.md` y `ADR-0004` declaran que `shell=True` está estrictamente prohibido. **Realidad en código:** `apps/tools/builtins.py` utiliza `subprocess.run(..., shell=True)` en **6 invocaciones distintas** (`run_command`, `run_tests`, `git_status`, `git_commit` x2 y `git_restore`), permitiendo inyección arbitraria de comandos (ej. en `git_restore` o `git_add` mediante argumentos no escapados, y ejecución irrestricta en `run_command`).
   - **XSS almacenado y en streaming:** `static/js/chat.js` convierte la salida del modelo con `marked.parse()` y la asigna directamente a `innerHTML` sin sanitizar.
   - **Bypass de Path Traversal por Symlinks/Junctions e IDOR en Tools:** `WorkspaceService.is_safe_path()` usa `os.path.abspath()` en lugar de `os.path.realpath()` / `Path.resolve()`, por lo que un enlace simbólico o *NTFS junction* dentro del workspace escapa a cualquier ruta del sistema. Además, las herramientas en `builtins.py` consultan `Workspace.objects.get(id=args['workspace_id'])` sin verificar propiedad del usuario ni excluir archivos `.env` / llaves privadas en `read_file`.
   - **Credenciales por defecto inseguras en scripts:** `setup.ps1` y `setup.sh` crean automáticamente un superusuario `admin` con contraseña `admin` y copian un `DJANGO_SECRET_KEY` estático desde `.env.example`.
4. **Cobertura de pruebas incompleta y defectuosa:** De 10 aplicaciones Django, **6 tienen archivos `tests.py` vacíos** (`accounts`, `agents`, `core`, `inference`, `models_registry`, `runtime`). En `apps/tools/tests.py`, las líneas 7-65 están duplicadas y sobreescritas por una segunda definición idéntica de `class TestRunCommand` en las líneas 72-140.

---

## 2. Clasificación Resumen de Componentes

| Componente / Ruta | Estado Real | Clasificación | Justificación Resumida |
|---|---|---|---|
| `config/` (`settings`, `urls`, `asgi`, `wsgi`) | Parcialmente operativo | **IMPROVE** | Base Django 5.0 limpia, pero requiere `STATIC_ROOT`, configuración dinámica `platformdirs`, SQLite WAL, `LANGUAGE_CODE='es'`, `SECRET_KEY` por instalación y ruteo WebSocket ASGI real. |
| `apps/core` | Mínimo (13 líneas) | **IMPROVE** | Solo expone `/api/core/health/` público sin auth. Debe evolucionar para alojar utilidades transversales, `HardwareManager`, bootstrap local y endpoints de salud autenticados. |
| `apps/accounts` | Funcional básico | **IMPROVE** | Login/registro/perfil funcionan con `AbstractUser`, pero `UserPreferences` no se usa, falta modo single-user auto-autenticado opcional para Desktop y gestión de credenciales con `keyring`. |
| `apps/audit` | Solo escritura parcial | **IMPROVE** | `redact_secrets` funciona y tiene tests, pero `AuditEvent` no tiene vistas, no captura login/logout ni lecturas sensibles, ni garantiza inmutabilidad frente a borrados. |
| `apps/chat` | Funcional con deuda | **IMPROVE** | Streaming SSE y turnos con rol (`ChatRequest`) funcionan bien tras Sprint 14.0; faltan tool-calling en chat, métricas de tokens, cancelación real en backend y gestión de hilos. |
| `apps/inference` | Base limpia pero local-only | **REFACTOR** | Buen contrato inicial Pydantic (`ChatRequest`, `GenerationResult`), pero `load()` por instancia recarga el modelo en cada request y solo soporta `llamacpp` in-process y `mock`. Debe evolucionar al **Universal Inference Gateway**. |
| `apps/models_registry` | Stub con modelo huérfano | **IMPROVE** | `LocalModel` existe en BD pero nada lo lee ni escribe. Debe expandirse para convertirse en el **KronCode Model Manager** y registro de proveedores/capacidades. |
| `apps/projects` | Explorador básico de solo lectura | **IMPROVE** | Valida existencia de carpeta y lista árbol/grep básico, pero no lee archivos en UI, no usa `pathspec` pese a estar instalado y `is_safe_path` no resuelve symlinks. Evolucionará a **Workspace Manager & Context Engine**. |
| `apps/runtime` | Desconectado | **REFACTOR** | `InferenceJob` y `run_ai_worker` no están conectados ni al chat ni a los agentes y usan `GenerationRequest` crudo obsoleto. Debe refactorizarse en el **Runtime & Worker Supervisor** real (inferencia, ejecuciones, descargas, PTY). |
| `apps/tools` | Operativo pero inseguro | **REFACTOR** | `ToolRegistry` con Pydantic es un buen patrón, pero `builtins.py` viola `SECURITY.md` con `shell=True`, carece de `PermissionEngine` por modo y no protege archivos secretos. |
| `apps/agents` | Prototipo síncrono | **REFACTOR** | `AgentOrchestrator` bloquea la petición HTTP, parsea un único JSON plano por texto, no lee `skills/` y carece de modos (`Ask`/`Plan`/`Agent`/`Autonomous`), checkpoints y aprobación/rechazo por paso. |
| `templates/` y `static/` | Alta calidad visual (Ciclo 12) | **KEEP / IMPROVE** | El sistema de diseño BLANDSKRON (`base.css`, `theme.js`, `app.js`, `_icons.html`) es excelente y debe **conservarse (`KEEP`)**. Se debe **mejorar (`IMPROVE`)** vendorizando assets CDN, añadiendo `DOMPurify` y construyendo el layout IDE (`Monaco` + `xterm.js`). |
| `skills/` y `.agents/skills/` | Desconectado del runtime | **IMPROVE** | Existen plantillas Markdown bien concebidas, pero `apps/agents` nunca las carga. Debe evolucionar al **Skills & MCP Manager** jerárquico. |
| Scripts raíz (`setup.*`, `start.*`, `download_model.ps1`) | Scripts manuales de dev | **REPLACE** (para usuario final) / **IMPROVE** (para dev) | Útiles solo para desarrolladores con Python preinstalado; contienen `admin/admin` hardcodeado y usan `runserver`. Para usuarios finales se reemplazan por el **Desktop Launcher** e instaladores nativos. |
| `db.sqlite3` versionado en raíz | Defecto de higiene Git | **REMOVE** (del tracking/raíz de distribución) | Aunque `.gitignore` incluye `db.sqlite3` en la línea 61, existe un archivo local de 221 KB en el directorio de trabajo; en KronCode la BD vivirá en `platformdirs.user_data_dir("KronCode")`. |
| **Desktop Launcher & Packaging** | Inexistente | **CREATE** | Nuevo subsistema (`desktop/`) con `pywebview`, `Uvicorn` programático, gestión de puertos/procesos, especificaciones `PyInstaller` e instaladores multiplataforma. |
| **Permission Engine & Checkpoints** | Inexistente | **CREATE** | Nuevo motor transversal verificable por código para políticas de modos, validación de comandos sin shell, aislamiento y snapshots reversibles de archivos/Git. |
| **Context Engine (AST + FTS5 + Vec)** | Inexistente | **CREATE** | Nuevo motor de indexación incremental con `tree-sitter`, SQLite `FTS5`, `sqlite-vec` opcional y *file watchers*. |
| **MCP Client / Ecosystem Adapters** | Inexistente | **CREATE** | Nuevo subsistema de integración con Model Context Protocol y contratos opcionales para el ecosistema Kron. |

---

## 3. Auditoría Detallada Componente por Componente

### 3.1 `config/` (`settings.py`, `urls.py`, `asgi.py`, `wsgi.py`, `.env.example`)
1. **Responsabilidad actual:** Configuración global del monolito Django, definición de apps instaladas, conexión SQLite, cabeceras básicas de seguridad y enrutamiento raíz.
2. **Estado real de implementación:** Operativo para desarrollo local con `manage.py runserver`.
3. **Funcionalidades operativas:** Carga `.env` con `python-dotenv`, define `AUTH_USER_MODEL = 'accounts.User'`, middlewares estándar de seguridad/CSRF/sesiones/clickjacking (`X_FRAME_OPTIONS = 'DENY'`), enruta `admin/`, `api/core/`, `accounts/`, `chat/`, `projects/` y `agents/`.
4. **Funcionalidades incompletas o simuladas:**
   - `config/asgi.py` expone únicamente `get_asgi_application()` estándar HTTP; no hay `ProtocolTypeRouter` de Django Channels a pesar de lo escrito en `ARCHITECTURE.md` línea 10 y 28.
   - `config/urls.py` omite por completo `apps.models_registry`, `apps.inference`, `apps.runtime`, `apps.audit` y `apps.tools`.
   - `.env.example` define `MODEL_PATH`, `MAX_TOKENS` y `TEMPERATURE`, mientras que `config/settings.py` lee `LLM_MODEL_PATH` e `INFERENCE_BACKEND` (desalineación de nombres de variables).
5. **Deuda técnica:**
   - `LANGUAGE_CODE = 'en-us'` y `TIME_ZONE = 'UTC'` mientras toda la interfaz HTML está redactada en español (provoca mensajes de validación de formularios en inglés).
   - Ausencia de `STATIC_ROOT` y de servidor de estáticos para `DEBUG=False` (rompe estilos fuera de `runserver`).
   - Ruta de `db.sqlite3` acoplada a `BASE_DIR / 'db.sqlite3'` (inviable cuando la aplicación se instala en `C:\Program Files` o `/opt/` de solo lectura).
   - SQLite sin configuración `WAL` ni `busy_timeout`.
6. **Vulnerabilidades:**
   - Fallback inseguro de clave secreta en `settings.py:11`: `'django-insecure-fallback-key-do-not-use-in-prod'`.
   - Falta `Content-Security-Policy` (CSP) y validación explícita de `CSRF_TRUSTED_ORIGINS` para puerto dinámico loopback.
   - `X_FRAME_OPTIONS = 'DENY'` deberá ajustarse cuidadosamente si algún subcomponente interno lo requiere, manteniéndolo bloqueado frente a orígenes externos.
7. **Dependencias:** Internas: todas las `INSTALLED_APPS`. Externas: `Django`, `python-dotenv`.
8. **Posibilidades de reutilización:** Alta (estructura limpia y estándar).
9. **Cambios necesarios:** Soportar configuración basada en `platformdirs`, autogeneración de `SECRET_KEY` persistida en directorio de usuario/keyring, SQLite WAL, `STATIC_ROOT` + servicio local de estáticos en ASGI, `LANGUAGE_CODE = 'es'`, y router ASGI para HTTP + SSE + WebSockets (terminal PTY y eventos de agente).
10. **Pruebas existentes y faltantes:** Sin pruebas de configuración; faltan tests de arranque con `DEBUG=False`, migraciones limpias en directorio externo y cabeceras CSP/Host.
- **Clasificación:** **IMPROVE**.

---

### 3.2 `apps/accounts`
1. **Responsabilidad actual:** Modelo de usuario (`User`), preferencias (`UserPreferences`), login, logout, registro y vista de panel principal (`profile`).
2. **Estado real de implementación:** Parcialmente operativo.
3. **Funcionalidades operativas:** Login, logout, registro con `UserCreationForm` y dashboard `profile` que consulta conteos reales de conversaciones, workspaces, sesiones y esquemas del `ToolRegistry`.
4. **Funcionalidades incompletas o simuladas:** `UserPreferences` (campo `theme` con solo `light`/`dark`) tiene tabla migrada (`0001_initial.py`) pero ninguna vista lo lee ni actualiza; falta la opción `system` que sí existe en `static/js/theme.js`; no hay vista de ajustes ni cambio de contraseña.
5. **Deuda técnica:** En una aplicación de escritorio *local-first* monousuario, obligar a registrarse e iniciar sesión con usuario/contraseña en cada apertura de ventana añade fricción innecesaria salvo que el usuario active bloqueo por contraseña local.
6. **Vulnerabilidades:** Creación de cuenta `admin/admin` en `setup.ps1:36-38` y `setup.sh:32-33`; registro abierto (`/accounts/register/`) sin restricción si alguien expusiera el puerto en red local.
7. **Dependencias:** Internas: `apps.tools.registry` (leído en `views.profile`), `apps.chat` (relación inversa `user.threads`). Externas: `django.contrib.auth`.
8. **Posibilidades de reutilización:** Alta; mantener `AUTH_USER_MODEL = 'accounts.User'` preserva compatibilidad total con las migraciones existentes.
9. **Cambios necesarios:** Añadir "Modo Perfil Local Automático" para Desktop (autenticación transparente mediante token de sesión inyectado entre `Desktop Launcher` y `pywebview`, con PIN/contraseña opcional), sincronizar `UserPreferences` (`system`/`light`/`dark`, idioma, atajos, políticas por defecto) e integrar `keyring` para API keys de proveedores.
10. **Pruebas existentes y faltantes:** `apps/accounts/tests.py` vacío (3 líneas). Faltan pruebas de autenticación local, bloqueo de acceso sin token de sesión desktop y persistencia de preferencias.
- **Clasificación:** **IMPROVE**.

---

### 3.3 `apps/audit`
1. **Responsabilidad actual:** Registro de eventos de auditoría (`AuditEvent`) y utilidad de censura de secretos (`redact_secrets`).
2. **Estado real de implementación:** Solo backend parcial sin UI.
3. **Funcionalidades operativas:** Modelo `AuditEvent` migrado; `redact_secrets()` filtra claves AWS (`AKIA...`), tokens Bearer, tokens GitHub (`ghp_...`) y asignaciones `password/secret/api_key/token`.
4. **Funcionalidades incompletas o simuladas:** `apps/audit/views.py` es un stub vacío; no existe `urls.py`; las acciones `login`, `logout` y `system` definidas en `ACTION_CHOICES` nunca se emiten en todo el código.
5. **Deuda técnica:** `AuditEvent` almacena solo un `description` en texto libre sin campos estructurados (`workspace_id`, `session_id`, `tool_name`, `permission_decision`, `provider`, `is_remote`, `payload_hash`), dificultando filtros y trazabilidad de privacidad.
6. **Vulnerabilidades:** `redact_secrets` no cubre formatos modernos críticos como claves OpenAI (`sk-proj-...`), Anthropic (`sk-ant-...`), Google AI (`AIza...`), Hugging Face (`hf_...`), bloques PEM (`-----BEGIN PRIVATE KEY-----`) ni cadenas de conexión URL (`postgres://user:pass@host`).
7. **Dependencias:** Internas: `settings.AUTH_USER_MODEL`. Externas: `re` (stdlib).
8. **Posibilidades de reutilización:** Alta como base del **Audit Engine**.
9. **Cambios necesarios:** Ampliar patrones de redacción de secretos, añadir metadatos estructurados en `AuditEvent` (incluyendo auditoría de envíos a proveedores remotos y decisiones de `PermissionEngine`), conectar señales de auth/sistema y crear interfaz filtrable/exportable en el IDE.
10. **Pruebas existentes y faltantes:** `apps/audit/tests.py` tiene **4 tests unitarios reales** para `redact_secrets`. Faltan tests de nuevos tokens API, PEM, señales de auditoría, vistas filtrables e inmutabilidad.
- **Clasificación:** **IMPROVE**.

---

### 3.4 `apps/chat`
1. **Responsabilidad actual:** Gestión de hilos conversacionales (`ChatThread`), mensajes (`ChatMessage`) y endpoint de streaming SSE (`chat_stream`).
2. **Estado real de implementación:** Operativo y recientemente corregido en formato de turnos (Sprint 14.0).
3. **Funcionalidades operativas:** Listado, creación con `system_prompt`, eliminación de hilos, sala de chat y streaming SSE (`StreamingHttpResponse`) usando `ChatRequest` con turnos tipados (`system`, `user`, `assistant`) y autogeneración de título en el primer mensaje.
4. **Funcionalidades incompletas o simuladas:**
   - No puede invocar herramientas del `ToolRegistry`.
   - No guarda métricas (`prompt_tokens`, `completion_tokens`, modelo utilizado, latencia, `finish_reason`).
   - No permite cancelar la generación en el servidor, renombrar conversaciones, editar `system_prompt`, regenerar respuestas ni adjuntar archivos/fragmentos de código del workspace (`@file`, `@symbol`).
5. **Deuda técnica:**
   - `chat_stream` (`apps/chat/views.py:58-65`) instancia `BackendClass()` y ejecuta `backend.load(settings.LLM_MODEL_PATH)` **en cada petición HTTP** porque `backend` no es un singleton ni un cliente hacia un worker persistente. Con un GGUF de 5 GB, cada mensaje recarga el modelo desde disco y lo destruye al recolectar basura.
   - Ventana de contexto truncada de forma fija a `[:10]` mensajes sin contar tokens reales (`count_tokens()`).
   - `StreamingHttpResponse` usa un generador síncrono que bloquea un hilo WSGI/ASGI durante toda la generación.
6. **Vulnerabilidades:** Si se envía un payload JSON malformado en `json.loads(request.body)` (`views.py:42`), lanza `JSONDecodeError` no controlado (HTTP 500); además la salida se renderiza sin sanitizar en `chat.js` (ver `static/`).
7. **Dependencias:** Internas: `apps.inference.registry`, `apps.inference.contracts`. Externas: Django.
8. **Posibilidades de reutilización:** Alta; el modelo de hilos/mensajes y el protocolo SSE son reutilizables como base conversacional del panel lateral del IDE y del `Ask Mode`.
9. **Cambios necesarios:** Conectar al `InferenceGateway` persistente (sin recargar modelo por request), soportar menciones contextuales (`@archivo`, `@carpeta`, `@selección`), streaming asíncrono ASGI con endpoint de cancelación real, persistencia de métricas/costos y visualización de pasos de herramientas.
10. **Pruebas existentes y faltantes:** `apps/chat/tests.py` cuenta con **8 pruebas sólidas** (5 de formato de turnos/SSE + 3 de secuencias de parada Llama 3). Faltan pruebas de cancelación, manejo de errores a mitad de stream, recorte por presupuesto de tokens y menciones de contexto.
- **Clasificación:** **IMPROVE**.

---

### 3.5 `apps/core`
1. **Responsabilidad actual:** Endpoint único `/api/core/health/` que retorna porcentaje de CPU y RAM usando `psutil`.
2. **Estado real de implementación:** Mínimo (stub funcional).
3. **Funcionalidades operativas:** `health_check` devuelve JSON con `cpu_percent` y `ram_percent` consumido cada 15 s por `static/js/app.js`.
4. **Funcionalidades incompletas o simuladas:** No informa estado del motor de inferencia, modelo cargado, VRAM, disco disponible ni estado de workers.
5. **Deuda técnica:** `psutil.cpu_percent(interval=None)` sin inicialización previa puede devolver `0.0` en la primera llamada; no hay páginas de error personalizadas (`404.html`, `500.html`).
6. **Vulnerabilidades:** Endpoint `health_check` abierto sin `@login_required`, exponiendo telemetría de recursos del host sin sesión.
7. **Dependencias:** Externas: `psutil`.
8. **Posibilidades de reutilización:** Alta como núcleo de salud del sistema, detección de hardware (`HardwareManager`) y configuración transversal del entorno Desktop.
9. **Cambios necesarios:**Separar `/api/core/ping/` (mínimo para readiness del `Desktop Launcher`) de `/api/core/health/` autenticado (incluyendo `HardwareManager`, estado de workers, VRAM/RAM/disco y `InferenceGateway.health()`).
10. **Pruebas existentes y faltantes:** `apps/core/tests.py` vacío. Faltan pruebas de autenticación de métricas y contrato de detección de hardware.
- **Clasificación:** **IMPROVE**.

---

### 3.6 `apps/inference`
1. **Responsabilidad actual:** Contratos Pydantic (`GenerationRequest`, `ChatTurn`, `ChatRequest`, `GenerationResult`, `HealthResult`), clase abstracta `InferenceBackend`, registro en memoria `BackendRegistry` y dos implementaciones (`LlamaCppBackend`, `MockBackend`).
2. **Estado real de implementación:** Funcional a nivel de librería interna para un único archivo GGUF local o mock, pero arquitectónicamente incompleto.
3. **Funcionalidades operativas:** `LlamaCppBackend` soporta `load`, `unload`, `health`, `chat`, `chat_stream`, `generate`, `stream` y `count_tokens` usando `llama_cpp.Llama` y `create_chat_completion` con secuencias de parada `RAW_COMPLETION_STOPS`.
4. **Funcionalidades incompletas o simuladas:**
   - `apps/inference/views.py` y `models.py` están vacíos.
   - `n_ctx` está hardcodeado por defecto a `2048` y `n_gpu_layers` a `0` (solo CPU).
   - No soporta `tools` / `tool_choice` en `ChatRequest`, ni salidas estructuradas (`response_format` / gramáticas GBNF), ni `embeddings`, ni cancelación de stream, ni detección de capacidades del modelo, ni ningún proveedor externo o servidor local (`llama-server`, `Ollama`, `LM Studio`, `OpenAI`, `Anthropic`, `Gemini`, etc.).
5. **Deuda técnica:** Acoplamiento en memoria dentro del proceso que llama a `get_backend()()` sin gestión de ciclo de vida singleton ni comunicación IPC/HTTP con un proceso de inferencia aislado. Si `llama.cpp` sufre un *segfault* o OOM en C++, mata directamente al servidor web Django si corre en el mismo proceso.
6. **Vulnerabilidades:** Cargar GGUF no confiables directamente en el mismo proceso de Django amplifica el impacto de vulnerabilidades de parseo de tensores o plantillas Jinja (`CVE-2024-34359` en versiones antiguas de `llama-cpp-python`; aunque `requirements.txt` pide `>=0.2.79`, el aislamiento de proceso sigue siendo indispensable).
7. **Dependencias:** Externas: `pydantic`, `llama-cpp-python`.
8. **Posibilidades de reutilización:** Media-Alta: conservar y extender `contracts.py` y el patrón de adaptadores, refactorizando la ejecución hacia un **Inference Gateway** desacoplado de proveedores.
9. **Cambios necesarios:** Evolucionar contratos para incluir `ToolDefinition`, `ToolCall`, `StreamChunk` (texto, razonamiento, tool_call, usage, error), `EmbeddingRequest/Result`, `ModelCapabilities` y `CancellationToken`; incorporar adaptadores para `llama-server` (subproceso aislado recomendado para Desktop), `llama-cpp-python`, `Ollama`, `LM Studio` y proveedores remotos vía `httpx`.
10. **Pruebas existentes y faltantes:** `apps/inference/tests.py` vacío (hay 3 tests de `LlamaCppBackend._stops` ubicados en `apps/chat/tests.py`). Faltan tests de contrato para todos los adaptadores, tool-calling, streaming de métricas, timeouts, rate-limits y cancelación.
- **Clasificación:** **REFACTOR**.

---

### 3.7 `apps/models_registry`
1. **Responsabilidad actual:** Modelo `LocalModel` (`name`, `file_path`, `file_size_mb`, `parameters`, `quantization`, `is_active`, `added_at`).
2. **Estado real de implementación:** Esqueleto de base de datos no conectado (0 % operativo en ejecución).
3. **Funcionalidades operativas:** Migración `0001_initial.py` aplicada.
4. **Funcionalidades incompletas o simuladas:** Sin vistas, sin `urls.py`, sin escáner de disco, sin integración con `apps/chat` ni `apps/agents` (ambos usan `settings.LLM_MODEL_PATH`), sin descarga desde Hugging Face, sin validación de integridad ni registro de proveedores remotos.
5. **Deuda técnica:** `LocalModel` no contempla modelos multi-archivo (*sharded* GGUF `00001-of-00003.gguf`), hash SHA-256, metadatos leídos del encabezado GGUF (`context_length`, `architecture`, `chat_template`, capacidades), licencia, ni perfiles de asignación por tarea (`chat`, `agent`, `autocomplete`, `embeddings`).
6. **Vulnerabilidades:** Sin validación de rutas al registrar modelos externos ni verificación criptográfica SHA-256 tras descargas.
7. **Dependencias:** Solo `django.db.models`.
8. **Posibilidades de reutilización:** Alta; extender `LocalModel` mediante nuevas migraciones sin romper el esquema inicial.
9. **Cambios necesarios:** Expandir en el **KronCode Model & Provider Registry**: lectura nativa de cabeceras binarias GGUF en Python puro (sin cargar tensores en RAM), integración con `huggingface_hub` / gestor de descargas HTTP con `Range` (pausa/reanudación), configuración de proveedores BYOK con referencias a `keyring` y vistas completas del **Model Manager**.
10. **Pruebas existentes y faltantes:** `apps/models_registry/tests.py` vacío. Faltan pruebas de parser de cabeceras GGUF, descarga reanudable, verificación SHA-256, multi-shard y cambio de modelo en caliente.
- **Clasificación:** **IMPROVE**.

---

### 3.8 `apps/projects`
1. **Responsabilidad actual:** Modelo `Workspace` y servicio `WorkspaceService` (`is_safe_path`, `get_tree`, `search_text`), con vistas de listado, registro, exploración de árbol/búsqueda y borrado.
2. **Estado real de implementación:** Operativo a nivel básico de consulta de carpetas.
3. **Funcionalidades operativas:** Validación de existencia y permiso de lectura (`os.R_OK`) en `Workspace.clean()`, navegación de subcarpetas con migas de pan y búsqueda de subcadenas insensible a mayúsculas.
4. **Funcionalidades incompletas o simuladas:**
   - Los archivos en el árbol (`templates/projects/detail.html:72-75`) son etiquetas `<div>` estáticas: **no se pueden abrir, leer ni editar desde la interfaz**.
   - `pathspec` está instalado en `requirements.txt`, pero `WorkspaceService` no lo usa: filtra una lista fija hardcodeada (`['.git', '__pycache__', 'venv', 'node_modules']`).
   - `search_text` trunca silenciosamente a 5 resultados por archivo y 50 totales sin informar truncamiento ni usar índices.
   - No existe detección de lenguajes/frameworks, clonación Git, *file watcher* ni índice RAG/AST (pese a figurar en el roadmap histórico).
5. **Deuda técnica:** `search_text` abre todos los archivos del repositorio secuencialmente en Python con `f.readlines()` cargando cada archivo entero en memoria; en repositorios medianos o con archivos grandes (ej. bundles JS o logs de 100 MB) degrada severamente el rendimiento y consume RAM excesiva. En `services.py:74`, compara `r['file'] == file` (ruta relativa contra nombre base), por lo que el límite de 5 coincidencias por archivo falla en subdirectorios (`src/app.py` != `app.py`).
6. **Vulnerabilidades:**
   - **Symlink / Junction Escape (Alta):** `is_safe_path` usa `os.path.abspath` en vez de `os.path.realpath`. `abspath` solo limpia `..` léxicamente sin resolver enlaces simbólicos del sistema de archivos. Un symlink `workspace/link_etc -> C:\Windows\System32` o `~/.ssh` pasa `is_safe_path` como `True`.
   - **Lectura de directorios críticos del SO:** Un usuario o petición CSRF podría registrar `C:\` o `/` como `Workspace.root_path`, ya que no hay lista de rutas de sistema bloqueadas.
7. **Dependencias:** Internas: `settings.AUTH_USER_MODEL`. Externas: `os` (`pathspec` disponible pero sin usar).
8. **Posibilidades de reutilización:** Alta como base del **Workspace Manager**.
9. **Cambios necesarios:** Corregir `is_safe_path` con `Path.resolve(strict=False)` + verificación de symlinks salientes, integrar `pathspec` para `.gitignore`/`.kronignore` + filtro de archivos sensibles, añadir API CRUD de archivos para Monaco Editor, *file watcher* e integrar el **Context Engine**.
10. **Pruebas existentes y faltantes:** `apps/projects/tests.py` tiene **3 tests unitarios** de `is_safe_path` (con rutas POSIX literales `/app/workspace` que en Windows pasan solo por coincidencia de `abspath`, pero no prueban symlinks reales). Faltan tests con symlinks/junctions reales, `.gitignore`, lectura/escritura atómica y detección de binarios.
- **Clasificación:** **IMPROVE**.

---

### 3.9 `apps/runtime`
1. **Responsabilidad actual:** Modelo `InferenceJob` y comando de consola `python manage.py run_ai_worker`.
2. **Estado real de implementación:** Aislado / inoperante en el flujo real de la aplicación.
3. **Funcionalidades operativas:** Si se ejecuta manualmente `run_ai_worker`, hace polling cada 2 segundos sobre `InferenceJob.objects.filter(status='pending')` e invoca `backend.generate(GenerationRequest(prompt=job.prompt))`.
4. **Funcionalidades incompletas o simuladas:**
   - Ninguna vista ni servicio del proyecto crea registros `InferenceJob`.
   - Por defecto `run_ai_worker` arranca con `--backend mock` (`run_ai_worker.py:15`), y `start.ps1` / `start.sh` lo lanzan sin argumentos, por lo que **incluso cuando el usuario ejecuta `start.ps1`, el worker levanta `MockBackend` en una ventana inútil mientras el servidor web carga `LlamaCppBackend` por su cuenta**.
   - Usa `backend.generate()` (completion cruda) en vez de `chat()` o streaming.
5. **Deuda técnica:** Polling ingenuo sobre SQLite sin bloqueo atómico (`select_for_update` / transición atómica `UPDATE ... WHERE status='pending'`), sin soporte de streaming de chunks, sin heartbeats del proceso worker ni cancelación cooperativa.
6. **Vulnerabilidades:** Ninguna directa hoy por estar inactivo, pero almacenar `prompt` completo en texto plano en `InferenceJob` sin redacción de secretos duplicaría datos potencialmente sensibles.
7. **Dependencias:** Internas: `apps.inference`.
8. **Posibilidades de reutilización:** Media; el concepto de ADR-0005 (aislar procesos pesados fuera del servidor ASGI) es arquitectónicamente correcto, pero la implementación debe rediseñarse.
9. **Cambios necesarios:** Refactorizar `apps/runtime` en el **Runtime Manager**: supervisión del subproceso de inferencia local (`llama-server` o worker dedicado), cola asíncrona real de sesiones agénticas, gestor de sesiones de terminal PTY/ConPTY, jobs de indexación del `Context Engine` y descargas en segundo plano (`Download Manager`) con heartbeats y apagado limpio desde el `Desktop Launcher`.
10. **Pruebas existentes y faltantes:** `apps/runtime/tests.py` vacío. Faltan pruebas de ciclo de vida de workers, heartbeats, cancelación de jobs y limpieza de procesos hijos.
- **Clasificación:** **REFACTOR**.

---

### 3.10 `apps/tools`
1. **Responsabilidad actual:** `ToolRegistry` (registro de funciones con esquemas JSON generados por Pydantic v2 y auditoría básica en `execute_tool`) y catálogo de 9 herramientas en `builtins.py` (`list_dir`, `read_file`, `grep_search`, `replace_file_content`, `run_command`, `run_tests`, `git_status`, `git_commit`, `git_restore`).
2. **Estado real de implementación:** Funcional pero con fallos graves de seguridad y puenteado por el orquestador.
3. **Funcionalidades operativas:** Generación de esquemas compatibles con OpenAI Function Calling (`get_all_schemas()`), reemplazo con `dry_run=True` que retorna `difflib.unified_diff`.
4. **Funcionalidades incompletas o simuladas:**
   - **Defecto crítico de integración:** `ToolRegistry.execute_tool()` (que es el único método que valida, redacta secretos y crea `AuditEvent`) **NO es llamado jamás por `AgentOrchestrator` ni por `apps/agents/views.py`**. En `orchestrator.py:99` y `views.py:50` se invoca directamente `tool['func'](args)`, **saltándose por completo la validación Pydantic de argumentos, la censura de secretos y el registro en `AuditEvent`** (la auditoría que promete la documentación hoy no registra absolutamente nada durante las sesiones del agente).
   - Faltan herramientas esenciales para un IDE agéntico: `create_file`, `delete_file` (con autorización), `apply_patch` multi-bloque, `glob_files`, `search_symbols`, `git_diff`, `git_log`, `git_branch`, `diagnostics`.
5. **Deuda técnica:**
   - `replace_file_content` usa `content.replace(target, replacement)` sin límite `count=1`, reemplazando silenciosamente todas las ocurrencias idénticas en un archivo.
   - `apps/tools/tests.py` tiene 65 líneas de código duplicadas (la clase `TestRunCommand` está escrita dos veces seguidas en el mismo archivo).
6. **Vulnerabilidades (Críticas):**
   - **Violación directa de `SECURITY.md` y `ADR-0004` — RCE vía `shell=True`:**
     - `run_command` (`builtins.py:124-131`): ejecuta cualquier string arbitrario del LLM con `shell=True` sin lista blanca, sin parser de comandos, sin aprobación humana previa (`orchestrator.py` solo frena en `replace_file_content`, **pero ejecuta `run_command`, `git_commit` y `git_restore` inmediatamente sin pedir aprobación al usuario**). Un prompt injection en un archivo leído por el agente ejecuta comandos arbitrarios en el equipo en el siguiente paso.
     - `run_tests` (`builtins.py:161-168`): interpola `test_path` sin escapar en `f"python manage.py test {test_path}"` con `shell=True` (`test_path = "&& calc.exe"` ejecuta código arbitrario).
     - `git_commit` (`builtins.py:225` y `235`): interpola `args.get('files', '.')` sin escapar con `shell=True`, y usa `shlex.quote()` con `shell=True`, el cual **no es seguro en `cmd.exe` de Windows** (donde `shlex.quote` usa comillas simples `'...'` que `cmd.exe` no interpreta como delimitador literal, permitiendo ejecutar `& comando`).
     - `git_restore` (`builtins.py:261`): interpola `target` sin escapar con `shell=True`, además de poder destruir cambios locales del usuario sin confirmación.
   - **Fuga de entorno y secretos:** `subprocess.run` hereda todo `os.environ` (incluyendo posibles claves en `.env` cargadas por `load_dotenv` en `settings.py`). `read_file` permite leer `.env` dentro del workspace sin bloqueo.
   - **Falta validación de propietario:** `Workspace.objects.get(id=args['workspace_id'])` no valida `user=session.user`.
7. **Dependencias:** Internas: `apps.projects`, `apps.audit`. Externas: `pydantic`, `subprocess`, `difflib`.
8. **Posibilidades de reutilización:** Media-Alta para `ToolRegistry` (esquemas Pydantic); `builtins.py` requiere refactorización profunda de seguridad.
9. **Cambios necesarios:** Prohibir `shell=True` usando listas de argumentos (`["git", "status", "--short"]`), obligar el paso único por `PermissionEngine` + `ToolRegistry.execute_tool()` con validación Pydantic estricta, sanitizar `env` de subprocesos, bloquear lectura automática de archivos sensibles y exigir aprobación en `Agent Mode` para cualquier comando o mutación según política.
10. **Pruebas existentes y faltantes:** `apps/tools/tests.py` tiene 7 tests efectivos (tras descontar los 4 sobreescritos). Faltan tests de inyección de comandos en Windows/POSIX, validación Pydantic en `execute_tool`, bloqueo de `.env`, symlinks, auditoría efectiva y permisos por modo.
- **Clasificación:** **REFACTOR**.

---

### 3.11 `apps/agents`
1. **Responsabilidad actual:** Modelos `AgentSession` y `AgentStep`, vistas de listado/creación/detalle/aprobación y clase `AgentOrchestrator`.
2. **Estado real de implementación:** Prototipo funcional mínimo (síncrono, unipaso por click HTTP).
3. **Funcionalidades operativas:** Crea sesión vinculada a un `Workspace`, respeta contador básico `iterations >= budget`, envía esquemas de herramientas en turno `system`, pausa cuando `tool_name == 'replace_file_content'` mostrando diff en `dry_run=True` y aplica el cambio al pulsar "Aprobar y continuar".
4. **Funcionalidades incompletas o simuladas:**
   - Ejecución síncrona dentro de la petición POST HTTP (`session_create` y `session_approve`).
   - Solo detiene para aprobación en `replace_file_content`; herramientas destructivas o peligrosas como `run_command` o `git_restore` se ejecutan sin pausa de aprobación.
   - No existe botón ni endpoint de cancelar sesión ni de rechazar un paso propuesto.
   - No soporta los modos `Ask`, `Plan`, `Agent`, `Autonomous`.
   - No genera planes estructurados, no crea checkpoints antes de editar, no gestiona presupuesto de tokens/costo y no carga ninguna `Skill` de `skills/`.
5. **Deuda técnica:**
   - Parseo frágil del Tool Call (`json.loads(response_text)` en `orchestrator.py:83`): si el LLM envuelve el JSON en bloques Markdown ```` ```json ... ``` ```` o añade una línea de explicación previa (comportamiento habitual en modelos locales 7B-8B), `json.loads` lanza `JSONDecodeError`, el `except` lo ignora silenciosamente y el agente desperdicia su presupuesto sin ejecutar herramientas.
   - `AgentOrchestrator.__init__` vuelve a instanciar y cargar el modelo GGUF desde disco en cada paso (`orchestrator.py:11-13`).
   - El historial concatena todos los resultados previos sin truncamiento ni resumen incremental, desbordando rápidamente `n_ctx=2048`.
6. **Vulnerabilidades:** Puenteo de `ToolRegistry.execute_tool()` (sin auditoría ni redacción de secretos en `AgentStep.tool_result`, guardando posibles secretos crudos en la base de datos y mostrándolos en HTML) y ejecución directa de `run_command` sin aprobación humana.
7. **Dependencias:** Internas: `apps.projects`, `apps.tools`, `apps.inference`.
8. **Posibilidades de reutilización:** Media; `AgentSession` y `AgentStep` pueden evolucionarse con migraciones, pero `orchestrator.py` debe rediseñarse como máquina de estados asíncrona.
9. **Cambios necesarios:** Rediseñar hacia el **Secure Agentic Core**: bucle asíncrono en worker con eventos en vivo, extractor robusto de tool-calls (nativo API + GBNF/extractor tolerante para GGUF locales), integración obligatoria con `PermissionEngine`, `CheckpointManager`, `ContextEngine` y `SkillsManager`, soporte de los 4 modos de operación y multiagente opcional.
10. **Pruebas existentes y faltantes:** `apps/agents/tests.py` vacío. Faltan pruebas completas del ciclo agéntico, máquina de estados, modos, presupuestos, aprobación/rechazo/cancelación y recuperación tras fallos.
- **Clasificación:** **REFACTOR**.

---

### 3.12 `templates/` y `static/`
1. **Responsabilidad actual:** Capa completa de presentación HTML (Django Templates), sistema de diseño CSS (`base.css`, `chat.css`, `code-theme.css`) y lógica cliente en JavaScript vanilla modular (`theme.js`, `app.js`, `chat.js`).
2. **Estado real de implementación:** **Sobresaliente en las vistas existentes** (fruto del Ciclo 12).
3. **Funcionalidades operativas:**
   - Sistema de tokens CSS completo (superficies, bordes, acentos, semánticos, sombras, tipografía, radios, espaciado) en `static/css/base.css` (1.476 líneas limpias, cero frameworks pesados innecesarios).
   - Conmutador de tema de 3 estados (`system`, `light`, `dark`) sin *flash of unstyled theme* gracias al script inline de `<head>` y supresión temporal de transiciones (`data-theme-switching`).
   - Sprite de iconos SVG locales (`templates/base/_icons.html`), diálogos nativos `<dialog>` accesibles, toasts con `aria-live="polite"`, coloreado inteligente de diffs unificados, tiempos relativos `Intl.RelativeTimeFormat('es')` y cliente SSE con `AbortController`.
4. **Funcionalidades incompletas o simuladas:**
   - No existen vistas ni componentes para Editor de código (`Monaco`), Terminal (`xterm.js`), Visor de archivos, Panel Git, Model Manager, Skills/MCP Manager, Auditoría, Ajustes de cuenta ni páginas `404.html` / `500.html`.
   - `marked.min.js` y `highlight.min.js` se cargan desde `cdn.jsdelivr.net` y `cdnjs.cloudflare.com` en `templates/chat/room.html:157-158`, rompiendo el formato Markdown cuando se opera 100 % offline.
5. **Deuda técnica:** Mínima en el código actual; únicamente se requerirá organizar los nuevos módulos JS del IDE (`editor.js`, `terminal.js`, `git-panel.js`, `layout-splitter.js`, `model-manager.js`, `agent-panel.js`) manteniendo la misma disciplina limpia sin introducir toolchains obligatorios de Node.js para el usuario final.
6. **Vulnerabilidades:** **XSS Almacenado y Reflejado en Streaming (Alta):** En `static/js/chat.js:114` y `:266`, `renderMarkdown()` llama a `window.marked.parse(String(md))` e inyecta el resultado directamente en `el.innerHTML` / `asst.body.innerHTML` sin pasar por `DOMPurify`. Cualquier payload HTML/JS emitido por un LLM (ej. al explicar XSS o inducido por prompt injection al resumir un archivo de un repositorio externo: `<img src=x onerror="fetch(...)">`) ejecuta JavaScript arbitrario en la sesión autenticada del usuario.
7. **Dependencias:** Externas vía CDN: `marked`, `highlight.js`.
8. **Posibilidades de reutilización:** **Muy Alta (`KEEP` del sistema de diseño BLANDSKRON + `IMPROVE` para superficie IDE).**
9. **Cambios necesarios:** Vendorizar en `static/vendor/` `DOMPurify`, `marked`, `highlight.js`, `Monaco Editor` y `xterm.js` (+ `xterm-addon-fit`, `xterm-addon-search`); sanear todo `innerHTML` con `DOMPurify.sanitize()`; construir el layout multipanel redimensionable del IDE KronCode respetando los tokens de `base.css`.
10. **Pruebas existentes y faltantes:** Sin pruebas automatizadas de frontend. Se requieren tests de regresión XSS, tests de renderizado offline (cero llamadas a dominios externos) y tests E2E de flujos IDE.
- **Clasificación:** **KEEP** (sistema de diseño BLANDSKRON y shell base) / **IMPROVE** (seguridad XSS, vendorizado offline y paneles IDE).

---

### 3.13 `skills/`, `.agents/skills/` y Documentación (`AGENTS.md`, `ARCHITECTURE.md`, `SECURITY.md`, `SPRINTS.md`, `docs/`)
1. **Responsabilidad actual:** Definir reglas para agentes externos que desarrollan el repositorio (`.agents/skills/`, `AGENTS.md`), skills para el agente interno del producto (`skills/`), ADRs (`docs/decisions/`), catálogo generado (`docs/generated/asset-catalog.json`) y backlog actual (`SPRINTS.md`).
2. **Estado real de implementación:**
   - `SPRINTS.md` es **ejemplar por su honestidad técnica**: documenta con precisión quirúrgica varias de las brechas entre frontend y backend tras el Ciclo 12.
   - En contraste, `ARCHITECTURE.md`, `SECURITY.md`, `CHANGELOG.md` y `docs/roadmap/roadmap.md` presentan **deriva documental**: declaran operativo el flujo Channels + AI Worker, prohíben `shell=True` como si estuviera cumplido y dan por terminados Sprints de RAG, adjuntos e instaladores que no están implementados.
   - `docs/generated/asset-catalog.json` tiene vacíos los arreglos `apps`, `models`, `services`, `tools`, `commands`, `templates`, `migrations` y `tests`.
   - `skills/code_reviewer.md` nunca es leído por `apps/agents/orchestrator.py`. En `.agents/skills/manage-blandskron-skills/SKILL.md:31` se menciona la herramienta `view_file` (también en `CHANGELOG.md:25`), mientras que en `apps/tools/builtins.py:278` se llama `read_file`.
3. **Clasificación:**
   - `ADR-0001` a `ADR-0005`: **KEEP / IMPROVE** (continúan siendo válidos en esencia y se complementan con nuevos ADRs para KronCode).
   - `SPRINTS.md`: **KEEP** (sus ítems pendientes quedan absorbidos y trazados formalmente dentro del nuevo Backlog de KronCode para no perder ningún hallazgo de los Ciclos 13–17).
   - `docs/generated/asset-catalog.json`, `AGENTS.md`, `ARCHITECTURE.md`, `docs/`: **IMPROVE** (sincronización veraz con el estado real y la nueva estructura documental de KronCode).

---

### 3.14 Scripts de Instalación/Ejecución y Dependencias (`requirements.txt`, `*.ps1`, `*.sh`)
1. **Estado actual de `requirements.txt`:**
   - `Django>=5.0,<5.1` (Nota: Django 5.0 alcanzó fin de soporte upstream; conviene actualizar a **Django 5.2 LTS** dentro de la Etapa 1 manteniendo compatibilidad 100 %).
   - `channels>=4.0.0` y `daphne>=4.1.0`: Instalados pero **no utilizados en ningún archivo del proyecto**. Con `Uvicorn` sirviendo Django ASGI directamente (incluyendo SSE asíncrono y WebSockets ligeros ASGI o Channels configurado solo si aporta valor real sin Redis), `daphne` (que arrastra `Twisted`, `autobahn`, `OpenSSL` pesado y complica enormemente `PyInstaller`) puede **eliminarse (`REMOVE`)** a favor de `uvicorn`.
   - `pydantic>=2.7.1`, `psutil>=5.9.8`, `pathspec>=0.12.1`, `python-dotenv>=1.0.1`, `llama-cpp-python>=0.2.79`: **KEEP / IMPROVE** (fijando versiones reproducibles y hashes en lockfile).
2. **Scripts `setup.ps1`, `setup.sh`, `start.ps1`, `start.sh`, `download_model.ps1`:**
   - Uso exclusivo de `manage.py runserver` (no apto para distribución final), password `admin` hardcodeada y worker arrancado en modo `mock`.
   - **Clasificación:** **IMPROVE** (como scripts exclusivos de entorno de desarrollo `scripts/dev_*`, eliminando credenciales `admin/admin`) y **CREATE / REPLACE** hacia el usuario final mediante el **Desktop Launcher** (`KronCode`).

---

## 4. Inventario Consolidado de Pruebas Existentes

| Archivo | Tests Reales Ejecutables | Observación de Auditoría |
|---|---:|---|
| `apps/accounts/tests.py` | 0 | Stub vacío |
| `apps/agents/tests.py` | 0 | Stub vacío |
| `apps/audit/tests.py` | 4 | Cubre `redact_secrets` básico |
| `apps/chat/tests.py` | 8 | Buena calidad; cubre `ChatRequest` por turnos, SSE y paradas Llama 3 |
| `apps/core/tests.py` | 0 | Stub vacío |
| `apps/inference/tests.py` | 0 | Stub vacío |
| `apps/models_registry/tests.py` | 0 | Stub vacío |
| `apps/projects/tests.py` | 3 | Cubre `is_safe_path` léxico básico, sin symlinks |
| `apps/runtime/tests.py` | 0 | Stub vacío |
| `apps/tools/tests.py` | 7 | Clase `TestRunCommand` duplicada en líneas 7-65 y 72-140 (4 tests pisados) |
| **TOTAL REPOSITORIO** | **22** | Cobertura insuficiente en seguridad, agentes, modelos, UI y runtime |
