# Plan de implementación de KC-01-T01

Primera tarea de KronCode Foundation. Prioridad P0, 5 puntos. La dependencia `KC-00-T04` figura como terminada. Este plan se presenta para aprobación en modo asistido.

## Cambios

1. **Rutas del workspace.** Incorporar `CanonicalPathGuard` en `apps/projects/services.py` y utilizarlo para validar las raíces registradas y las rutas de exploración, búsqueda, lectura y edición. Resolver rutas con `Path.resolve()` y comprobar la pertenencia a la raíz canónica. Denegar destinos externos, ubicaciones del sistema y archivos sensibles, incluidos alias que apunten a ellos. Conservar `.env.example` como excepción prevista en el roadmap.
2. **Identidad y autorización.** Entregar el workspace desde la sesión del servidor, comprobar su propietario y quitar `workspace_id` de los parámetros disponibles al modelo. Aplicar el mismo control a la ejecución inicial y a la aprobación de pasos, incluyendo pasos ya guardados. Encolar `run_command` para aprobación explícita y validar los parámetros de nuevo al ejecutarlo.
3. **Subprocesos.** Usar argumentos estructurados, programas autorizados, entorno filtrado y `shell=False` en las seis invocaciones. Validar opciones y rutas de las operaciones de pruebas y Git. Usar `executable` y `args` en `run_command` y rechazar el formato de cadena libre. Tratar `cwd` como directorio de trabajo. La ejecución de pruebas del workspace requiere aprobación humana porque puede ejecutar código del proyecto.
4. **Edición de archivos.** Mantener la vista previa del diff y exigir una coincidencia única. Guardar mediante un temporal en el mismo directorio y reemplazo atómico. Revisar la ruta y el contenido antes de aplicar una edición aprobada para evitar sobrescribir cambios posteriores a la vista previa.

## Verificación y cierre

- Depurar la clase duplicada en `apps/tools/tests.py`. Cubrir rutas legítimas, enlaces y junctions temporales, archivos sensibles, validación del propietario, aprobación y guardado ante conflictos. Verificar con un subproceso simulado que argumentos inválidos se rechacen antes de cualquier ejecución y que las operaciones permitidas utilicen `argv`, `shell=False` y un entorno filtrado.
- Ejecutar `python manage.py test apps.projects apps.tools apps.agents`, la suite global y `rg -n 'shell=True' apps`. Registrar el resultado y las comprobaciones aplicables de calidad. Si una plataforma impide crear enlaces, indicar qué cobertura queda pendiente.
- Al implementar, sincronizar los estados de la fase y el backlog, la documentación técnica, `CHANGELOG.md` y `docs/generated/asset-catalog.json`. Presentar las evidencias antes de marcar la tarea como terminada.

# Plan de implementación de KC-01-T02

Segunda tarea de KronCode Foundation. Prioridad P0, 3 puntos. Requiere cerrar `KC-01-T01`. Este plan se presenta para aprobación en modo asistido.

1. **Unificar la ejecución y la auditoría.** Usar `ToolRegistry.execute_tool()` desde el orquestador y la aprobación de pasos, incluida la vista previa de ediciones. Reutilizar la validación Pydantic, el workspace autenticado, la aprobación del paso concreto y la huella de la vista previa. Registrar la herramienta, el usuario y el resultado de la operación, incluida una ejecución que falle, con descripciones que omitan los argumentos y las salidas crudas.
2. **Redactar antes de guardar.** Ampliar `redact_secrets()` para las claves OpenAI, Anthropic y Google, tokens de Hugging Face, bloques de claves privadas y credenciales de URL descritos en el roadmap. Redactar los resultados y el pensamiento almacenado del agente. Si una solicitud pendiente incluye argumentos con secretos detectados, rechazarla y pedir una propuesta que evite incluirlos. Conservar intacto el contenido de las operaciones válidas.
3. **Registrar sesiones.** Conectar las señales de login y logout desde `AuditConfig.ready()`. Reutilizar `AuditEvent` y registrar la IP de origen cuando sea válida y esté disponible en la petición.
4. **Mostrar la auditoría.** Añadir `/audit/` a la navegación con paginación y filtros de acción, usuario y fecha. Cada usuario autenticado verá sus eventos. El filtro por usuario estará disponible para superusuarios. Reutilizar los campos existentes de `AuditEvent` y el autoescape de las plantillas de Django.
5. **Verificar y documentar.** Cubrir la redacción, los eventos de sesión, la separación entre usuarios, los filtros, la paginación y el registro de lecturas, vistas previas y acciones aprobadas. Ejecutar `python manage.py test apps.audit apps.agents` y la suite global. Actualizar el Sprint 13.4, la documentación técnica, el backlog, el changelog y el catálogo.

