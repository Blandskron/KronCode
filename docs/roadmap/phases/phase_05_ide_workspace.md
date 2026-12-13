# Etapa 5 — Development Workspace (IDE)

> **Estado de la Etapa:** `En progreso` (`8 SP` · 2 tareas · Hito objetivo: **`v0.5.0-mvp`**)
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
>
> La comparación y la apertura rápida (`KC-05-T04`) están terminadas. `KronCode.ide.diff.open({ key, path, original, originalLabel, modified | model, modifiedLabel })` abre una comparación en una pestaña: el lado modificado es texto de sólo lectura o el modelo de un archivo abierto, que se edita y se guarda con `Ctrl+S`. Las propuestas del agente (`KC-07-T07`) y los cambios de Git (`KC-08-T03`) pueden usarla así. Otras pestañas que no son archivos se añaden con `KronCode.ide.tabs.addView`. La lista de rutas para `Ctrl+P` está en `GET /api/projects/<id>/fs/paths/`.
>
> El motor de terminal (`KC-05-T05`) está terminado: `apps/runtime/terminal.py` atiende `ws://127.0.0.1:<puerto>/ws/projects/<id>/terminal/?cols=N&rows=N`. El cliente envía `{"type": "input", "data"}` y `{"type": "resize", "cols", "rows"}`; recibe `{"type": "output", "data"}` y, al terminar la shell, `{"type": "exit", "code"}` y un cierre `1000`. Los rechazos se cierran con `4403` (origen o sesión), `4404` (workspace o ruta), `4429` (más de 8 terminales), `4400` (mensaje inválido) y `1011` (no se pudo abrir la shell). Es lo que usará `static/js/ide/terminal.js` en `KC-05-T06`.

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
