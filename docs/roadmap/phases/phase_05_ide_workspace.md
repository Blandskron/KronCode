# Etapa 5 — Development Workspace (IDE)

> **Estado de la Etapa:** `Por hacer` (`39 SP` · 7 tareas · Hito objetivo: **`v0.5.0-mvp`**)
> **Objetivo de la Etapa:** Construir el entorno de desarrollo integrado de KronCode sobre Django Templates, tokens CSS BLANDSKRON y JavaScript modular 100 % offline, incorporando layout multipanel redimensionable, explorador completo CRUD, **Monaco Editor** multipestaña, visor de diferencias, terminal interactiva real **xterm.js** (ConPTY/POSIX PTY), búsqueda global y Panel de Problemas.

---

## Épica E5.1 — Shell Multipanel IDE y Sistema Seguro de Archivos
### Historia Técnica H5.1 — Layout Redimensionable y API Atómica de Edición

#### `KC-05-T01` — Diseñar e implementar el Shell IDE multipanel redimensionable con Activity Bar, atajos y persistencia de layout
- **Identificador único:** `KC-05-T01`
- **Título:** Diseñar e implementar el Shell IDE multipanel redimensionable con Activity Bar, atajos y persistencia de layout
- **Descripción:** Evolucionar la experiencia de workspace (`templates/ide/workspace.html`, `static/css/ide.css`, `static/js/ide/layout.js`) respetando el Kron Design System (`docs/design-system/`, patrones en `static/kds/patterns/workbench.css`): *Activity Bar* izquierda (Explorador, Búsqueda, Git, Agentes/Planes, Modelos, Skills/MCP, Auditoría), panel lateral primario redimensionable, área central de pestañas de editor, panel inferior colapsable (Terminal, Ejecución, Problemas), panel derecho agéntico/conversacional, barra de estado inferior, atajos de teclado estándar (`Ctrl+B`, `Ctrl+J`, `Ctrl+Shift+E`, `Ctrl+Shift+F`, `Ctrl+Shift+G`) y accesibilidad ARIA completa.
- **Objetivo:** Proveer la estructura ergonómica de un IDE profesional sin abandonar Django Templates ni introducir frameworks SPA pesados.
- **Justificación técnica:** Cumple los requisitos de layout redimensionable, temas claro/oscuro/sistema y accesibilidad de la Sección 10.
- **Estado inicial:** `Por hacer`
- **Dependencias:** `KC-01-T07` (paralelizable con Etapa 3).
- **Archivos o componentes afectados:** `templates/ide/workspace.html`, `static/css/ide.css`, `static/js/ide/layout.js`, `static/js/ide/shortcuts.js`, `static/vendor/lucide/sprite.svg` (nuevos iconos con `kds.py icons`), `apps/projects/views.py`, `apps/projects/urls.py`.
- **Cambios requeridos:** Divisores (*splitters*) accesibles con soporte puntero y teclado (`ArrowLeft`/`ArrowRight`), persistencia de tamaños por workspace y barra de estado reactiva.
- **Riesgos:** Pérdida de rendimiento al arrastrar divisores sobre Monaco/xterm (usar `requestAnimationFrame` y notificar `layout()`/`fit()` sin reflujos síncronos forzados).
- **Consideraciones de seguridad:** Cero estilos o fuentes externas; iconos 100 % en sprite SVG local.
- **Criterios de aceptación:** Todos los paneles se redimensionan, colapsan y restauran su estado tras recargar; navegación completa por teclado y soporte impecable de temas `light`/`dark`/`system`.
- **Pruebas requeridas:** Tests de vista Django de workspace + verificación de atributos ARIA (`role="tablist"`, `aria-expanded`) y atajos.
- **Evidencias esperadas:** Tests de renderizado y layout IDE en verde.
- **Definition of Done:** Cumple `RF-IDE-01` y `DoD-01` a `DoD-10`.
- **Prioridad:** `P0`
- **Story Points:** `8` (`XL`)
- **Skills requeridas:** `UX/UI Engineer`, `Python/Django Engineer`.

