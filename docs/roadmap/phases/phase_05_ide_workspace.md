# Etapa 5 — Development Workspace (IDE)

> **Estado de la Etapa:** `En progreso` (`18 SP` · 4 tareas · Hito objetivo: **`v0.5.0-mvp`**)
> **Objetivo de la Etapa:** Construir el entorno de desarrollo integrado de KronCode sobre Django Templates, tokens CSS BLANDSKRON y JavaScript modular 100 % offline, incorporando layout multipanel redimensionable, explorador completo CRUD, **Monaco Editor** multipestaña, visor de diferencias, terminal interactiva real **xterm.js** (ConPTY/POSIX PTY), búsqueda global y Panel de Problemas.

---

## Épica E5.1 — Shell Multipanel IDE y Sistema Seguro de Archivos
### Historia Técnica H5.1 — Layout Redimensionable y API Atómica de Edición

> El layout (`KC-05-T01`) está terminado. Para integrarse en él, una tarea usa `KronCode.ide` (`openView`, `openPanelView`, `toggle`) y escucha el evento `kroncode:layout`, que avisa de cada cambio de tamaño.
>
> La API de archivos (`KC-05-T02`) está terminada: `apps/projects/editor_api.py` y `apps/projects/files.py`, bajo `/api/projects/<id>/fs/`. Su contrato está en [`current_architecture.md`](../../architecture/current_architecture.md).

---

## Épica E5.2 — Monaco Editor Offline, Diff Viewer y Terminal Interactiva Real
### Historia Técnica H5.2 — Edición Multipestaña, Comparación de Versiones y Pseudo-Terminal Multiplataforma

> El editor (`KC-05-T03`) está terminado: Monaco 0.58.0 en `static/vendor/monaco/`, cargado por `static/js/ide/editor.js` al abrir el primer archivo. `KronCode.ide.editor.load()` devuelve `monaco`; `KronCode.ide.tabs.open(ruta, línea)` abre un archivo, y el evento `kroncode:file` avisa del archivo activo. El idioma (`nls/lang/es.js`) se carga como script antes del cargador AMD, porque no es un módulo.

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
