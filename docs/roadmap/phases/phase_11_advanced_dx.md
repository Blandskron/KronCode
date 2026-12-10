# Etapa 11 — Advanced Developer Experience

> **Estado de la Etapa:** `Por hacer` (`26 SP` · 5 tareas · Hito objetivo: `v0.9.8-rc.2`)
> **Objetivo de la Etapa:** Elevar la productividad diaria del desarrollador en KronCode incorporando inteligencia de lenguaje **LSP (Language Server Protocol)** en vivo, depuración base **DAP (Debug Adapter Protocol)**, asistencia de código inline rápida en Monaco Editor, virtualización de alto rendimiento para repositorios masivos y cumplimiento riguroso de accesibilidad WCAG 2.1 AA.

---

## Épica E11.1 — Inteligencia de Lenguaje (LSP), Depuración (DAP) y Edición Asistida Inline
### Historia Técnica H11.1 — Puentes ASGI hacia Language Servers y Debuggers Locales

#### `KC-11-T01` — Construir puente LSP backend (WebSocket ASGI ↔ STDIO de servidores instalados en el proyecto, ej. `pyright`/`ruff`/`tsserver`)
- **Identificador único:** `KC-11-T01`
- **Título:** Construir puente LSP backend (WebSocket ASGI ↔ STDIO de servidores instalados en el proyecto, ej. `pyright`/`ruff`/`tsserver`)
- **Descripción:** Implementar `apps/projects/lsp_bridge.py` y el endpoint WebSocket ASGI `/ws/projects/<ws_id>/lsp/<lang>/`: detecta de forma oportunista servidores LSP disponibles en el entorno virtual del workspace o PATH del usuario (ej. `basedpyright-langserver` / `pyright-langserver` / `pylsp` / `ruff server` para Python; `typescript-language-server` para JS/TS), lanza el subproceso con `shell=False` bajo `ProcessSupervisor` (restringido a proyectos con `is_trusted=True`) y traduce mensajes JSON-RPC con framing `Content-Length` entre STDIO y el WebSocket local, exponiendo además una función interna para que la herramienta `get_diagnostics` del agente consulte errores reales de tipado/sintaxis.
- **Objetivo:** Dotar tanto al editor Monaco como al `Agentic Core` de análisis estático y semántico exacto sin reimplementar analizadores por lenguaje.
- **Justificación técnica:** Permite que en la fase `VALIDAR` el agente vea instantáneamente errores de tipos o imports rotos sin siquiera esperar a una suite lenta de tests.
- **Estado inicial:** `Por hacer`
- **Dependencias:** `KC-05-T03`, `KC-02-T03` (paralelizable con Etapa 9 y Etapa 10).
- **Archivos o componentes afectados:** `apps/projects/lsp_bridge.py`, `config/asgi.py`, `apps/tools/catalog/code_intel.py`, `apps/projects/tests/test_lsp_bridge.py`.
- **Cambios requeridos:** Parser asíncrono de cabeceras `Content-Length: ...\r\n\r\n`, pool de 1 servidor LSP por `(workspace_id, language)` con apagado por inactividad y cierre limpio en `ProcessSupervisor`.
- **Riesgos:** Un proyecto sin servidor LSP instalado no debe mostrar errores intrusivos; simplemente opera con Monaco base + símbolos `Tree-sitter` e informa en la barra de estado *"LSP opcional no detectado"*.
- **Consideraciones de seguridad:** **Importante:** Solo iniciar servidores LSP desde el `.venv`/`node_modules/.bin` del workspace si el workspace tiene **`is_trusted == True`** (`KC-09-T02`), evitando ejecutar un binario falso `node_modules/.bin/typescript-language-server` plantado en un repo no confiable.
- **Criterios de aceptación:** Conecta bidireccionalmente mensajes JSON-RPC LSP (`initialize`, `textDocument/didOpen`, `publishDiagnostics`), bloquea arranque desde binarios de workspace no confiable y cierra el proceso LSP sin huérfanos al cerrar el workspace.
- **Pruebas requeridas:** Tests con servidor LSP mock/mínimo en Python por STDIO verificando framing `Content-Length`, diagnósticos, guardia `is_trusted` y limpieza de proceso.
- **Evidencias esperadas:** `pytest apps/projects/tests/test_lsp_bridge.py` en verde.
- **Definition of Done:** Cumple `RF-IDE-04` y `DoD-01` a `DoD-10`.
- **Prioridad:** `P1`
- **Story Points:** `8` (`XL`)
- **Skills requeridas:** `Desktop Application Engineer`, `Python/Django Engineer`, `Cybersecurity Engineer`.

