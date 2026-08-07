# SPRINTS — Mejora continua de Blandskron AI

Este archivo es el backlog vivo del proyecto. Nace del rediseño completo de la
capa de presentación (Ciclo 12) y recoge **la lógica que el front necesita pero
que todavía no existe en el backend**.

## Por qué existe

El rediseño se hizo con una regla estricta: **la interfaz solo muestra datos
reales**. Nada de contadores decorativos, métricas inventadas ni estados
simulados. Cada vez que un componente de diseño no tenía un dato o un endpoint
real detrás, en lugar de rellenarlo con contenido falso se anotó aquí.

Por eso este documento es, en la práctica, el listado de todo lo que impide que
la interfaz cuente la verdad completa sobre el sistema.

## Cómo se usa

- Los ciclos continúan la numeración de [`docs/roadmap/roadmap.md`](docs/roadmap/roadmap.md),
  que termina en el Ciclo 11.
- Cada ítem indica **evidencia** (`archivo:línea`), **impacto en el front** y
  **criterio de aceptación**.
- Prioridad: `P0` bloquea el uso real del producto · `P1` la interfaz miente por
  omisión o queda incompleta · `P2` mejora.
- Al cerrar un ítem, márcalo `[x]` y refleja el cambio en `CHANGELOG.md` y en el
  catálogo (`docs/generated/asset-catalog.json`), según exige [`AGENTS.md`](AGENTS.md).

---

## Ciclo 12 — Rediseño de la interfaz

**Estado: completado.** Se deja registrado porque define el contrato visual que
los siguientes ciclos deben respetar.

- [x] Sistema de diseño con tokens en `static/css/base.css`: escala de
      superficies, bordes, texto, acento, semánticos, radios, tipografía,
      espaciado y movimiento.
- [x] Modo claro y oscuro reales, más un tercer estado `sistema` que sigue en
      vivo a `prefers-color-scheme`. Preferencia persistida y resuelta antes del
      primer pintado (sin destello de color).
- [x] Iconografía en SVG local (`templates/base/_icons.html`, trazados estilo
      Lucide, licencia ISC). Cero emojis y cero fuentes de iconos externas.
- [x] Shell de aplicación único: barra lateral colapsable y persistente en
      escritorio, panel deslizante con scrim en móvil, barra superior con
      contexto y acciones.
- [x] Superficie conversacional al nivel de un cliente de chat moderno:
      transcripción a medida de lectura, composer que crece, `Enter`/`Shift+Enter`,
      botón de detener durante el streaming, bloques de código con lenguaje y
      copiado, resaltado de sintaxis derivado de los tokens del tema.
- [x] Diálogos nativos (`<dialog>`) para crear conversación, registrar workspace,
      lanzar tarea del agente y confirmar acciones destructivas. Se eliminó todo
      `confirm()` del navegador.
- [x] Mensajes del framework de Django renderizados como toasts accesibles.
- [x] Estados vacíos con salida accionable en todas las colecciones.
- [x] Accesibilidad base: `aria-current`, `aria-pressed`, `aria-expanded`,
      etiquetas en todos los controles de icono, foco visible, `prefers-reduced-motion`.

### Defectos encontrados y corregidos durante el rediseño

- [x] Al cambiar de tema en caliente, los elementos con `transition` sobre
      propiedades resueltas vía `var()` conservaban el color anterior en motores
      Blink/WebKit. Se suprimen las transiciones durante el cambio
      (`data-theme-switching`).
- [x] El coloreado de diffs se aplicaba a cualquier salida de herramienta y
      rompía el ajuste de línea del texto plano. Ahora solo se colorea lo que es
      un diff unificado real.
- [x] La barra lateral colapsada dejaba una línea de 1px residual del borde.

---

## Ciclo 13 — Cerrar el motor de inferencia con la interfaz

Cuatro apps tienen modelo y migración pero **ninguna capa de presentación**. El
front no puede mostrar qué modelo está cargado, ni el estado del backend, ni el
histórico de trabajos.

### Sprint 13.1 — Registro de modelos conectado · P0

