# Changelog

Todos los cambios notables en KronCode (antes Blandskron AI) se documentan en este archivo.

El formato está basado en [Keep a Changelog](https://keepachangelog.com/es-ES/1.0.0/).

## [No publicado]

### Added
- **Detección de hardware (KC-04-T03):** `apps/core/hardware.py` describe el procesador, la memoria, el disco y las gráficas con CUDA, ROCm, Metal o Vulkan, sin instalar PyTorch. Si no hay gráfica o su controlador no responde, el perfil queda en sólo CPU. Se consulta en `/api/core/hardware/`; todavía no hay pantalla. Probado con una gráfica real sólo en Windows con Vulkan.
- **Descargas de modelos (KC-04-T02):** `apps/runtime/downloader.py` descarga modelos que se pueden pausar, reanudar y cancelar, también tras reiniciar KronCode. Comprueba el espacio en disco, sigue sólo redirecciones HTTPS y entrega el avance por SSE en `/runtime/downloads/events/`. El archivo se activa cuando coincide su SHA-256 y su plantilla es segura. Todavía no hay pantalla ni buscador para iniciarlas. Probado con un servidor local; falta una descarga real desde Hugging Face.
- **Lector de cabeceras GGUF (KC-04-T01):** `gguf_inspector.py` obtiene arquitectura, parámetros, cuantización, contexto, capas, licencia y plantilla de chat sin cargar el modelo. Agrupa los modelos divididos, nombra las partes que faltan y rechaza cabeceras truncadas o manipuladas. Marca las plantillas con código para escapar de Jinja (`CVE-2024-34359`). Los motores todavía no lo usan al cargar. Con un modelo real de 151.936 tokens tarda entre 25 y 50 ms según la carga del equipo; el límite acordado es de 100 ms.
- **Kron Design System:** Base visual común del ecosistema Kron en `static/kds/`, con tokens `--kron-*` en cuatro niveles, componentes por Atomic Design y la identidad terracota de KronCode aparte, en `brand.css`. Inter, JetBrains Mono y Lucide se sirven en local. Incluye documentación en `docs/design-system/`, un catálogo vivo sólo para desarrollo y las skills `kron-design-system`, `kron-branding`, `django-frontend` y `ui-ux-pro-max`.
- **Interfaz renovada:** Todas las pantallas usan los componentes nuevos, con densidad compacta, acciones principales neutras y una barra superior con la ruta. Añade atajos (`Ctrl+B`, `Ctrl+L`, `Ctrl+/`), enlace para saltar al contenido y envíos ocupados sin duplicados. Los errores permanecen hasta cerrarlos y la auditoría permite filtrar los envíos a modelos.
- **Validación de interfaz:** `tests/smoke/ui_quality.py` revisa 248 combinaciones de pantalla, tamaño y tema con axe, diez flujos de teclado y formularios, y Lighthouse. La línea base tenía 402 incumplimientos; ahora no hay ninguno. Falta abrir la interfaz en Linux y macOS y recorrerla con un lector de pantalla.
- **Chat sobre el enrutador (KC-03-T06):** "Detener" interrumpe el modelo en el servidor y conserva el texto parcial, igual que cerrar la página. Cada respuesta guarda y muestra el modelo, los tokens, la velocidad, el tiempo hasta el primer token y el costo si se conoce. El historial se recorta a la ventana del modelo e indica cuántos mensajes quedaron fuera. Un selector en la barra superior permite usar el modelo local, los de Ollama y LM Studio o los remotos ya asignados a otra tarea, y el perfil muestra el estado del motor. Con esta tarea termina la Etapa 3. Probado con motores simulados; falta una prueba con motores y proveedores reales.
- **Enrutador de inferencia (KC-03-T05):** Cada persona puede asignar un modelo distinto al chat, al agente, a las tareas rápidas y a los embeddings. Los workspaces sólo admiten modelos locales hasta que su dueño lo cambia en la tarjeta del workspace. Un fallo local nunca recurre a un proveedor remoto y cada envío fuera del equipo queda en la auditoría, sin su contenido. El agente usa herramientas nativas, esquema forzado o texto etiquetado según el modelo, con dos correcciones de formato como máximo.
- **Anthropic, Gemini y bóveda (KC-03-T04):** Adaptadores directos para ambas API y un servicio que guarda las claves de proveedores sólo en el llavero del sistema.
- **Proveedores compatibles con OpenAI (KC-03-T03):** Un adaptador para Ollama, LM Studio, OpenAI, Groq, DeepSeek, OpenRouter, Azure y servidores propios, con herramientas, razonamiento, embeddings y reintentos. La dirección se comprueba al conectar para impedir el acceso a metadatos de nube.
- **Modelos GGUF en un proceso aparte (KC-03-T02):** `LlamaServerAdapter` supervisa `llama-server` en loopback, carga el modelo una sola vez, lo reinicia si falla y cancela de inmediato. `LlamaCppBackend` conserva el modelo cargado y atiende una petición a la vez. Probado con un servidor simulado; falta una prueba con el binario real.
- **Contratos de inferencia (KC-03-T01):** Contratos inmutables para mensajes con imágenes, herramientas, respuestas estructuradas, embeddings, capacidades, uso y costos. `stream_events` emite eventos tipados, admite cancelación y normaliza los errores sin mostrar credenciales. El chat y los agentes siguen usando los métodos anteriores.
- **Instaladores (KC-02-T06):** Instalador de Windows por usuario con Inno Setup, paquete `.deb` y AppImage para Linux, cada uno con su SHA-256, y un esqueleto de `.dmg` para macOS. La desinstalación conserva los datos y los modelos. El ciclo de instalación pasó en [Windows y Ubuntu](https://github.com/Blandskron/KronCode/actions/runs/48916788745).
- **Prueba del ejecutable (KC-02-T07):** El workflow `ci-desktop-smoke.yml` compila el bundle y lo arranca en Windows y Ubuntu 22.04 sin Python en el `PATH`. En Windows también abre la ventana, comprueba la sesión y la cierra. El autodiagnóstico tardó 2,4 s en Windows y 1,1 s en Ubuntu en la [primera ejecución aprobada](https://github.com/Blandskron/KronCode/actions/runs/48912868985).
- **Bundle Desktop (KC-02-T05):** `packaging/build_bundle.py` y `packaging/pyinstaller/kroncode.spec` compilan KronCode con `PyInstaller --onedir`, estáticos precompilados y una verificación que rechaza datos del usuario, secretos y modelos. El bundle resuelve plantillas y estáticos desde su carpeta interna.
- **Ventana nativa (KC-02-T04):** `python kroncode_app.py` abre KronCode en pywebview con la sesión Desktop, recuerda tamaño, posición y maximizado, y ofrece *Examinar carpeta…* al registrar un workspace. Si el arranque falla, muestra el diagnóstico, el registro y la restauración del respaldo SQLite. `--headless-check` verifica el ciclo sin interfaz gráfica.
- **Supervisor de procesos (KC-02-T03):** Job Objects en Windows, grupos con guardián en POSIX, reinicio acotado, heartbeats opcionales y cierre coordinado. El arranque web supervisa el worker de inferencia.
- **Sesión Desktop (KC-02-T02):** Uvicorn embebido en loopback con puerto dinámico, inicio de sesión por código de un solo uso y opción persistente de bloqueo por contraseña.
- **Arranque de escritorio (KC-02-T01):** `python -m desktop` prepara la instalación con bloqueo de instancia, llave de Django en el llavero nativo o archivo privado, logs rotativos y respaldo SQLite verificado antes de migrar.
- **Controles de Foundation (KC-01-T08):** Generador reproducible del catálogo de activos y comprobación con `--check`. La suite Django incluye el análisis AST de llamadas con `shell=True`, `os.system` y `eval`.
- **Identidad de KronCode (KC-01-T07):** Isotipo SVG, favicon y manifiesto locales, color de navegador adaptado al tema y páginas 404 y 500 con un enlace de regreso.
- **Conversaciones y cuenta (KC-01-T06):** Edición del título y las instrucciones, borrado de mensajes, preferencias de tema por cuenta y cambio de contraseña.
- **Seguridad local (KC-01-T05):** Control de host y origen en Django y ASGI, política CSP que limita los scripts al mismo origen y un endpoint público mínimo de disponibilidad. Las métricas de salud requieren sesión.
- **Plataforma local (KC-01-T04):** Django 5.2 LTS y Uvicorn en loopback, estáticos con `DEBUG=False` y rutas de usuario para la base, los modelos y los logs. SQLite usa WAL en runtimes corregidos. La preparación de datos puede adoptar una base anterior conservando el archivo original.
- **Chat offline (KC-01-T03):** DOMPurify 3.5.1, marked 18.4.1 y highlight.js 11.12.0 se sirven desde `static/vendor/`, con licencias y hashes verificados.
- **Auditoría (KC-01-T02):** `/audit/` registra inicios y cierres de sesión, ejecuciones de herramientas y vistas previas. La consulta ofrece filtros por fecha y acción, y permite a superusuarios filtrar por usuario.
- **Interfaz (Ciclo 12):** Rediseño completo del front. Sistema de diseño con tokens en `static/css/`, modo claro y oscuro más seguimiento del sistema, iconografía SVG local (`templates/base/_icons.html`), shell de aplicación con barra lateral colapsable, y superficie conversacional con composer que crece, parada de generación y bloques de código con copiado. Sin CSS embebido en plantillas y sin emojis.
- **Inferencia:** Camino conversacional en el contrato del motor. `ChatRequest`/`ChatTurn` en `apps/inference/contracts.py` y los métodos `chat()`/`chat_stream()` en `InferenceBackend`. El backend es ahora quien aplica la plantilla de chat del modelo.
- **Backlog:** Los pendientes detectados en los ciclos 12–17 se consolidaron en el roadmap.

### Fixed
- **Cancelación en Windows:** Detener una respuesta podía tardar hasta agotar el tiempo de espera si el servidor no enviaba datos. Ahora la conexión se cierra al momento.
- **Bundle Desktop:** Incluye las etiquetas de plantilla, el middleware y los demás módulos que Django carga por nombre. Sin ellos el ejecutable no arrancaba.
- **WebKitGTK:** La sesión Desktop y el puente nativo funcionan en Linux sin relajar la CSP.
- **Pantalla de recuperación:** Espera a que termine de cargar la pantalla inicial. Un fallo de arranque muy rápido podía dejarla sin diagnóstico.
- **Worker local:** `run_ai_worker` lee correctamente la opción `--model-path` de Django.
- **Credenciales iniciales:** Los instaladores dejan la creación del administrador al usuario. Si la instalación carece de una clave Django configurada, genera una y la guarda en su directorio de configuración.
- **Chat en ASGI:** Uvicorn entrega los eventos SSE a medida que el backend genera la respuesta.
- **Seguridad del chat (KC-01-T03):** El historial y las respuestas en streaming insertan fragmentos saneados. Se conservan el formato Markdown y el resaltado, y se usa texto plano si el saneamiento falla.
- **Privacidad (KC-01-T02):** Los resultados del agente y las descripciones de auditoría se redactan antes de guardarse. El registro reconoce claves de proveedores, credenciales de URL y bloques de claves privadas.
- **Seguridad (KC-01-T01):** Las herramientas reciben el workspace de la sesión autenticada. Las rutas se validan de forma canónica, los archivos sensibles se bloquean y las ediciones aprobadas se aplican de forma atómica. Los subprocesos usan argumentos estructurados, entorno filtrado y aprobación por paso.
- **Chat:** Los mensajes con la misma marca temporal conservan su orden de inserción al preparar el historial de inferencia.

### Changed
- **Preferencias del navegador (KC-01-T07):** El tema y la barra lateral se guardan bajo `kroncode.*`. Las claves anteriores siguen disponibles como respaldo.
- **Interfaz (KC-01-T06):** Formularios de autenticación en español, zona horaria configurable, registro de workspaces con errores por campo y sesiones del agente ordenadas de más reciente a más antigua.
- **Documentación:** El roadmap concentra el backlog activo. Se retiraron el plan de trabajo completado, el backlog antiguo de sprints y dos documentos fundacionales absorbidos por la visión del producto y el modelo de amenazas.
- **Chat:** El modelo continuaba escribiendo después de responder, inventando turnos de `Usuario:`/`Asistente:` hasta agotar `max_tokens`. La vista formateaba el diálogo a mano en un formato ajeno al modelo instruct y ningún llamador definía secuencias de parada. Ahora el historial viaja como turnos con rol y `LlamaCppBackend` usa `create_chat_completion`, que aplica la plantilla embebida en el GGUF y respeta sus tokens de fin de turno. El mismo defecto estaba en `apps/agents/orchestrator.py`.
- **Inferencia:** El camino de *completion* cruda añade los tokens de fin de turno de Llama 3 al conjunto de parada, que llama.cpp no trata como EOS por sí solo. `finish_reason` se normaliza a los valores admitidos por el contrato.
- **Interfaz:** El cambio de tema en caliente dejaba colores obsoletos en los elementos con transición sobre valores resueltos vía `var()`. El coloreado de diffs se aplicaba a cualquier salida de herramienta y rompía el ajuste de línea.

## [1.0.0] - 2026-08-06

### Added
- **Core (Ciclos 1-3):** Inicialización del repositorio y monolito Django. Creación de documentos fundacionales, Roadmap y ADRs. Configuración de cuentas, autenticación y workspaces (`apps/projects`).
- **Chat & AI (Ciclos 4-5):** Motor de inferencia agnóstico (`apps/inference`) y modelo GGUF local. Interfaz de chat funcional y guardado de hilos conversacionales.
- **Agentes (Ciclo 6):** Arquitectura y bucle asíncrono ReAct (Thought, Action, Observation) en `apps/agents`. AI Task Worker en segundo plano.
- **Tools y Sandbox (Ciclos 7-8):** Registro dinámico de herramientas (`list_dir`, `view_file`, `replace_file_content`, `run_command`, herramientas de Git). Limitación restrictiva a un `workspace_id`.
- **Seguridad (Ciclo 9):** Defensas anti-path-traversal. Censura de secretos (`[REDACTED]`) antes de persistir logs. Registro de acciones mutantes en el módulo de auditoría (`apps/audit`).
- **Distribución (Ciclo 10-11):** Scripts de inicialización `setup` y `start` con verificación de dependencias y despliegue del AI Worker en simultáneo. Suite de pruebas con +14 casos cubiertos. Documentación pública compilada en `docs/index.md`.