#### `KC-11-T02` — Conectar cliente LSP en Monaco Editor: diagnósticos en tiempo real en Panel de Problemas, autocompletado semántico e *Ir a definición*
- **Identificador único:** `KC-11-T02`
- **Título:** Conectar cliente LSP en Monaco Editor: diagnósticos en tiempo real en Panel de Problemas, autocompletado semántico e *Ir a definición*
- **Descripción:** Implementar `static/js/ide/lsp-client.js` (cliente ligero JSON-RPC sobre WebSocket conectado a las APIs nativas de Monaco `registerCompletionItemProvider`, `registerHoverProvider`, `registerDefinitionProvider` y `setModelMarkers`): sincroniza apertura/cambios de pestañas, pinta subrayados de error/warning en Monaco, alimenta en vivo el **Panel de Problemas** y habilita `F12` / `Ctrl+Click` (*Ir a definición*, abriendo automáticamente la pestaña del archivo destino si no estaba abierta), con fallback transparente al índice de símbolos `Tree-sitter` cuando no hay LSP activo.
- **Objetivo:** Ofrecer navegación semántica, tooltips de firma (`hover`) y autocompletado inteligente 100 % local.
- **Justificación técnica:** Evita arrastrar paquetes pesados de `monaco-languageclient` llenos de dependencias de VS Code internas incompatibles fuera de Node.js, implementando un adaptador limpio directo para las 4 capacidades esenciales (`diagnostics`, `completion`, `hover`, `definition`).
- **Estado inicial:** `Por hacer`
- **Dependencias:** `KC-11-T01`.
- **Archivos o componentes afectados:** `static/js/ide/lsp-client.js`, `static/js/ide/editor.js`, `static/js/ide/problems-panel.js`, `tests/e2e/test_lsp_editor.py`.
- **Cambios requeridos:** Traductor de posiciones `Line/Column` Monaco (base 1) ↔ `Position` LSP (base 0), debouncing de `didChange` y fallback a `search_symbols` de Tree-sitter para `F12`.
- **Riesgos:** Tormenta de peticiones `completion` al escribir rápido (cancelar petición previa con `$/cancelRequest` y debounce de 80 ms).
- **Consideraciones de seguridad:** Renderizar `hover` Markdown de docstrings pasando siempre por `DOMPurify` / `IMarkdownString` seguro de Monaco (`isTrusted: false`).
- **Criterios de aceptación:** Los diagnósticos aparecen subrayados en Monaco y listados en el Panel de Problemas; `F12` navega a la definición en otro archivo tanto vía LSP como vía fallback Tree-sitter.
- **Pruebas requeridas:** Test E2E con el servidor LSP de prueba verificando `setModelMarkers`, autocompletado y salto entre archivos con `F12`.
- **Evidencias esperadas:** `pytest tests/e2e/test_lsp_editor.py` en verde.
- **Definition of Done:** Cumple `RF-IDE-04` y `DoD-01` a `DoD-10`.
- **Prioridad:** `P1`
- **Story Points:** `5` (`L`)
- **Skills requeridas:** `UX/UI Engineer`, `Python/Django Engineer`.