- [ ] `apps/models_registry` no tiene `urls.py`, sus vistas son el stub de Django
      (`apps/models_registry/views.py`) y la app no está incluida en
      `config/urls.py`. El modelo `LocalModel` (nombre, ruta, tamaño,
      parámetros, cuantización, activo) nunca se lee ni se escribe.
      **Evidencia:** `apps/models_registry/models.py`, `config/urls.py`.
- [ ] El chat carga el modelo desde `settings.LLM_MODEL_PATH`
      (`apps/chat/views.py:64`, `config/settings.py:17`), ignorando el registro.
      En `models/` hay dos ficheros GGUF que la aplicación no sabe que existen.
- [ ] **Impacto en el front:** no hay selector de modelo, ni ficha del modelo en
      uso, ni forma de mostrar tamaño/cuantización. El panel no puede responder
      "¿con qué estoy hablando?".
- [ ] **Criterio de aceptación:** vista de listado y detalle de `LocalModel`;
      comando o acción para escanear `models/` y poblar el registro con datos
      reales del disco; selector de modelo activo por conversación o global; el
      chat resuelve el modelo desde el registro y no desde una variable de entorno.

### Sprint 13.2 — Salud real del backend de inferencia · P0

- [ ] `/api/core/health/` solo devuelve CPU y RAM del host vía `psutil`
      (`apps/core/views.py:10`). No expone el estado del backend de inferencia.
- [ ] `InferenceBackend.health()` ya devuelve un `HealthResult` con
      `status`, `model_name`, `memory_usage_mb` y `error_message`
      (`apps/inference/backends/base.py`, `.../llamacpp.py`, `.../mock.py`), pero
      **ninguna vista lo publica**. `apps/inference/views.py` es el stub.
- [ ] **Impacto en el front:** la tarjeta "Estado del sistema" del panel muestra
      CPU, RAM y servicio porque son los únicos datos reales disponibles. No
      puede decir si el modelo está cargado, cuál es, ni cuánta memoria ocupa.
- [ ] **Criterio de aceptación:** el endpoint de salud incluye el backend activo,
      el resultado de `health()` y la ruta del modelo cargado; la tarjeta del
      panel lo consume sin cambios de diseño (ya está preparada para más filas).

### Sprint 13.3 — Cola de trabajos visible · P1

- [ ] `apps/runtime.InferenceJob` (estado, prompt, resultado, error,
      `started_at`, `completed_at`) y el comando `run_ai_worker` existen, pero la
      app no tiene vistas ni rutas, y el camino web del chat no crea trabajos:
      `chat_stream` genera de forma sincrónica dentro de la petición.
      **Evidencia:** `apps/runtime/models.py`,
      `apps/runtime/management/commands/run_ai_worker.py`, `apps/chat/views.py`.
- [ ] **Impacto en el front:** no existe pantalla de trabajos, ni tiempos de
      ejecución, ni errores históricos de generación.
- [ ] **Criterio de aceptación:** listado de trabajos con estado, duración real y
      error; el chat y el agente registran su trabajo en `InferenceJob`.

### Sprint 13.4 — Auditoría consultable · P1

- [ ] `AuditEvent` se escribe solo desde `ToolRegistry.execute_tool`
      (`apps/tools/registry.py`) y solo para herramientas mutantes. `apps/audit`
      no tiene vistas ni rutas: el registro únicamente se ve por `/admin`.
- [ ] `ACTION_CHOICES` declara `login` y `logout` pero nada los emite: no hay
      receptores de las señales de autenticación de Django.
      **Evidencia:** `apps/audit/models.py`.
- [ ] **Impacto en el front:** no hay pantalla de auditoría, aunque el producto se
      define como auditable en `docs/index.md`.
- [ ] **Criterio de aceptación:** vista de auditoría paginada y filtrable por
      acción, usuario y fecha; receptores para `user_logged_in`/`user_logged_out`.

---

## Ciclo 14 — Completar la experiencia conversacional

### Sprint 14.0 — Formato de prompt y parada de la generación · P0 · RESUELTO

