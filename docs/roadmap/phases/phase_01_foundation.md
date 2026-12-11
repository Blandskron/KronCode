# Etapa 1 — KronCode Foundation

> **Estado de la Etapa:** `Terminado` (`31 SP` · 8 tareas · Hito objetivo: `v0.2.0-proto`)
> **Objetivo de la Etapa:** Cerrar todas las vulnerabilidades críticas heredadas (`shell=True`, escape por symlinks, XSS, CDN online, `admin/admin`), actualizar la base tecnológica a **Django 5.2 LTS + Uvicorn ASGI + SQLite WAL + `platformdirs`**, realizar el rebranding integral a **KronCode** y dejar automatizado el catálogo de activos.
> **Siguiente tarea ejecutable:** **`KC-02-T01`** en [Desktop Foundation](phase_02_desktop.md).

---

## Épica E1.1 — Remediación Inmediata de Seguridad y Auditoría Real
### Historia Técnica H1.1 — Ejecución Sin Shell, Guardián Canónico de Rutas y Sanitización XSS Offline

#### `KC-01-T01` — Eliminar `shell=True` e implementar `CanonicalPathGuard` anti-symlinks
- **Identificador único:** `KC-01-T01`
- **Título:** Eliminar `shell=True` e implementar `CanonicalPathGuard` anti-symlinks
- **Descripción:** Refactorizar `apps/projects/services.py` y las 6 llamadas `subprocess.run(..., shell=True)` de `apps/tools/builtins.py` para usar listas `argv` con `shell=False`, variables de entorno sanitizadas (`clean_env`), inyección de `workspace` desde contexto de servidor (nunca confiando ciegamente en `workspace_id` libre) y resolución canónica `Path.resolve()` que bloquee escapes por *symlinks* y *NTFS junctions*, además de proteger archivos sensibles (`.env`, `*.pem`, `id_rsa*`, `.git/hooks/*`). Limpiar asimismo la clase duplicada en `apps/tools/tests.py`.
- **Objetivo:** Erradicar las vulnerabilidades activas `TM-01` (RCE), `TM-03`/`TM-04` (Path/Symlink Traversal) y `TM-05` (lectura de `.env`/IDOR) detectadas en la auditoría.
- **Justificación técnica:** `ADR-0004`, `ADR-0010` y `SECURITY.md` prohíben `shell=True`; mantenerlo mientras evolucionamos el producto deja abierta ejecución arbitraria de comandos en el host.
- **Estado:** `Terminado`
- **Dependencias:** `KC-00-T04` (Terminado).
- **Archivos o componentes afectados:** `apps/projects/services.py`, `apps/projects/models.py`, `apps/projects/tests.py`, `apps/tools/builtins.py`, `apps/tools/tests.py`.
- **Cambios requeridos:**
  1. Crear `CanonicalPathGuard` en `apps/projects/services.py` usando `Path.resolve(strict=False)` + validación contra symlinks/junctions cuyo destino salga de `workspace.root_path` + lista de rutas prohibidas del SO (`C:\Windows`, `/etc`, `$HOME/.ssh`, raíz `/`) y filtro `is_sensitive_path()` (`.env*` salvo `.env.example`, `*.pem`, `*.key`, `id_rsa*`, `.git/hooks/*`).
  2. Reemplazar en `apps/tools/builtins.py` todas las llamadas `subprocess.run(..., shell=True)` por arrays `argv` explícitos con `shell=False` y diccionario `env` filtrado por lista blanca (`clean_subprocess_env()`). En `run_command`, exigir `executable` y `args: list[str]` (o tokenización segura `shlex.split` sin shell rechazando metacaracteres/intérpretes envolventes y marcándola como acción que requiere aprobación humana).
  3. Corregir `replace_file_content` para verificar unicidad o reemplazo controlado sin alterar ocurrencias accidentales, usando escritura atómica.
  4. Eliminar las líneas duplicadas 7–65 en `apps/tools/tests.py`.