#### `KC-05-T02` — API backend segura de sistema de archivos para el IDE (lectura/escritura atómica, detección de binarios, `etag` anti-colisión, CRUD)
- **Identificador único:** `KC-05-T02`
- **Título:** API backend segura de sistema de archivos para el IDE (lectura/escritura atómica, detección de binarios, `etag` anti-colisión, CRUD)
- **Descripción:** Implementar `apps/projects/editor_api.py` cerrando el Sprint 16.1 y añadiendo operaciones completas para el explorador y el editor: árbol perezoso expandible, lectura de archivo con detección de binarios/codificación/tamaño máximo seguro, escritura atómica (`NamedTemporaryFile` + `os.replace`) protegida con hash `sha256`/`mtime` (`409 Conflict` si el archivo cambió externamente en disco mientras estaba abierto), creación de archivos/carpetas, renombrado y eliminación con diálogo de confirmación.
- **Objetivo:** Conectar el explorador de archivos y Monaco Editor al disco local de manera rápida, atómica y protegida frente a corrupción o path traversal.
- **Justificación técnica:** En `apps/projects` hoy los archivos no se pueden abrir ni editar; la edición concurrente humano + agente exige control optimista `etag`/`sha256` para no pisar cambios silenciosamente.
- **Estado inicial:** `Por hacer`
- **Dependencias:** `KC-01-T01`.
- **Archivos o componentes afectados:** `apps/projects/editor_api.py`, `apps/projects/services.py`, `apps/projects/urls.py`, `apps/projects/tests/test_editor_api.py`.
- **Cambios requeridos:** Endpoints JSON autenticados bajo `/api/projects/<ws_id>/fs/...` pasando obligatoriamente por `CanonicalPathGuard`.
- **Riesgos:** Corrupción de finales de línea (`CRLF` vs `LF`) al guardar en Windows (detectar y preservar el estilo de fin de línea original del archivo).
- **Consideraciones de seguridad:** Validar `workspace.user == request.user`, CSRF obligatorio en mutaciones, prohibir escapar por symlinks y mostrar advertencia explícita cuando el humano abre manualmente un archivo sensible `.env` en el editor (marcándolo con badge *"Excluido del contexto IA"*).
- **Criterios de aceptación:** Lectura, creación, guardado atómico (preservando `LF`/`CRLF`), renombrado, borrado, rechazo de binarios pesados como texto y retorno `409 Conflict` ante modificación externa concurrente.
- **Pruebas requeridas:** Suite exhaustiva en `apps/projects/tests/test_editor_api.py` incluyendo colisión `409`, binarios, UTF-8, `LF`/`CRLF` e intentos de path/symlink traversal.
- **Evidencias esperadas:** Tests de API de sistema de archivos al 100 %.
- **Definition of Done:** Cumple `SEC-FS-01` y `DoD-01` a `DoD-10`.
- **Prioridad:** `P0`
- **Story Points:** `5` (`L`)
- **Skills requeridas:** `Python/Django Engineer`, `Cybersecurity Engineer`.

---

## Épica E5.2 — Monaco Editor Offline, Diff Viewer y Terminal Interactiva Real
### Historia Técnica H5.2 — Edición Multipestaña, Comparación de Versiones y Pseudo-Terminal Multiplataforma

#### `KC-05-T03` — Vendorizar e integrar Monaco Editor 100 % offline con pestañas múltiples, estado dirty, búsqueda/reemplazo y temas BLANDSKRON
- **Identificador único:** `KC-05-T03`
- **Título:** Vendorizar e integrar Monaco Editor 100 % offline con pestañas múltiples, estado dirty, búsqueda/reemplazo y temas BLANDSKRON
- **Descripción:** Empaquetar localmente **Monaco Editor** (MIT) y sus Web Workers esenciales en `static/vendor/monaco/`, configurar `MonacoEnvironment.getWorkerUrl` hacia rutas estáticas locales (cero CDN), definir dos temas personalizados de Monaco sincronizados en vivo con los tokens claro y oscuro de `base.css`/`code-theme.css`, e implementar `static/js/ide/editor.js`: gestor de modelos en memoria (`monaco.editor.createModel`), pestañas múltiples reordenables/cerrables, indicador de cambios sin guardar (*dirty dot*), guardado `Ctrl+S` con resolución de conflictos `409`, migas de ruta, autocompletado léxico/lenguaje base y búsqueda/reemplazo local (`Ctrl+F` / `Ctrl+H`).
- **Objetivo:** Entregar un editor de código de nivel VS Code funcionando 100 % offline dentro de KronCode.
- **Justificación técnica:** Cumple el núcleo de la Sección 10 (`ADR-0006`).
- **Estado inicial:** `Por hacer`
- **Dependencias:** `KC-05-T01`, `KC-05-T02`.
- **Archivos o componentes afectados:** `static/vendor/monaco/`, `static/js/ide/editor.js`, `static/js/ide/tabs.js`, `templates/ide/workspace.html`, `tests/e2e/test_monaco_offline.py`.
- **Cambios requeridos:** Integración AMD/ESM local de Monaco, sincronizador con `KronCodeTheme`, preservación de estado de scroll/cursor al cambiar entre pestañas y alerta `beforeunload` / cierre de pestaña si `isDirty == true`.
- **Riesgos:** Fugas de memoria si no se invoca `model.dispose()` al cerrar definitivamente una pestaña sin cambios pendientes.
- **Consideraciones de seguridad:** Compatible con CSP `script-src 'self'; worker-src 'self' blob:`.
- **Criterios de aceptación:** Abre y edita simultáneamente 5+ archivos de distintos lenguajes con syntax highlighting, autocompletado base y búsqueda/reemplazo sin conexión a Internet; cambia instantáneamente entre tema claro y oscuro; advierte antes de cerrar una pestaña con cambios sin guardar.
- **Pruebas requeridas:** Test de integración/E2E con red bloqueada verificando carga de workers Monaco, edición, estado dirty y guardado real en disco.
- **Evidencias esperadas:** Ejecución exitosa de `test_monaco_offline.py` con `0` errores de consola ni peticiones externas.
- **Definition of Done:** Cumple `RF-IDE-02`, `ADR-0006` y `DoD-01` a `DoD-10`.
- **Prioridad:** `P0`
- **Story Points:** `8` (`XL`)
- **Skills requeridas:** `UX/UI Engineer`, `Desktop Application Engineer`.