**Síntoma reportado:** el usuario escribe `hola` y el modelo responde con el
saludo correcto y **luego sigue escribiendo**: inventa turnos completos de
`Usuario:` / `Asistente:`, repite literalmente `Instrucciones: Eres un asistente
útil. Responde en español.` y fabrica diálogos de ejemplo sobre el clima de
Madrid o cuánto es 2+2, hasta agotar el límite de tokens.

**Causa raíz — son dos defectos encadenados, ninguno de diseño:**

1. **El prompt no usa la plantilla del modelo.** `chat_stream` arma a mano un
   transcript en texto plano (`apps/chat/views.py:70-78`):
   `"Instrucciones: ...\n\nUsuario: ...\n\nAsistente:"`. Pero el modelo
   configurado es `Meta-Llama-3-8B-Instruct`
   (`.env`, `LLM_MODEL_PATH`), un modelo *instruct* que espera su propio formato
   con tokens especiales. El GGUF **ya trae la plantilla embebida** en
   `tokenizer.chat_template`:
   `<|start_header_id|>{role}<|end_header_id|>\n\n{content}<|eot_id|>`.
   Al alimentarlo con un formato que nunca vio en entrenamiento, el modelo deja
   de comportarse como asistente y pasa a **completar el patrón de texto**: ve un
   guion de conversación y sigue escribiéndolo. Eso es exactamente lo que se
   observa.
2. **Nada detiene la generación.** `GenerationRequest.stop_sequences` es
   `default_factory=list` (`apps/inference/contracts.py:8`) y **ningún llamador
   la rellena**: ni `chat_stream` (`apps/chat/views.py:84`) ni el orquestador
   (`apps/agents/orchestrator.py`). El backend pasa esa lista vacía tal cual a
   llama.cpp (`apps/inference/backends/llamacpp.py:61` y `:81`), así que no hay
   ninguna cadena de corte. Y como se usa la API de *completion* cruda
   (`self.llm(prompt, ...)`) en lugar de `create_chat_completion`, llama.cpp
   vigila `eos_token_id = 128001` (`<|end_of_text|>`) cuando el token que de
   verdad cierra un turno de Llama 3 es `<|eot_id|>` (128009). Resultado: la
   generación solo termina al llegar a `max_tokens = 1024`.

**Verificado:** `llama_cpp` 0.3.34 instalado, `Llama.create_chat_completion`
disponible, plantilla de chat presente en el GGUF, `eos_token_id = 128001`.

**Impacto en el front:** ninguno que el diseño pueda arreglar. La interfaz
renderiza fielmente lo que llega por SSE; el problema es que llega basura. El
botón de detener solo aborta en el navegador (ver Sprint 14.3), así que el
usuario no puede cortarlo del lado del servidor.

**Arreglo aplicado:**

- [x] `InferenceBackend` gana un camino conversacional: `chat()` y
      `chat_stream()` reciben turnos con rol (`ChatRequest` / `ChatTurn` en
      `apps/inference/contracts.py`) en lugar de una cadena ya formateada.
- [x] `LlamaCppBackend` los implementa con `create_chat_completion`, de modo que
      llama-cpp-python aplica la plantilla embebida en el GGUF y añade los tokens
      de fin de turno del modelo al conjunto de parada.
- [x] `chat_stream` de la vista deja de concatenar `"Usuario:"` / `"Asistente:"`:
      pasa el `system_prompt` del hilo como turno `system` y el historial como
      turnos `user` / `assistant`.
- [x] El camino de *completion* cruda añade `RAW_COMPLETION_STOPS`
      (`<|eot_id|>`, `<|end_of_text|>`, `<|start_header_id|>`) a las paradas que
      pida el llamador, y `finish_reason` se normaliza a los valores que admite
      `GenerationResult`.
- [x] `apps/agents/orchestrator.py` migrado al camino conversacional: rol y
      catálogo de herramientas como turno `system`, tarea e historial como turno
      `user`.
- [x] `MockBackend` implementa el nuevo contrato de forma coherente.
- [x] Regresión cubierta en `apps/chat/tests.py`: turnos con rol, orden
      cronológico del historial, `system_prompt` como turno de sistema, ausencia
      de marcadores de turno en la respuesta guardada, y unión de paradas sin
      duplicados.