- **Riesgos:** Algunos tests antiguos o comandos compuestos con `&&` dejarán de aceptarse como cadena shell; debe documentarse en la descripción Pydantic de la herramienta.
- **Consideraciones de seguridad:** Prohibido usar `shlex.quote` combinado con `shell=True` (inseguro en Windows). Validar `workspace.user == session_user` cuando exista contexto de usuario.
- **Criterios de aceptación:**
  - `0` apariciones de `shell=True` en `apps/`.
  - `is_safe_path` / `CanonicalPathGuard` devuelve `False` ante un enlace simbólico o junction dentro del workspace que apunte fuera de él.
  - `read_file` y `replace_file_content` rechazan leer o editar `.env` y `.git/hooks/pre-commit`.
  - Pasar metacaracteres (`; whoami`, `&& calc.exe`, `$(id)`) a `run_tests`, `git_commit` o `git_restore` no ejecuta subcomandos.
- **Pruebas requeridas:** Tests unitarios y de seguridad en `apps/projects/tests.py` (con `os.symlink` / junction temporal real) y `apps/tools/tests.py` (intentos de command injection en Windows/POSIX y bloqueo de `.env`).
- **Evidencias esperadas:** Salida completa de `python manage.py test apps.projects apps.tools` en verde y búsqueda estática confirmando `0` usos de `shell=True`.
- **Evidencia del 2026-12-11 en Windows con Python 3.12.14 y Django 5.0.14:**
  - `python manage.py test apps.projects apps.tools apps.agents` ejecutó 19 casos, con 17 aprobados y 2 omitidos por permisos de creación de enlaces.
  - `python manage.py test` ejecutó 31 casos, con 29 aprobados y las mismas 2 omisiones. Para resolver un fallo al empatar marcas temporales, el historial del chat usa también el ID del mensaje como criterio de orden.
  - `python manage.py test apps.projects.tests.TestWorkspaceService.test_real_junction_cannot_escape_and_cannot_replace_workspace_root` aprobó con una junction real de Windows.
  - En Linux, `python manage.py test --verbosity 2` ejecutó 31 casos en la imagen `python:3.12-slim` con Django 5.0.14. Pasaron 30, incluida la prueba con enlaces simbólicos reales a un archivo externo y a un archivo sensible. Se omitió solo la junction de Windows, verificada en la ejecución anterior.
  - `rg -n 'shell=True' apps` devolvió cero coincidencias. `python manage.py makemigrations --check --dry-run` confirmó que no se requieren migraciones.
- **Definition of Done:** Cumple `DoD-01` a `DoD-10`.
- **Prioridad:** `P0`
- **Story Points:** `5` (`L`)
- **Skills requeridas:** `Cybersecurity Engineer`, `Python/Django Engineer`, `QA Engineer`.