#### `KC-05-T04` — Integrar Monaco Diff Editor (lado a lado e inline) y paleta rápida de navegación de archivos (`Ctrl+P`)
- **Identificador único:** `KC-05-T04`
- **Título:** Integrar Monaco Diff Editor (lado a lado e inline) y paleta rápida de navegación de archivos (`Ctrl+P`)
- **Descripción:** Implementar `static/js/ide/diff-viewer.js` usando `monaco.editor.createDiffEditor` (conmutador lado a lado vs inline, navegación entre cambios siguiente/anterior) reutilizable tanto para comparar versiones/conflictos como para previsualizar propuestas del agente, junto con la paleta modal rápida de navegación difusa (*fuzzy finder* `Ctrl+P` e *Ir a línea* `Ctrl+G`) alimentada por el índice ligero de rutas del workspace.
- **Objetivo:** Permitir navegación instantánea sin ratón y revisión profesional de diferencias de código.
- **Justificación técnica:** Esencial para revisar modificaciones del agente (Etapa 7) y cambios Git (Etapa 8).
- **Estado inicial:** `Por hacer`
- **Dependencias:** `KC-05-T03`.
- **Archivos o componentes afectados:** `static/js/ide/diff-viewer.js`, `static/js/ide/quick-open.js`, `apps/projects/editor_api.py` (endpoint rápido de lista filtrada de rutas respetando `.gitignore`), `apps/projects/tests/test_quick_open.py`.
- **Cambios requeridos:** Componente pestaña de tipo `diff`, algoritmo ligero de score difuso en cliente/servidor y modal accesible `<dialog>` para `Ctrl+P`.
- **Riesgos:** Listas de >50.000 archivos en repos enormes si no se filtran carpetas ignoradas (usar obligatoriamente `pathspec` con `.gitignore` y límite paginado/top-100 en render DOM).
- **Consideraciones de seguridad:** Respetar exclusiones del workspace y no indexar fuera de `root_path`.
- **Criterios de aceptación:** `Ctrl+P` abre cualquier archivo del proyecto en < 100 ms con teclado; el Diff Editor renderiza comparaciones lado a lado e inline con colores semánticos del tema activo.
- **Pruebas requeridas:** Tests de filtrado rápido de archivos y apertura de pestaña Diff.
- **Evidencias esperadas:** Tests funcionales en verde.
- **Definition of Done:** Cumple `RF-IDE-02` y `DoD-01` a `DoD-10`.
- **Prioridad:** `P0`
- **Story Points:** `5` (`L`)
- **Skills requeridas:** `UX/UI Engineer`, `Python/Django Engineer`.