#### `KC-11-T03` — Puente base Debug Adapter Protocol (DAP) para depuración Python (`debugpy`): breakpoints, pila de llamadas e inspección local
- **Identificador único:** `KC-11-T03`
- **Título:** Puente base Debug Adapter Protocol (DAP) para depuración Python (`debugpy`): breakpoints, pila de llamadas e inspección local
- **Descripción:** Implementar `apps/runtime/dap_bridge.py` y `static/js/ide/debugger.js`: soporte base del **Debug Adapter Protocol** sobre WebSocket ASGI conectado inicialmente a `debugpy` (en el entorno Python del workspace confiable), permitiendo colocar/quitar *breakpoints* en el margen (*glyph margin*) de Monaco Editor, lanzar/detener sesión de depuración, controles `Continue`, `Step Over`, `Step Into`, `Step Out` y visualización de *Call Stack* y variables locales en el panel lateral.
- **Objetivo:** Cubrir la capacidad de debugging evaluada en la Sección 10 con una arquitectura DAP extensible a otros lenguajes en el futuro.
- **Justificación técnica:** Al ser Python el lenguaje principal del ecosistema KronCode, soportar `debugpy` mediante el estándar abierto DAP valida el protocolo completo con complejidad acotada.
- **Estado inicial:** `Por hacer`
- **Dependencias:** `KC-05-T03`, `KC-05-T05`.
- **Archivos o componentes afectados:** `apps/runtime/dap_bridge.py`, `static/js/ide/debugger.js`, `config/asgi.py`, `apps/runtime/tests/test_dap_bridge.py`.
- **Cambios requeridos:** Puente JSON-RPC DAP (`initialize`, `launch`, `setBreakpoints`, `threads`, `stackTrace`, `scopes`, `variables`, `next`, `continue`, `disconnect`), decoraciones de breakpoint y línea pausada en Monaco.
- **Riesgos:** `debugpy` no instalado en el `venv` del proyecto del usuario (mostrar indicación clara *"Instala `debugpy` en el entorno virtual de tu proyecto para depurar"* sin engordar ni mezclar el runtime congelado de KronCode con el proyecto del usuario).
- **Consideraciones de seguridad:** Exigir `workspace.is_trusted == True` y aprobación del usuario antes de lanzar un script en modo depuración; escuchar puertos internos de `debugpy` solo en `127.0.0.1` y registrarlos en `ProcessSupervisor`.
- **Criterios de aceptación:** Coloca un breakpoint en un script Python de prueba, detiene la ejecución en la línea exacta, muestra las variables locales, avanza un paso (`Step Over`) y finaliza limpiando el proceso.
- **Pruebas requeridas:** Test de integración DAP sobre script Python fixture con breakpoint real.
- **Evidencias esperadas:** `pytest apps/runtime/tests/test_dap_bridge.py` en verde.
- **Definition of Done:** Cumple `DoD-01` a `DoD-10`.
- **Prioridad:** `P2`
- **Story Points:** `5` (`L`)
- **Skills requeridas:** `Desktop Application Engineer`, `Python/Django Engineer`, `UX/UI Engineer`.

---

## Épica E11.2 — Asistencia Inline y Excelencia UX / Accesibilidad
### Historia Técnica H11.2 — Edición Rápida en Contexto, Escalabilidad Visual y WCAG 2.1 AA