**Verificado contra el modelo real** (`Meta-Llama-3-8B-Instruct-Q4_K_M.gguf`,
llamacpp, CPU):

| Caso | Antes | Después |
|---|---|---|
| `hola` | saludo + turnos inventados hasta `max_tokens` | `Hola! ¿En qué puedo ayudarte hoy?` — 33 caracteres, una línea |
| `finish_reason` | `length` (agotaba el presupuesto) | `stop` (el modelo cierra su turno) |
| Multiturno | — | recuerda el historial y responde `Tú te llamas Ana.` con uso 59+7=66 tokens |
| Fugas de `Usuario:` / `Instrucciones:` / `<\|eot_id\|>` | sí | ninguna |

### Sprint 14.1 — Herramientas dentro del chat · P0

- [ ] El panel muestra 9 herramientas reales leídas del registro en ejecución,
      pero **el chat no puede usar ninguna**: `chat_stream` construye un prompt
      de texto plano sin inyectar esquemas ni parsear llamadas a herramientas
      (`apps/chat/views.py`). Solo el orquestador del agente las usa
      (`apps/agents/orchestrator.py`).
- [ ] **Impacto en el front:** la interfaz de chat no tiene nada real que
      renderizar sobre uso de herramientas: ni chips de invocación, ni resultados
      plegables, ni pasos intermedios.
- [ ] **Criterio de aceptación:** el chat inyecta `get_all_schemas()`, detecta
      llamadas, las ejecuta con `execute_tool` (que ya audita y censura secretos)
      y emite eventos SSE diferenciados; el front renderiza cada invocación como
      un paso con su resultado.

### Sprint 14.2 — Metadatos de generación · P1

- [ ] `ChatMessage` solo guarda `role`, `content` y `created_at`
      (`apps/chat/models.py`). No hay tokens de entrada/salida, modelo usado,
      duración, ni `finish_reason`.
- [ ] `chat()` ya devuelve `prompt_tokens`, `completion_tokens`, `total_tokens` y
      `finish_reason` reales (verificado: 59+7=66 en una conversación de cuatro
      turnos), pero `chat_stream()` solo emite texto y descarta las métricas
      (`apps/inference/backends/llamacpp.py`). El chat usa el camino de streaming,
      así que hoy no llegan a la vista.
- [ ] **Impacto en el front:** no se puede mostrar consumo, velocidad, coste de
      contexto ni por qué se cortó una respuesta.
- [ ] **Criterio de aceptación:** campos nuevos en `ChatMessage`; el stream emite
      un evento final con las métricas; el pie de cada respuesta las muestra.

### Sprint 14.3 — Control real de la generación · P1

- [ ] El botón de detener del composer aborta solo la petición del navegador
      (`AbortController` en `static/js/chat.js`). No existe endpoint de
      cancelación y, como `ChatMessage.objects.create` para el asistente ocurre
      **después** del bucle de tokens (`apps/chat/views.py`), al abortar se pierde
      la respuesta parcial. Hoy la interfaz lo dice de forma explícita en lugar de
      fingir que se guardó.
- [ ] Errores a mitad de stream: si el backend falla una vez empezado el envío,
      no se emite ningún frame `data: {"error": ...}`. El front ya sabe
      interpretar ese campo; el servidor nunca lo manda.
- [ ] **Criterio de aceptación:** endpoint de cancelación que persiste lo generado
      con `finish_reason='cancelled'`; el generador captura excepciones y las
      emite como evento `error`.

### Sprint 14.4 — Gestión de conversaciones · P1

- [ ] No hay renombrar hilo, ni editar `system_prompt` después de crearlo (solo
      se acepta en `create_thread`), ni regenerar respuesta, ni editar y reenviar,
      ni borrar un mensaje concreto. **Evidencia:** `apps/chat/urls.py`,
      `apps/chat/views.py`.
- [ ] `delete_thread` siempre redirige a `profile` (`apps/chat/views.py:28`),
      incluso al borrar desde el listado de conversaciones o desde otro hilo.
- [ ] **Impacto en el front:** la barra superior de la conversación no puede
      ofrecer renombrar ni ajustar instrucciones; el menú por mensaje se queda en
      "copiar".