#### `KC-05-T05` — Construir Terminal Engine backend ASGI WebSocket sobre `pywinpty` (ConPTY Windows) y `ptyprocess` (POSIX PTY)
- **Identificador único:** `KC-05-T05`
- **Título:** Construir Terminal Engine backend ASGI WebSocket sobre `pywinpty` (ConPTY Windows) y `ptyprocess` (POSIX PTY)
- **Descripción:** Implementar `apps/runtime/terminal.py` y el endpoint WebSocket ASGI `/ws/projects/<ws_id>/terminal/` en `config/asgi.py`: abstracción multiplataforma que abre una pseudo-terminal nativa (`pywinpty.PtyProcess` sobre ConPTY en Windows detectando PowerShell/CMD; `ptyprocess.PtyProcessUnicode` en Linux/macOS detectando `$SHELL`) iniciada en `workspace.root_path`, con soporte bidireccional asíncrono de entrada/salida, eventos `resize(cols, rows)`, límite de sesiones concurrentes y terminación garantizada al cerrar el WebSocket o el `ProcessSupervisor`.
- **Objetivo:** Proveer una terminal real interactiva para el desarrollador humano dentro de KronCode.
- **Justificación técnica:** Un simple formulario HTTP de comandos no permite usar REPLs (`python`, `manage.py shell`), `git` interactivo, colores ANSI ni `Ctrl+C`.
- **Estado inicial:** `Por hacer`
- **Dependencias:** `KC-01-T04` (paralelizable con `KC-05-T03`).
- **Archivos o componentes afectados:** `apps/runtime/terminal.py`, `config/asgi.py`, `requirements.txt` (`pywinpty; sys_platform == 'win32'`, `ptyprocess; sys_platform != 'win32'`), `apps/runtime/tests/test_terminal_pty.py`.
- **Cambios requeridos:** Router ASGI ligero para HTTP + WebSocket (sin requerir Redis), validación de sesión autenticada y cabecera `Origin` en el handshake WebSocket, registro del PID de la shell en `ProcessSupervisor`.
- **Riesgos:** Bloqueo del event loop asyncio al leer descriptores PTY síncronos (ejecutar lecturas bloqueantes en `asyncio.to_thread` con cola acotada y *backpressure* ante salidas masivas como `cat` de un archivo grande).
- **Consideraciones de seguridad:** **Crítico (`TM-13`/`TM-15`):** El handshake WebSocket debe verificar obligatoriamente cookie de sesión autenticada + `Host == 127.0.0.1:<port>` + `Origin == http://127.0.0.1:<port>` antes de aceptar (`websocket.accept()`); rechazar con `4403` cualquier conexión sin origen válido para impedir Cross-Site WebSocket Hijacking (CSWSH).
- **Criterios de aceptación:** Conexión WebSocket autenticada abre shell real en el directorio del workspace, transmite stdout/stderr ANSI, procesa `resize`, envía `Ctrl+C` (`\x03`), mata el proceso PTY al desconectar y rechaza conexiones WebSocket anónimas o con `Origin` externo.
- **Pruebas requeridas:** Tests asíncronos de integración WebSocket PTY (comando eco, resize, cierre sin proceso huérfano y test de seguridad CSWSH con `Origin: https://evil.com`).
- **Evidencias esperadas:** `pytest apps/runtime/tests/test_terminal_pty.py` en verde.
- **Definition of Done:** Cumple `RF-IDE-03`, `SEC-NET-02` y `DoD-01` a `DoD-10`.
- **Prioridad:** `P0`
- **Story Points:** `5` (`L`)
- **Skills requeridas:** `Desktop Application Engineer`, `Python/Django Engineer`, `Cybersecurity Engineer`.