#### `KC-01-T02` — Conectar `ToolRegistry.execute_tool`, ampliar `redact_secrets` y vista de auditoría
- **Identificador único:** `KC-01-T02`
- **Título:** Conectar `ToolRegistry.execute_tool`, ampliar `redact_secrets` y vista de auditoría
- **Descripción:** Corregir `apps/agents/orchestrator.py` y `apps/agents/views.py` para que **toda** invocación de herramientas pase obligatoriamente por `ToolRegistry.execute_tool()` (con validación Pydantic real, redacción de secretos y escritura de `AuditEvent`), exigir aprobación humana también para `run_command`/`git_commit`/`git_restore`, ampliar `apps/audit/utils.py` a tokens modernos, conectar señales `user_logged_in`/`user_logged_out` y crear la vista paginada y filtrable de Auditoría (`/audit/`).
- **Objetivo:** Hacer efectiva la auditoría prometida por el sistema y completar el sprint histórico 13.4.
- **Justificación técnica:** En la línea base, el orquestador omitía `execute_tool()` y la auditoría de herramientas.
- **Estado:** `Terminado`
- **Dependencias:** `KC-01-T01`.
- **Archivos o componentes afectados:** `apps/tools/registry.py`, `apps/agents/orchestrator.py`, `apps/agents/views.py`, `apps/audit/models.py`, `apps/audit/utils.py`, `apps/audit/signals.py`, `apps/audit/views.py`, `apps/audit/urls.py`, `config/urls.py`, `templates/audit/list.html`, `apps/audit/tests.py`, `apps/agents/tests.py`.
- **Cambios requeridos:** Validación `tool['schema'].model_validate(args)` dentro de `execute_tool`; patrones regex para `sk-proj-*`, `sk-ant-*`, `AIza*`, `hf_*`, bloques `PRIVATE KEY` y URLs con credenciales; señales de login/logout; vista `/audit/` integrada en la barra lateral de `base.html`.
- **Riesgos:** Migración menor si se añaden campos opcionales de filtro (`tool_name`, `workspace_id`) en `AuditEvent`.
- **Consideraciones de seguridad:** Ningún `AgentStep.tool_result` ni `AuditEvent.description` puede persistirse en SQLite sin pasar antes por `redact_secrets()`.
- **Criterios de aceptación:** Toda herramienta ejecutada por el agente genera registro en `/audit/` con secretos censurados; `run_command` nunca se ejecuta sin aprobación previa; login y logout quedan auditados.
- **Pruebas requeridas:** Nuevos tests en `apps/audit/tests.py` (nuevos tokens, señales, vista `/audit/` autenticada) y `apps/agents/tests.py` (verificación de pausa de aprobación y creación de `AuditEvent`).
- **Evidencias esperadas:** Suite `python manage.py test apps.audit apps.agents` pasando al 100 %.
- **Evidencia del 2026-12-11:**
  - En Windows, `python manage.py test apps.audit apps.agents` aprobó los 18 casos. La suite global aprobó 39 de 41 casos, con dos pruebas de enlaces omitidas por permisos del sandbox.
  - En Linux, `python manage.py test` aprobó 40 de 41 casos, incluido el caso con enlaces simbólicos reales. La prueba específica de junction se ejecutó por separado y aprobó en Windows.
  - `python manage.py makemigrations --check --dry-run` confirmó que la tarea no requiere migraciones.
- **Definition of Done:** Cumple `DoD-01` a `DoD-10`.
- **Prioridad:** `P0`
- **Story Points:** `3` (`M`)
- **Skills requeridas:** `Python/Django Engineer`, `Cybersecurity Engineer`, `UX/UI Engineer`.

#### `KC-01-T03` — Vendorizar `DOMPurify`, `marked` y `highlight.js` en local y erradicar XSS + CDNs
- **Identificador único:** `KC-01-T03`
- **Título:** Vendorizar `DOMPurify`, `marked` y `highlight.js` en local y erradicar XSS + CDNs
- **Descripción:** Incorporar localmente en `static/vendor/` las versiones verificadas de `purify.min.js` (`DOMPurify`), `marked.min.js` y `highlight.min.js` junto con sus archivos `LICENSE` y manifiesto SHA-256 (`ADR-0006`); eliminar los `<script src="https://cdn...">` de `templates/chat/room.html` y envolver toda asignación de Markdown en `static/js/chat.js` con `DOMPurify.sanitize()`.
- **Objetivo:** Cerrar la vulnerabilidad crítica XSS (`TM-14`, Sprint 17.4) y garantizar formato conversacional 100 % offline (Sprint 17.3).
- **Justificación técnica:** La promesa *local-first* se rompe si el chat solicita scripts a `jsdelivr`/`cdnjs`, y `innerHTML = marked.parse(md)` ejecuta código arbitrario.
- **Estado:** `Terminado`
- **Dependencias:** `KC-00-T04` (paralelizable con `KC-01-T01` y `KC-01-T04`).
- **Archivos o componentes afectados:** `static/vendor/dompurify/`, `static/vendor/marked/`, `static/vendor/highlightjs/`, `static/js/chat.js`, `templates/chat/room.html`, `apps/chat/tests.py`.
- **Cambios requeridos:** Descarga verificada de los 3 bundles minificados con sus licencias; función `sanitizeHtml(dirty)` en `chat.js` aplicada tanto en carga inicial `[data-md]` como en cada chunk de streaming SSE; eliminación total de URLs CDN en `templates/`.
- **Riesgos:** Bloquear accidentalmente clases CSS legítimas de bloques de código (`language-*`, `hljs-*`); configurar `ALLOWED_ATTR` de DOMPurify permitiendo `class` pero prohibiendo `style` arbitrario peligroso, `on*`, `<script>`, `<iframe>`, `<object>`, `<embed>` y `<form>`.
- **Consideraciones de seguridad:** Prohibir esquemas `javascript:` y `data:text/html` en enlaces `href`/`src`.
- **Criterios de aceptación:**
  - `0` referencias a `http://` o `https://` externas en `templates/` y `static/`.
  - Enviar `<img src=x onerror="window.__xss=1">` o `[click](javascript:alert(1))` como mensaje de usuario o respuesta de asistente **no** ejecuta script y conserva el resto del Markdown limpio.