#### `KC-11-T04` — Asistencia de código inline bajo demanda en Monaco (`Ctrl+I` con diff inline instantáneo) usando el rol de modelo rápido
- **Identificador único:** `KC-11-T04`
- **Título:** Asistencia de código inline bajo demanda en Monaco (`Ctrl+I` con diff inline instantáneo) usando el rol de modelo rápido
- **Descripción:** Implementar `static/js/ide/inline-assist.js` y endpoint SSE dedicado `/api/inference/inline-edit/`: al seleccionar un bloque de código en Monaco y pulsar `Ctrl+I`, despliega una barra flotante ligera (*"¿Qué deseas transformar o documentar en esta selección?"*), ensambla el contexto mínimo exacto (archivo actual + firmas AST vecinas), consulta el rol `Fast / Coding` del `InferenceGateway` con cancelación instantánea `Esc` y muestra el resultado como **diff inline dentro de Monaco** con botones **Aceptar (`Ctrl+Enter`)** o **Descartar (`Esc`)** registrando checkpoint previo.
- **Objetivo:** Ofrecer edición asistida ultrarrápida para micro-refactorizaciones sin necesidad de abrir una sesión agéntica completa.
- **Justificación técnica:** Separa la edición quirúrgica de 10 líneas (que tarda 1–2 segundos incluso en un modelo GGUF local 7B) de la planificación multi-archivo del `AgentOrchestrator`.
- **Estado inicial:** `Por hacer`
- **Dependencias:** `KC-03-T05`, `KC-05-T04`, `KC-06-T06`.
- **Archivos o componentes afectados:** `apps/inference/inline_views.py`, `static/js/ide/inline-assist.js`, `tests/e2e/test_inline_assist.py`.
- **Cambios requeridos:** Widget *ViewZone*/*OverlayWidget* en Monaco, prompt focalizado en reemplazo de rango exacto y acción deshacer (`Ctrl+Z` nativo del `EditStack` de Monaco + registro en `AuditEngine`).
- **Riesgos:** Que el modelo devuelva el bloque envuelto en triples backticks ```` ```python ```` (limpiar delimitadores Markdown automáticamente antes de construir el diff inline).
- **Consideraciones de seguridad:** Bloqueado si el usuario está sobre un archivo `.env` sensible o si el workspace es `STRICT_LOCAL_ONLY` y el rol `Fast` apunta a un proveedor remoto.
- **Criterios de aceptación:** Seleccionar una función en Monaco → `Ctrl+I` *"Añade docstring y type hints"* → previsualiza el diff inline en streaming → permite Aceptar o Descartar conservando el historial `Ctrl+Z` del editor.
- **Pruebas requeridas:** Test unitario del limpiador de bloques de código y test E2E de flujo `Ctrl+I` aceptar/descartar/cancelar.
- **Evidencias esperadas:** `pytest tests/e2e/test_inline_assist.py` en verde.
- **Definition of Done:** Cumple `DoD-01` a `DoD-10`.
- **Prioridad:** `P2`
- **Story Points:** `5` (`L`)
- **Skills requeridas:** `UX/UI Engineer`, `AI Engineer`.

#### `KC-11-T05` — Optimización UX/UI avanzada: editor de atajos de teclado personalizables, árboles virtualizados para >20k archivos y auditoría WCAG AA
- **Identificador único:** `KC-11-T05`
- **Título:** Optimización UX/UI avanzada: editor de atajos de teclado personalizables, árboles virtualizados para >20k archivos y auditoría WCAG AA
- **Descripción:** Implementar renderizado virtualizado por ventana visible en el explorador de archivos y listas largas de resultados (`static/js/ide/virtual-tree.js`) para mantener fluidez de 60 fps en repositorios de >20.000 archivos; añadir en Ajustes el gestor de **Atajos de Teclado** con detección de colisiones y persistencia en `UserPreferences`; e incorporar la suite automatizada `@axe-core/playwright` auditando contraste WCAG 2.1 AA, orden lógico de foco, *skip links*, navegación completa de árbol con flechas (`ArrowUp/Down/Left/Right`) y `prefers-reduced-motion` en temas `light` y `dark`.
- **Objetivo:** Superar el Quality Gate `QG-06` de rendimiento UI y accesibilidad profesional antes de entrar en Release Candidate.
- **Justificación técnica:** Renderizar 20.000 nodos `<li>` en el DOM degrada cualquier WebView; la virtualización mantiene el DOM por debajo de ~80 nodos activos constantes.
- **Estado inicial:** `Por hacer`
- **Dependencias:** `KC-05-T01`.
- **Archivos o componentes afectados:** `static/js/ide/virtual-tree.js`, `static/js/ide/shortcuts.js`, `templates/accounts/settings.html`, `tests/e2e/test_accessibility.py`, `tests/performance/test_ui_virtual_tree.py`.
- **Cambios requeridos:** Virtual scroll accesible (`aria-setsize`, `aria-posinset`, `aria-level`), mapa personalizable de keybindings y corrección de cualquier violación detectada por `axe-core`.
- **Riesgos:** Que la virtualización rompa la navegación por teclado si el elemento enfocado sale del viewport (mantener el nodo con foco activo anclado o actualizar el foco al desplazarse).
- **Consideraciones de seguridad:** Ninguna superficie nueva de red ni ejecución.
- **Criterios de aceptación:** Un árbol sintético de 20.000 archivos se desplaza y navega por teclado en < 16 ms por frame (< 150 ms de montaje inicial); `test_accessibility.py` reporta `0` violaciones críticas o serias WCAG 2.1 AA en todas las pantallas en modo claro y oscuro.
- **Pruebas requeridas:** Benchmark Playwright de 20.000 rutas y suite `axe-core` en ambos temas.
- **Evidencias esperadas:** Reportes de rendimiento y accesibilidad `QG-06` 100 % aprobados.
- **Definition of Done:** Cumple `RNF-PERF-01`, `RNF-UX-01` y `DoD-01` a `DoD-10`.
- **Prioridad:** `P1`
- **Story Points:** `3` (`M`)
- **Skills requeridas:** `UX/UI Engineer`, `QA Engineer`.