#### `KC-05-T06` — Vendorizar e integrar `xterm.js` offline (múltiples sesiones, resize automático, búsqueda, consola de ejecución)
- **Identificador único:** `KC-05-T06`
- **Título:** Vendorizar e integrar `xterm.js` offline (múltiples sesiones, resize automático, búsqueda, consola de ejecución)
- **Descripción:** Vendorizar localmente `@xterm/xterm`, `@xterm/addon-fit` y `@xterm/addon-search` (MIT) en `static/vendor/xterm/` e implementar `static/js/ide/terminal.js`: soporte de múltiples pestañas de terminal por workspace, ajuste automático de filas/columnas al redimensionar el panel inferior (`ResizeObserver` → `fitAddon.fit()` → mensaje JSON `resize` por WebSocket), copiado/pegado, búsqueda en buffer, sincronización cromática con los temas claro y oscuro de KronCode y pestaña separada de **Consola de Ejecución** (solo lectura para salida limpia de tests y comandos del agente).
- **Objetivo:** Completar la experiencia visual de terminal y consola de ejecución offline en el IDE.
- **Justificación técnica:** Separa limpiamente la terminal interactiva del desarrollador humano respecto a la consola auditada donde se muestran las ejecuciones autorizadas del agente.
- **Estado inicial:** `Por hacer`
- **Dependencias:** `KC-05-T01`, `KC-05-T05`.
- **Archivos o componentes afectados:** `static/vendor/xterm/`, `static/js/ide/terminal.js`, `templates/ide/workspace.html`, `tests/e2e/test_terminal_ui.py`.
- **Cambios requeridos:** Componente JS modular, reconexión controlada o aviso de sesión finalizada con botón *"Reiniciar terminal"*, atajo `` Ctrl+` `` para mostrar/enfocar terminal.
- **Riesgos:** Captura de atajos globales del IDE dentro de `xterm.js` (usar `attachCustomKeyEventHandler` para dejar pasar atajos reservados del shell IDE como `Ctrl+P` cuando corresponda sin romper `Ctrl+C` en terminal).
- **Consideraciones de seguridad:** Enlaces clicables en terminal nunca ejecutan archivos locales automáticamente; abren rutas internas del workspace directamente en una pestaña de Monaco Editor.
- **Criterios de aceptación:** El usuario puede abrir 2+ terminales simultáneas offline, redimensionar el panel sin corromper el ajuste de líneas, copiar/pegar y hacer clic en un `archivo.py:42` de un traceback para saltar a la línea 42 en Monaco.
- **Pruebas requeridas:** Test E2E offline verificando renderizado `xterm.js`, ejecución de comando y salto desde ruta:línea al editor.
- **Evidencias esperadas:** `test_terminal_ui.py` pasando en verde.
- **Definition of Done:** Cumple `RF-IDE-03`, `ADR-0006` y `DoD-01` a `DoD-10`.
- **Prioridad:** `P0`
- **Story Points:** `5` (`L`)
- **Skills requeridas:** `UX/UI Engineer`, `Desktop Application Engineer`.

#### `KC-05-T07` — Búsqueda global rápida en workspace con reemplazo controlado y Panel de Problemas unificado
- **Identificador único:** `KC-05-T07`
- **Título:** Búsqueda global rápida en workspace con reemplazo controlado y Panel de Problemas unificado
- **Descripción:** Evolucionar `WorkspaceService.search_text` (cerrando Sprint 16.2) para utilizar `ripgrep` (`rg --json`, `shell=False`) cuando esté disponible o motor Python multihilo con `pathspec` (`.gitignore`), soportando regex/case-sensitive/filtros glob, informando `total`, `scanned_files` y `truncated`, añadiendo previsualización de reemplazo global con confirmación, e implementando el **Panel de Problemas** en el panel inferior (capaz de recolectar fallos parseados de `run_tests`/linters y futuros diagnósticos LSP con salto directo archivo:línea en Monaco).
- **Objetivo:** Completar las herramientas esenciales de navegación y diagnóstico del MVP (`v0.5.0-mvp`).
- **Justificación técnica:** Corrige el bug actual de `services.py:74` (`r['file'] == file`), elimina la lista hardcodeada de carpetas ignoradas y habilita el ciclo rápido de localización y corrección de errores.
- **Estado inicial:** `Por hacer`
- **Dependencias:** `KC-05-T02`, `KC-05-T03`.
- **Archivos o componentes afectados:** `apps/projects/search_service.py`, `apps/projects/editor_api.py`, `static/js/ide/global-search.js`, `static/js/ide/problems-panel.js`, `apps/projects/tests/test_global_search.py`.
- **Cambios requeridos:** Motor de búsqueda con `pathspec`, reemplazo multi-archivo atómico con vista previa diff y colector de diagnósticos para el Panel de Problemas.
- **Riesgos:** Expresiones regulares patológicas (*ReDoS*) en el fallback Python (aplicar timeout por búsqueda y captura segura de `re.error`).
- **Consideraciones de seguridad:** Ejecutar `rg` siempre con `shell=False` y `--no-follow` (sin seguir symlinks fuera del workspace) y excluir archivos sensibles del reemplazo masivo.
- **Criterios de aceptación:** La búsqueda respeta `.gitignore` real, informa exactamente si hubo truncamiento, permite saltar a la línea exacta en Monaco y previsualizar reemplazos; al cerrar esta tarea se verifican todos los criterios del hito **`v0.5.0-mvp`**.
- **Pruebas requeridas:** Tests unitarios y de integración con `.gitignore` anidados, regex inválidas, truncamiento honesto y reemplazo multi-archivo.
- **Evidencias esperadas:** Suite `apps/projects/tests/` al 100 % y verificación E2E offline del MVP.
- **Definition of Done:** Cumple `RF-IDE-01` a `RF-IDE-03` y `DoD-01` a `DoD-10`.
- **Prioridad:** `P1`
- **Story Points:** `3` (`M`)
- **Skills requeridas:** `Python/Django Engineer`, `UX/UI Engineer`.