# Plan de implementación de KC-01-T03

Tercera tarea de KronCode Foundation. Prioridad P0, 5 puntos. Su dependencia `KC-00-T04` está terminada y las bibliotecas están autorizadas en `ADR-0006`. El plan se presenta para aprobación en modo asistido.

1. **Empaquetar las bibliotecas.** Obtener los bundles oficiales para navegador de DOMPurify, marked y highlight.js. Fijar versiones verificadas y registrar su origen, licencias y hashes SHA-256 en `static/vendor/`. Cargar los tres scripts mediante Django `static`, antes de `chat.js`. El chat usará esos archivos locales en tiempo de ejecución.
2. **Sanear todo el renderizado del chat.** Compartir una ruta de renderizado entre historial, mensajes nuevos, fragmentos SSE y respuestas parciales. Procesar Markdown con marked y aplicar DOMPurify antes de insertar HTML. Sanear también la salida de highlight.js. Conservar el formato de texto, las tablas, las clases de resaltado y la copia de código. Si falta el sanitizador o falla el renderizado, mostrar el mensaje mediante `textContent`.
3. **Definir qué puede generar el contenido.** Permitir etiquetas y atributos necesarios para Markdown y resaltado. Bloquear contenido activo, estilos y atributos de eventos, esquemas de enlace peligrosos y elementos que carguen recursos remotos automáticamente. Mantener los enlaces web como navegación explícita del usuario. Distinguir las referencias que cargan recursos de identificadores como el namespace SVG y de los avisos de licencia.
4. **Verificar en Django y en un navegador.** Comprobar que el chat carga solo scripts locales y que los hashes coinciden con el manifiesto. Probar el historial y el streaming con un backend simulado, contenido permitido, contenido que deba descartarse y el respaldo de texto plano. Bloquear las solicitudes externas en el navegador y comprobar el renderizado, el resaltado y el copiado. Ejecutar la suite de Django y registrar evidencias.
5. **Sincronizar el roadmap.** Actualizar los sprints 17.3 y 17.4, el changelog, la arquitectura operativa y el catálogo. El servido local con `DEBUG=False` se especifica en `KC-01-T04` y la política CSP global en `KC-01-T05`.

# Plan de implementación de KC-01-T04

Cuarta tarea de KronCode Foundation. Prioridad P0, 5 puntos. `KC-00-T04` está terminada. Los ADR 0007 y 0008 respaldan la transición a Uvicorn, `platformdirs` y `httpx`. Este plan se presenta para aprobación en modo asistido.

1. **Actualizar Django y el arranque.** Adoptar Django 5.2 LTS, Uvicorn, `platformdirs` y `httpx`. Retirar Daphne y Channels tras verificar sus consumidores. Actualizar los scripts de arranque a Uvicorn en `127.0.0.1` y documentar los comandos de preparación del entorno.
2. **Mover los datos de ejecución a rutas de usuario.** Resolver la base de datos, los modelos y los logs con `platformdirs`. Respetar `KRONCODE_DATA_DIR` y las rutas de modelo configuradas. Dar al flujo de actualización una forma segura de adoptar la base existente mediante el respaldo de SQLite, conservando el archivo original y evitando sobrescribir una base de destino. Mantener aisladas las bases de prueba.
3. **Configurar SQLite y servir los estáticos locales.** Aplicar WAL a las bases persistentes, más `busy_timeout=5000`, `synchronous=NORMAL` y claves foráneas. Definir `STATIC_ROOT` y servir los archivos recopilados por `collectstatic` a través de ASGI con `DEBUG=False`. Limitar el servido al directorio de estáticos y comprobar rutas, tipos de contenido y peticiones GET/HEAD.
4. **Verificar y sincronizar.** Probar rutas y compatibilidad con datos anteriores, PRAGMAs, archivos estáticos y bloqueos de rutas inválidas. Arrancar Uvicorn con una base temporal y comprobar que una página y sus archivos CSS y JS responden con `DJANGO_DEBUG=False`. Ejecutar las suites y actualizar el backlog, el Sprint 17.2, la arquitectura, el changelog y el catálogo.
5. **Publicar el lote solicitado.** Incluir en el push directo a `origin/main` los cambios verificados de `KC-01-T01` a `KC-01-T04`. Conservar el autor principal y añadir `Co-authored-by: Codex <codex@openai.com>` en cada commit preparado. Verificar el tráiler, revisar el contenido preparado para Git y cotejar el SHA remoto después del push.