- **Pruebas requeridas:** Tests en `apps/chat/tests.py` verificando ausencia de scripts CDN en el HTML renderizado y test de regresión del sanitizador sobre corpus de payloads XSS.
- **Evidencias esperadas:** Tests en verde + verificación `grep` de cero CDNs en plantillas.
- **Evidencia del 2026-12-11:**
  - `python manage.py test apps.chat --verbosity 2` aprobó los 11 casos. Incluyen la comprobación de hashes SHA-256, el orden de carga de los scripts locales y el escape inicial del historial.
  - `node tests/browser/chat-rendering.mjs "C:\Program Files\Google\Chrome\Application\chrome.exe"` aprobó el renderizado, SSE completo e interrumpido, la copia de código y el respaldo de texto plano. El navegador bloqueó las solicitudes externas y el contenido de prueba no intentó cargar recursos remotos.
  - La suite global aprobó 42 de 44 casos en Windows y 43 de 44 en Linux, sin fallos. El caso de junction se verificó en una ejecución separada en Windows y el de enlaces simbólicos reales pasó en Linux.
  - La revisión de `templates/` y `static/` confirmó que el chat no carga scripts desde CDN. Se conservan los identificadores XML y las referencias de procedencia y licencia.
- **Definition of Done:** Cumple `ADR-0006` y `DoD-01` a `DoD-10`.
- **Prioridad:** `P0`
- **Story Points:** `5` (`L`)
- **Skills requeridas:** `UX/UI Engineer`, `Cybersecurity Engineer`.

---

## Épica E1.2 — Modernización de Plataforma Django, Datos Locales e Identidad KronCode
### Historia Técnica H1.2 — Django 5.2 LTS, ASGI Uvicorn, SQLite WAL, `platformdirs` y Rebranding