- [ ] **Criterio de aceptación:** endpoints para renombrar, actualizar
      `system_prompt`, regenerar y borrar mensaje; el borrado respeta el origen
      de la petición.

### Sprint 14.5 — Ventana de contexto honesta · P2

- [ ] El historial está fijado a los últimos 10 mensajes sin contar tokens
      (`apps/chat/views.py:69`), pese a que el roadmap declara el Sprint 3.2
      ("gestión de ventana de contexto") como parte de la v1.0.
- [ ] `count_tokens()` existe en el contrato del backend pero no se usa en el chat.
- [ ] `load()` fija `n_ctx = 2048` por defecto
      (`apps/inference/backends/llamacpp.py`), cuando Llama 3 se entrenó con 8192.
      Con diez mensajes de historial y un `system_prompt` largo se puede desbordar
      el contexto y `create_chat_completion` lanzará excepción a mitad del stream
      (ver Sprint 14.3, que aún no convierte esa excepción en un evento `error`).
- [ ] **Criterio de aceptación:** el prompt se recorta por presupuesto de tokens
      real y el front recibe el dato para avisar de que hay historial fuera de
      contexto.

### Sprint 14.6 — Adjuntos e indexación · P2

- [ ] Sprint 3.3 del roadmap ("Adjuntos e indexación simple de documentos") no
      está implementado: no hay modelo, ni almacenamiento, ni endpoint. El
      composer no expone adjuntar archivos porque no habría dónde enviarlos.

---

## Ciclo 15 — Agente de código supervisable

### Sprint 15.1 — Ejecución fuera de la petición HTTP · P0

- [ ] El orquestador corre de forma sincrónica dentro de la vista:
      `session_create` y `session_approve` llaman a `orchestrator.run_step()`
      (`apps/agents/views.py`). Cada iteración bloquea la respuesta.
- [ ] **Impacto en el front:** la pantalla de sesión no puede mostrar progreso en
      vivo; hay que exponer un botón manual de "ejecutar siguiente iteración",
      que es lo que la interfaz describe hoy con exactitud.
- [ ] El worker de `apps/runtime` existe pero no está conectado a las sesiones de
      agente.
- [ ] **Criterio de aceptación:** las iteraciones se encolan y las ejecuta el
      worker; la vista de sesión refleja el avance sin recargas manuales.

### Sprint 15.2 — Cancelar y rechazar · P1

- [ ] `AgentSession.STATUS_CHOICES` incluye `cancelled` (`apps/agents/models.py:6`)
      pero **ninguna vista puede asignarlo**: no hay endpoint de cancelación.
- [ ] `session_approve` aprueba de golpe todos los pasos pendientes
      (`apps/agents/views.py:40`). No existe aprobación por paso ni ruta de
      rechazo.
- [ ] **Impacto en el front:** la sesión solo puede ofrecer "aprobar y continuar";
      no hay botón de cancelar ni de descartar un paso, porque no habría a dónde
      enviarlos.
- [ ] **Criterio de aceptación:** endpoints de cancelar sesión, aprobar paso y
      rechazar paso; la línea de tiempo ofrece las tres acciones.

### Sprint 15.3 — Etiquetas y orden desde el modelo · P2

- [ ] Las etiquetas de estado del modelo están en inglés
      (`apps/agents/models.py:6-11`) mientras la interfaz es en español. La
      traducción vive hoy en `templates/agents/_status_badge.html`, que es el
      lugar equivocado.
- [ ] `AgentSession` no define `Meta.ordering`, así que
      `AgentSession.objects.filter(user=...)` devuelve un orden indefinido y sin
      paginar (`apps/agents/views.py`).
- [ ] `AgentStep` no guarda duración, tokens ni un campo de error diferenciado, por
      lo que la línea de tiempo no puede separar un fallo de un pensamiento.
- [ ] **Criterio de aceptación:** `choices` con `gettext_lazy`, `Meta.ordering`
      explícito, paginación, y campos de coste/error en `AgentStep`; el include de
      traducción del front desaparece.

---

## Ciclo 16 — Explorador de proyectos completo