#### `KC-01-T04` — Actualizar a Django 5.2 LTS, `Uvicorn` ASGI, SQLite WAL y rutas `platformdirs`
- **Identificador único:** `KC-01-T04`
- **Título:** Actualizar a Django 5.2 LTS, `Uvicorn` ASGI, SQLite WAL y rutas `platformdirs`
- **Descripción:** Actualizar dependencias base (`Django>=5.2,<5.3`, `uvicorn`, `platformdirs`, `httpx`; remover `daphne` sin uso y evaluar limpieza de `channels` si se usa ASGI directo limpio según `ADR-0007`), configurar `STATIC_ROOT` y servido local de estáticos con `DEBUG=False`, activar `PRAGMA journal_mode=WAL` + `busy_timeout=5000` en SQLite y resolver rutas de BD/logs/modelos mediante `platformdirs` (con override `KRONCODE_DATA_DIR` para tests y dev).
- **Objetivo:** Preparar el núcleo Django para operar fuera del directorio de código fuente, soportar concurrencia real en SQLite y servir estáticos en modo producción local (Sprint 17.2).
- **Justificación técnica:** Django 5.0 llegó a EOL; `db.sqlite3` en `BASE_DIR` falla en instalaciones de escritorio de solo lectura y SQLite sin WAL se bloquea bajo streaming + workers.
- **Estado:** `Terminado`
- **Dependencias:** `KC-00-T04` (paralelizable con `KC-01-T01` y `KC-01-T03`).
- **Archivos o componentes afectados:** `requirements.txt`, `config/settings.py`, `config/asgi.py`, `apps/core/paths.py`, `apps/core/db.py`, `apps/core/tests.py`.
- **Cambios requeridos:** Módulo `apps/core/paths.py` basado en `platformdirs`; señal `connection_created` activando `WAL`, `NORMAL`, `busy_timeout=5000` y `foreign_keys=ON`; definición de `STATIC_ROOT` y middleware/wrapper ASGI ligero para archivos estáticos locales cuando `DEBUG=False`.
- **Riesgos:** Pruebas unitarias deben seguir usando base `:memory:` o temporal aislada de Django sin contaminar `user_data_dir` del desarrollador.
- **Consideraciones de seguridad:** Crear directorios de usuario con permisos `0o700` cuando el SO lo soporte.
- **Criterios de aceptación:** `uvicorn config.asgi:application --host 127.0.0.1` sirve la aplicación completa con estilos CSS/JS funcionando cuando `DJANGO_DEBUG=False`; SQLite reporta `journal_mode = wal`.
- **Pruebas requeridas:** Tests en `apps/core/tests.py` validando PRAGMAs SQLite, resolución `KRONCODE_DATA_DIR` y respuesta `200 OK` de archivos estáticos con `DEBUG=False`.
- **Evidencias esperadas:** Salida de suite de pruebas y verificación de `PRAGMA journal_mode`.
- **Evidencia del 2026-12-11:**
  - `python manage.py test` aprobó 49 de 51 casos en Windows y 50 de 51 en las dos imágenes Linux. Las pruebas de plataforma omitidas se cubrieron con enlaces reales en Linux y una ejecución independiente de junctions en Windows.
  - `python tests/smoke/local_asgi.py --journal-mode wal` verificó Uvicorn con `DEBUG=False`, autenticación, CSS/JS, HEAD y SSE en Windows (SQLite 3.53.1) y Alpine Linux (SQLite 3.54.1).
  - `python tests/smoke/local_asgi.py --journal-mode delete` aprobó las mismas comprobaciones en Debian Linux con SQLite 3.46.1. Se usa el journal de reversión cuando el runtime carece del parche de WAL.
  - `makemigrations --check --dry-run` confirmó que no se requieren migraciones nuevas. La sintaxis de los scripts Bash y PowerShell pasó las comprobaciones.
- **Definition of Done:** Cumple `ADR-0007` y `DoD-01` a `DoD-10`.
- **Prioridad:** `P0`
- **Story Points:** `5` (`L`)
- **Skills requeridas:** `Python/Django Engineer`, `Software Architect`, `DevOps Engineer`.

#### `KC-01-T05` — Saneamiento de seguridad base: eliminar `admin/admin`, CSP estricta y salud protegida
- **Identificador único:** `KC-01-T05`
- **Título:** Saneamiento de seguridad base: eliminar `admin/admin`, CSP estricta y salud protegida
- **Descripción:** Eliminar la creación automática del superusuario `admin/admin` en `setup.ps1`/`setup.sh`, reemplazar el fallback inseguro de `SECRET_KEY` en `config/settings.py` por generación criptográfica persistida en `user_config_dir`, extraer el script anti-FOUC de `templates/base/base.html` a `static/js/theme-boot.js` para imponer middleware `Content-Security-Policy` (`script-src 'self'`), añadir `LoopbackHostGuard` y separar `/api/core/ping/` (mínimo) de `/api/core/health/` (`@login_required`, Sprint 17.6).
- **Objetivo:** Cumplir `SEC-NET-02`, `SEC-AUTH-01`, `SEC-AUTH-02` y `SEC-WEB-02`.
- **Justificación técnica:** Cerrar exposición de métricas sin sesión, DNS Rebinding y claves predecibles antes de empaquetar.
- **Estado:** `Terminado`
- **Dependencias:** `KC-01-T03`, `KC-01-T04`.
- **Archivos o componentes afectados:** `setup.ps1`, `setup.sh`, `.env.example`, `config/settings.py`, `apps/core/middleware.py`, `apps/core/views.py`, `apps/core/urls.py`, `templates/base/base.html`, `static/js/theme-boot.js`, `apps/core/tests.py`.
- **Cambios requeridos:** Implementar `SecurityHeadersAndHostMiddleware`; mover boot de tema a script estático síncrono; exigir autenticación en `/api/core/health/` y dejar `/api/core/ping/` devolviendo únicamente `{"status": "ok"}`.
- **Riesgos:** Verificar que el cambio de tema siga ocurriendo antes del primer pintado sin destello visual (FOUC).
- **Consideraciones de seguridad:** Rechazar con `403` cualquier `Host` que no sea `127.0.0.1` o `localhost` (y en modo Desktop estricto, únicamente `127.0.0.1:<port>`).
- **Criterios de aceptación:** Petición anónima a `/api/core/health/` devuelve `401/302`; respuesta HTML incluye cabecera `Content-Security-Policy` con `script-src 'self'`; ningún script crea `admin/admin`.
- **Pruebas requeridas:** Tests de cabeceras CSP, rechazo de `Host: evil.com`, autogeneración de `SECRET_KEY` y protección de `health_check`.
- **Evidencias esperadas:** Tests de seguridad en `apps/core/tests.py` en verde.
- **Evidencia del 2026-12-11:**
  - `python manage.py test` ejecutó 60 casos en cada plataforma. Pasaron 58 en Windows y 59 en Linux. Los casos de enlace simbólico y junction se cubrieron en las plataformas correspondientes.
  - `python tests/smoke/local_asgi.py --journal-mode wal` verificó Uvicorn con `DEBUG=False`, creación local de la clave, CSP, el rechazo de Host y Origin inválidos, ping público, salud autenticada y SSE en Windows y Linux.
  - Con `--chrome`, la misma prueba verificó en Chrome el tema oscuro, el inicio de sesión real, el Markdown del chat y las migas de ruta de Workspaces con la CSP activa.
- **Definition of Done:** Cumple `DoD-01` a `DoD-10`.
- **Prioridad:** `P0`
- **Story Points:** `3` (`M`)
- **Skills requeridas:** `Cybersecurity Engineer`, `Python/Django Engineer`.

#### `KC-01-T06` — Gestión completa de conversaciones, ajustes `UserPreferences` (`system`) e i18n `es`
- **Identificador único:** `KC-01-T06`
- **Título:** Gestión completa de conversaciones, ajustes `UserPreferences` (`system`) e i18n `es`
- **Descripción:** Configurar `LANGUAGE_CODE = 'es'` y manejo coherente de zona horaria (Sprint 17.1), usar `gettext_lazy` y `Meta.ordering = ['-created_at']` en `AgentSession` (Sprint 15.3), ampliar `UserPreferences.theme` con `'system'` conectando vista de ajustes de cuenta y cambio de contraseña + toasts login/logout (Sprints 17.5 y 17.9), añadir `WorkspaceForm` con conservación de estado en errores (Sprint 16.3) y completar gestión de hilos en `apps/chat` (renombrar, editar `system_prompt`, borrar mensaje y redirección contextual al eliminar hilo, Sprint 14.4).
- **Objetivo:** Completar la gestión de conversaciones, las preferencias de cuenta y los formularios de workspace con interfaz en español.
- **Justificación técnica:** Consolidar formularios, preferencias y consistencia lingüística antes de expandir la interfaz hacia el IDE completo.
- **Estado actual:** `Terminado`
- **Dependencias:** `KC-01-T04`.
- **Archivos o componentes afectados:** `config/settings.py`, `apps/accounts/models.py`, `apps/accounts/migrations/0002_*.py`, `apps/accounts/views.py`, `apps/accounts/urls.py`, `templates/accounts/settings.html`, `apps/chat/views.py`, `apps/chat/urls.py`, `apps/projects/forms.py`, `apps/projects/views.py`, `apps/agents/models.py`, `apps/accounts/tests.py`, `apps/chat/tests.py`.
- **Cambios requeridos:** Migración para opción `'system'` en `UserPreferences`; endpoints REST/HTML para renombrar hilo y editar `system_prompt`; `WorkspaceForm`; vistas de ajustes de usuario.
- **Riesgos:** Mantener compatibilidad con `localStorage` en `theme.js` sincronizándolo con `UserPreferences`.
- **Consideraciones de seguridad:** Verificar pertenencia `user=request.user` en todos los nuevos endpoints de edición/borrado de hilos, mensajes y preferencias (`@require_POST`).
- **Criterios de aceptación:** Formularios de registro/login muestran etiquetas y errores 100 % en español; el usuario puede renombrar conversaciones, editar `system_prompt`, cambiar contraseña y persistir tema `system`/`light`/`dark` en BD.
- **Pruebas requeridas:** Tests en `apps/accounts/tests.py`, `apps/chat/tests.py` y `apps/projects/tests.py`.
- **Evidencias esperadas:** Ejecución exitosa de pruebas de cuentas, chat y formularios de workspace.
- **Evidencia del 2026-12-11:**
  - `python manage.py test --verbosity 1` encontró 69 pruebas en Windows. Pasaron 67 y se omitieron dos casos de enlaces del sistema de archivos por permisos del entorno.
  - `python manage.py check` y `python manage.py makemigrations --check --dry-run` pasaron con `KRONCODE_TIME_ZONE=America/Santiago`. En una base SQLite temporal, la migración y su reversión conservaron el tema, el hilo, sus instrucciones y su historial.
  - `python tests/smoke/local_asgi.py --journal-mode wal --chrome <ejecutable>` verificó con `DEBUG=False` inicio de sesión, prioridad del tema por cuenta, seguimiento del sistema, edición de hilos, borrado de mensajes recibidos por SSE, Markdown con CSP y conservación del formulario de workspaces.