### Sprint 16.1 — Ver el contenido de un archivo · P0

- [ ] `WorkspaceService` implementa `get_tree` y `search_text` pero **no hay
      lectura de archivos por vista** (`apps/projects/services.py`,
      `apps/projects/views.py`). La capa de herramientas sí la tiene, con control
      de path traversal incluido (`apps/tools/builtins.py`, `read_file`).
- [ ] **Impacto en el front:** en el explorador las carpetas navegan y los
      archivos se muestran inertes. El panel derecho está dedicado a búsqueda
      porque no existe visor.
- [ ] **Criterio de aceptación:** vista de lectura con validación
      `is_safe_path`, límite de tamaño y detección de binarios; el explorador abre
      archivos en el panel derecho con resaltado de sintaxis (el CSS de código ya
      está listo).

### Sprint 16.2 — Búsqueda que informa de sus límites · P1

- [ ] `search_text` trunca en silencio a 5 coincidencias por archivo y 50 en total
      (`apps/projects/services.py:74` y `:81`) y no devuelve si hubo truncamiento.
      La interfaz enuncia los topes como texto fijo porque no tiene el dato.
- [ ] Las carpetas ignoradas están escritas a mano en dos sitios
      (`apps/projects/services.py:34` y `:59`) aunque `pathspec` ya es una
      dependencia declarada en `requirements.txt` y permitiría respetar
      `.gitignore`.
- [ ] **Criterio de aceptación:** el servicio devuelve `truncated`, `total` y
      `scanned_files`; el filtrado usa `pathspec` con `.gitignore` real.

### Sprint 16.3 — Formularios con estado · P1

- [ ] `project_list` procesa el POST de creación y, si falla la validación,
      re-renderiza el listado perdiendo los valores enviados
      (`apps/projects/views.py`). No hay clase `Form`.
- [ ] **Impacto en el front:** el diálogo de registro no puede reabrirse con los
      datos del usuario ni marcar el campo concreto que falló.
- [ ] **Criterio de aceptación:** `WorkspaceForm` con `full_clean` delegado; en
      error, el diálogo reabre con los valores y los errores por campo.

### Sprint 16.4 — Índice del repositorio · P2

- [ ] Sprint 4.3 del roadmap ("Índice inteligente del repositorio, RAG básico")
      no está implementado.

---

## Ciclo 17 — Plataforma y despliegue

### Sprint 17.1 — Idioma y zona horaria · P0

- [ ] `LANGUAGE_CODE = 'en-us'` y `TIME_ZONE = 'UTC'`
      (`config/settings.py:97-98`) con toda la interfaz en español. Consecuencia
      **visible**: los formularios de autenticación de Django renderizan
      etiquetas y textos de ayuda en inglés (`/accounts/register/` muestra
      "Username", "Password confirmation" y su ayuda completa en inglés), y todas
      las fechas se muestran en UTC.
- [ ] No se aplicó desde el front porque es configuración, no diseño.
- [ ] **Criterio de aceptación:** `LANGUAGE_CODE = 'es'`, zona horaria local, y
      revisión de todas las fechas visibles.

### Sprint 17.2 — Estáticos en producción · P0

- [ ] No hay `STATIC_ROOT` ni WhiteNoise (`config/settings.py`). Con
      `DJANGO_DEBUG=False` el CSS y el JS nuevos devolverán 404 y la aplicación se
      verá sin estilos.
- [ ] **Criterio de aceptación:** `STATIC_ROOT` definido, `collectstatic` en los
      scripts de arranque y servido por WhiteNoise o por el proceso que
      corresponda.

### Sprint 17.3 — Dependencias del front en local · P1

- [ ] `marked` y `highlight.js` se cargan desde CDN
      (`templates/chat/room.html`), lo que contradice la promesa de producto
      "local, sin conexión obligatoria" de `README.md` y `AGENTS.md`. El front ya
      degrada a texto plano si no cargan, pero el chat pierde formato.
- [ ] **Criterio de aceptación:** ambas librerías vendorizadas en
      `static/vendor/`, con su licencia junto al archivo.

### Sprint 17.4 — Saneamiento del Markdown del modelo · P0 (seguridad)