- **Definition of Done:** Cumple `DoD-01` a `DoD-10`.
- **Prioridad:** `P1`
- **Story Points:** `3` (`M`)
- **Skills requeridas:** `Python/Django Engineer`, `UX/UI Engineer`.

#### `KC-01-T07` — Rebranding integral de interfaz, plantillas `404`/`500` e identidad SVG a KronCode
- **Identificador único:** `KC-01-T07`
- **Título:** Rebranding integral de interfaz, plantillas `404`/`500` e identidad SVG a KronCode
- **Descripción:** Actualizar de manera coherente la identidad visual del producto desde *Blandskron AI* hacia **KronCode** (*Your Code. Your Models. Your Agents.*), respetando y manteniendo intacto el sistema de diseño de tokens BLANDSKRON (`static/css/base.css`); incorporar isotipo/favicon SVG local, `manifest.webmanifest`, `meta[name=theme-color]` para claro/oscuro (Sprint 17.8), páginas `templates/404.html` y `templates/500.html` con el shell del producto (Sprint 17.7) y migración compatible de claves `localStorage` (`kroncode.theme` con lectura de respaldo `blandskron.theme`).
- **Objetivo:** Establecer la identidad oficial de **KronCode** sin regresiones visuales ni pérdida de preferencias previas.
- **Justificación técnica:** Unificar marca, títulos, namespace JS (`window.KronCode` con alias retrocompatible `window.Blandskron`) y páginas de error para modo `DEBUG=False`.
- **Estado actual:** `Terminado`
- **Dependencias:** `KC-01-T03`.
- **Archivos o componentes afectados:** `templates/base/base.html`, `templates/base/auth.html`, `templates/404.html`, `templates/500.html`, `templates/*/*.html`, `static/img/kroncode-icon.svg`, `static/manifest.webmanifest`, `static/js/theme.js`, `static/js/app.js`, `static/js/chat.js`, `README.md`.
- **Cambios requeridos:** Actualización de marca, títulos, cabeceras, favicon SVG local, plantillas de error y alias JS retrocompatible.
- **Riesgos:** Romper selectores o claves `localStorage` existentes (mitigado leyendo primero `kroncode.*` y haciendo fallback a `blandskron.*`).
- **Consideraciones de seguridad:** `500.html` estática autosuficiente que no dependa de consultas ORM que pudieran volver a fallar si la BD está inaccesible.
- **Criterios de aceptación:** Todas las pantallas, pestañas, favicon y páginas `404`/`500` muestran identidad **KronCode** coherente en modo claro y oscuro sin recursos externos.
- **Pruebas requeridas:** Tests de renderizado de vistas principales y páginas `404`/`500` con `DEBUG=False`.
- **Evidencias esperadas:** Tests de plantillas en verde.
- **Evidencia del 2026-12-11:**
  - `python manage.py test --verbosity 1` encontró 72 pruebas. Pasaron 70 y se omitieron dos pruebas de enlaces del sistema de archivos por permisos de Windows. La suite comprobó los estados HTTP 404 y 500 con `DEBUG=False`, el renderizado del 500 sin contexto ni consultas y la identidad de las vistas principales.
  - `python tests/smoke/local_asgi.py --journal-mode wal --chrome <ejecutable>` verificó el SVG y el manifiesto por ASGI, la respuesta 404, los alias JavaScript, la recuperación de preferencias anteriores y la actualización del color del navegador bajo CSP.
  - `node tests/browser/chat-rendering.mjs <ejecutable>` verificó el renderizado SSE, Markdown y el modo de texto plano.
- **Definition of Done:** Cumple `DoD-01` a `DoD-10`.
- **Prioridad:** `P1`
- **Story Points:** `5` (`L`)
- **Skills requeridas:** `UX/UI Engineer`, `Python/Django Engineer`.

#### `KC-01-T08` — Comando generador determinista de `asset-catalog.json` y test AST anti-`shell=True`
- **Identificador único:** `KC-01-T08`
- **Título:** Comando generador determinista de `asset-catalog.json` y test AST anti-`shell=True`
- **Descripción:** Implementar el comando `python manage.py generate_asset_catalog` (y modo `--check` para CI) que inspeccione dinámicamente `django.apps`, modelos ORM, `ToolRegistry`, comandos de management, skills, plantillas, migraciones, pruebas y ADRs para generar `docs/generated/asset-catalog.json` (Sprint 17.10), junto con la suite `tests/security/test_static_security_gates.py` que analiza el AST de Python prohibiendo `shell=True`, `os.system`, `eval` y verificando que el catálogo esté sincronizado.
- **Objetivo:** Automatizar los Quality Gates `QG-01` y `QG-02` evitando que la documentación y el catálogo vuelvan a desincronizarse del código real.
- **Justificación técnica:** `AGENTS.md` exige mantener `asset-catalog.json` sincronizado. Regenerarlo evita que el inventario dependa de ediciones manuales.
- **Estado actual:** `Terminado`
- **Dependencias:** `KC-01-T01`, `KC-01-T04`.
- **Archivos o componentes afectados:** `apps/core/management/commands/generate_asset_catalog.py`, `docs/generated/asset-catalog.json`, `tests/security/test_static_security_gates.py`.
- **Cambios requeridos:** Introspección determinista con claves y listas ordenadas, validación mediante el esquema local del catálogo y prueba AST sobre el código Python propio. La integración del esquema con KronForge queda en `KC-13-T02`.
- **Riesgos:** Rutas con separadores Windows `\` vs POSIX `/` al correr en distintos SO (normalizar siempre a `/` POSIX en el JSON generado).
- **Consideraciones de seguridad:** El escáner AST impide regresiones accidentales hacia `shell=True` por futuros agentes.
- **Criterios de aceptación:** `python manage.py generate_asset_catalog --check` retorna `exit code 0` cuando está sincronizado y `!= 0` ante cambios no catalogados; el test AST detecta y bloquea cualquier uso simulado de `shell=True`.
- **Pruebas requeridas:** Tests unitarios del generador de catálogo y del analizador AST.
- **Evidencias esperadas:** `asset-catalog.json` poblado al 100 % automáticamente y suite completa de Etapa 1 en verde (`v0.2.0-proto`).
- **Evidencia del 2026-12-11:**
  - `python manage.py generate_asset_catalog --check` verificó el catálogo. Las pruebas confirmaron la reproducibilidad, los errores ante cambios y la detección AST en fragmentos analizados sin ejecutarlos.
  - `python manage.py test --verbosity 1` encontró 80 pruebas en Windows. Pasaron 78 y se omitieron dos pruebas de enlaces del sistema de archivos por permisos.
  - `python tests/smoke/local_asgi.py --journal-mode wal --chrome <ejecutable>` verificó el arranque con `DEBUG=False`, SQLite WAL, SSE y los flujos de interfaz en Chrome.
- **Definition of Done:** Cumple `DoD-01` a `DoD-10`.
- **Prioridad:** `P0`
- **Story Points:** `2` (`S`)
- **Skills requeridas:** `DevOps Engineer`, `QA Engineer`, `Python/Django Engineer`.