- [ ] El Markdown de los mensajes se convierte con `marked` y se inyecta con
      `innerHTML` sin sanear (`static/js/chat.js`). Un modelo que emita
      `<img onerror=...>` ejecuta script en la sesión del usuario. Aplica tanto al
      contenido del modelo como al del propio usuario.
- [ ] No se resolvió en el Ciclo 12 porque exige introducir una dependencia, lo
      que según `AGENTS.md` requiere un ADR.
- [ ] **Criterio de aceptación:** ADR de la decisión, sanitizador vendorizado
      (DOMPurify o equivalente) aplicado a toda salida de Markdown, y test que
      compruebe que un payload conocido no ejecuta.

### Sprint 17.5 — Ajustes de cuenta · P1

- [ ] `UserPreferences.theme` existe con migración (`apps/accounts/models.py`,
      `apps/accounts/migrations/0001_initial.py`) pero **nunca se lee ni se
      escribe**. El tema vive solo en `localStorage`, así que no acompaña al
      usuario entre navegadores. Además el modelo solo admite `light`/`dark`,
      mientras la interfaz ofrece un tercer estado `system`.
- [ ] No hay pantalla de ajustes ni cambio de contraseña: `PasswordChangeView` no
      está enrutada (`apps/accounts/urls.py`).
- [ ] **Criterio de aceptación:** `system` añadido a las opciones del modelo;
      endpoint que persiste la preferencia y la sirve al render inicial; pantalla
      de ajustes con cambio de contraseña.

### Sprint 17.6 — Endpoint de salud protegido · P1

- [ ] `health_check` es público, sin `login_required`, y expone CPU y RAM del
      equipo (`apps/core/views.py`).
- [ ] **Criterio de aceptación:** requiere sesión, o separa un endpoint público
      mínimo de uno autenticado con métricas.

### Sprint 17.7 — Páginas de error con la identidad del producto · P2

- [ ] No existen `templates/404.html` ni `templates/500.html`, así que con
      `DEBUG=False` el usuario recibe las páginas por defecto de Django, sin
      estilos ni navegación.
- [ ] **Criterio de aceptación:** ambas plantillas extienden el shell y ofrecen
      una salida clara.

### Sprint 17.8 — Identidad de la aplicación en el navegador · P2

- [ ] No hay favicon, `manifest.webmanifest` ni `meta[name=theme-color]` por
      esquema de color.
- [ ] **Criterio de aceptación:** icono propio en SVG, manifest mínimo y
      `theme-color` para claro y oscuro.

### Sprint 17.9 — Retroalimentación de autenticación · P2

- [ ] El registro emite un mensaje de éxito que ya se muestra como toast, pero el
      inicio y el cierre de sesión no producen ninguna confirmación
      (`apps/accounts/urls.py` usa las vistas de Django sin mensajes).
- [ ] **Criterio de aceptación:** mensajes en inicio y cierre de sesión.

### Sprint 17.10 — Catálogo generado visible · P2

- [ ] `docs/generated/asset-catalog.json` se mantiene por obligación de
      `AGENTS.md` pero nada en la interfaz lo consume, mientras que el panel sí
      lee el registro de herramientas en vivo. Conviene decidir si el catálogo es
      la fuente de verdad para documentación o si se genera desde el registro.

---

## Resumen de superficie no conectada

| Módulo | Modelo | Vistas | Rutas | Presencia en el front |
|---|---|---|---|---|
| `apps/chat` | sí | sí | sí | completa |
| `apps/projects` | sí | sí | sí | completa, sin visor de archivos |
| `apps/agents` | sí | sí | sí | completa, sin cancelar/rechazar |
| `apps/accounts` | `UserPreferences` sin uso | parcial | parcial | sin ajustes de cuenta |
| `apps/tools` | — | stub | no | solo catálogo de lectura |
| `apps/inference` | — | stub | no | ninguna |
| `apps/models_registry` | `LocalModel` sin uso | stub | no | ninguna |
| `apps/runtime` | `InferenceJob` sin uso | stub | no | ninguna |
| `apps/audit` | `AuditEvent` solo escritura | stub | no | ninguna |
