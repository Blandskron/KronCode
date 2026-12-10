# Etapa 6 — Context Intelligence

> **Estado de la Etapa:** `Por hacer` (`31 SP` · 6 tareas · Hito objetivo: `v0.6.0-beta.1`)
> **Objetivo de la Etapa:** Construir el **Context Engine** híbrido e incremental de KronCode (`ADR-0009`) para que los agentes comprendan arquitecturas, símbolos, endpoints y dependencias de proyectos complejos sin enviar repositorios enteros al modelo, combinando `pathspec` + `Privacy Guard`, **Tree-sitter** AST, SQLite **FTS5**, **`sqlite-vec`**, *file watchers* (`watchdog`) y un ensamblador exacto por presupuesto de tokens con **Context & Privacy Inspector** visible.

---

## Épica E6.1 — Perfilado de Repositorios e Indexación Incremental Léxica + Sintáctica
### Historia Técnica H6.1 — Analizador de Proyecto, FTS5 con File Watchers y Árboles AST Tree-sitter

#### `KC-06-T01` — Analizador de workspace: detección de lenguajes/frameworks/convenciones, `pathspec` (`.gitignore`/`.kronignore`) y `Privacy Guard`
- **Identificador único:** `KC-06-T01`
- **Título:** Analizador de workspace: detección de lenguajes/frameworks/convenciones, `pathspec` (`.gitignore`/`.kronignore`) y `Privacy Guard`
- **Descripción:** Crear el paquete `apps/projects/context_engine/` comenzando por `scanner.py` y `project_analyzer.py`: filtrado multicapa con `pathspec` sobre `.gitignore` (raíz y anidados) + `.kronignore` + filtro inmutable `PrivacyGuard` (excluyendo `.env*`, llaves privadas, certificados, bases SQLite, secretos por patrón de alta entropía), junto con el detector determinista de lenguajes, frameworks (Django, FastAPI, Flask, React/Vite, Vue, Next, Rust, Go, etc.), gestor de dependencias, test runner, linters y archivos de instrucciones presentes.
- **Objetivo:** Dotar a KronCode de comprensión instantánea del stack y garantías estrictas de exclusión de archivos sensibles antes de indexar un solo byte.
- **Justificación técnica:** Cumple los requisitos de perfilado y protección de secretos de las Secciones 11 y 18.
- **Estado inicial:** `Por hacer`
- **Dependencias:** `KC-05-T02`.
- **Archivos o componentes afectados:** `apps/projects/context_engine/__init__.py`, `apps/projects/context_engine/scanner.py`, `apps/projects/context_engine/project_analyzer.py`, `apps/projects/tests/test_context_scanner.py`.
- **Cambios requeridos:** Evaluador jerárquico `pathspec.PathSpec`, reglas `PrivacyGuard` auditables y ficha `WorkspaceProfile` JSON persistida en `Workspace`.
- **Riesgos:** Repositorios monorepo con múltiples `.gitignore` en subcarpetas (componer especificaciones relativas por subdirectorio).
- **Consideraciones de seguridad:** `PrivacyGuard` actúa por encima de `.gitignore`: aunque un usuario olvidara poner `.env` o `id_rsa` en su `.gitignore`, `PrivacyGuard` **jamás** permite que ingrese al índice automático ni al contexto del LLM.
- **Criterios de aceptación:** Identifica con precisión el stack de proyectos Python/Django, JS/TS y mixtos; excluye 100 % de patrones `.gitignore`, `.kronignore` y secretos `.env`/`*.pem`/`sk-*` incluso si están trackeados en disco.
- **Pruebas requeridas:** Tests unitarios sobre repositorios fixture con `.gitignore` anidados y secretos señuelo (*canary secrets*).
- **Evidencias esperadas:** `pytest apps/projects/tests/test_context_scanner.py` con `0` fugas de canarios.
- **Definition of Done:** Cumple `RF-CTX-02`, `RNF-PRI-01` y `DoD-01` a `DoD-10`.
- **Prioridad:** `P0`
- **Story Points:** `5` (`L`)
- **Skills requeridas:** `AI Engineer`, `Cybersecurity Engineer`, `Python/Django Engineer`.

#### `KC-06-T02` — Base de índice SQLite dedicada en `user_cache_dir` con motor incremental `SHA-256`/`mtime`, `watchdog` y búsqueda léxica `FTS5`
- **Identificador único:** `KC-06-T02`
- **Título:** Base de índice SQLite dedicada en `user_cache_dir` con motor incremental `SHA-256`/`mtime`, `watchdog` y búsqueda léxica `FTS5`
- **Descripción:** Implementar `apps/projects/context_engine/index_store.py` y `watcher.py`: crea por cada workspace una base SQLite dedicada en `user_cache_dir/indexes/<ws_uuid>.sqlite3` (modo WAL) con tablas `indexed_files(rel_path, mtime_ns, size, sha256)` y tabla virtual **`FTS5`** con ranking BM25 tokenizado para código (`unicode61 tokenchars '_.'`); implementa actualización diferencial (solo procesa archivos nuevos/modificados y purga borrados) conectada a un observador `watchdog` con *debounce* de 400 ms para cambios externos.
- **Objetivo:** Lograr indexación léxica instantánea y actualizaciones incrementales en < 300 ms sin bloquear la base de datos principal de KronCode.
- **Justificación técnica:** Separar el índice en `user_cache_dir` evita contención con `kroncode.sqlite3` (`RSK-05`) y evita ensuciar la carpeta del repositorio del usuario.
- **Estado inicial:** `Por hacer`
- **Dependencias:** `KC-06-T01`.
- **Archivos o componentes afectados:** `apps/projects/context_engine/index_store.py`, `apps/projects/context_engine/watcher.py`, `requirements.txt` (`watchdog`), `apps/projects/tests/test_incremental_fts.py`.
- **Cambios requeridos:** Motor delta `sync_workspace_index()`, consultas BM25 `FTS5` con snippets contextuales y ciclo de vida del `Observer` de `watchdog` integrado al `Runtime Manager` (cerrando descriptores al cambiar de workspace para no bloquear carpetas en Windows).
- **Riesgos:** Tormenta de eventos de `watchdog` durante un `git checkout` o `npm install` externo (mitigado filtrando carpetas ignoradas antes de encolar y aplicando *batching debounce*).
- **Consideraciones de seguridad:** Almacenar el índice en `user_cache_dir` con permisos del usuario local y respetar estrictamente `PrivacyGuard`.
- **Criterios de aceptación:** En un proyecto de 1.000 archivos, una segunda sincronización sin cambios tarda < 150 ms (0 archivos reprocesados); editar 1 archivo externo dispara `watchdog` y actualiza solo ese registro en `FTS5` en < 500 ms.
- **Pruebas requeridas:** Tests de sincronización inicial, modificación incremental de 1 archivo, eliminación, evento `watchdog` real y benchmark de tiempo.
- **Evidencias esperadas:** `pytest apps/projects/tests/test_incremental_fts.py` en verde.
- **Definition of Done:** Cumple `RF-CTX-03`, `ADR-0009` y `DoD-01` a `DoD-10`.
- **Prioridad:** `P0`
- **Story Points:** `5` (`L`)
- **Skills requeridas:** `Python/Django Engineer`, `AI Engineer`.

#### `KC-06-T03` — Indexador sintáctico AST con Tree-sitter (`tree-sitter-language-pack`), extracción de símbolos, endpoints y grafo de dependencias
- **Identificador único:** `KC-06-T03`
- **Título:** Indexador sintáctico AST con Tree-sitter (`tree-sitter-language-pack`), extracción de símbolos, endpoints y grafo de dependencias
- **Descripción:** Implementar `apps/projects/context_engine/ast_indexer.py` y `dependency_graph.py` usando `tree-sitter` + `tree-sitter-language-pack`: parsea incrementalmente archivos de código (Python, JavaScript, TypeScript, HTML, CSS, JSON, Rust, Go, Java, C/C++, SQL, etc.) extrayendo símbolos (`class`, `function`, `method`, firmas, líneas inicio/fin, docstrings), rutas/endpoints web (ej. `urlpatterns` Django, decoradores `@app.get`, llamadas `fetch('/api/...')` conectando frontend↔backend) y construye el grafo dirigido de importaciones/referencias entre módulos, además de generar chunks sintácticos completos sin cortar funciones a la mitad.
- **Objetivo:** Comprender la estructura semántica y arquitectónica real del código fuente.
- **Justificación técnica:** Cortar código por número fijo de caracteres destruye el contexto lógico de clases y funciones; Tree-sitter ofrece parsing tolerante a errores de sintaxis en milisegundos con wheels precompilados (`ADR-0009`).
- **Estado inicial:** `Por hacer`
- **Dependencias:** `KC-06-T01` (paralelizable con `KC-06-T02`).
- **Archivos o componentes afectados:** `apps/projects/context_engine/ast_indexer.py`, `apps/projects/context_engine/dependency_graph.py`, `requirements.txt` (`tree-sitter`, `tree-sitter-language-pack`), `apps/projects/tests/test_ast_indexer.py`.
- **Cambios requeridos:** Extractores AST multi-lenguaje, tablas `code_symbols`, `module_edges` y `ast_chunks` en la BD de índice del workspace, y resolvedor de relaciones backend↔frontend (ej. vistas Django ↔ templates/JS).
- **Riesgos:** Archivos minificados gigantes (ej. `bundle.min.js` de una sola línea de 2 MB) que ralenticen el parser (omitir archivos minificados o con líneas > 10.000 caracteres del índice AST).
- **Consideraciones de seguridad:** Tree-sitter opera sobre bytes en memoria de solo lectura sin evaluar ni importar jamás módulos Python del repositorio analizado (evita ejecución accidental de código al indexar).
- **Criterios de aceptación:** Extrae clases, funciones, firmas, líneas exactas, imports y endpoints Django/JS sobre el propio repositorio de KronCode y proyectos fixture políglotas, construyendo el grafo de vecinos de cualquier archivo dado.
- **Pruebas requeridas:** Tests unitarios sobre código Python, JS, HTML/Django Templates y archivos con errores de sintaxis a medio escribir.
- **Evidencias esperadas:** `pytest apps/projects/tests/test_ast_indexer.py` en verde.
- **Definition of Done:** Cumple `RF-CTX-03`, `ADR-0009` y `DoD-01` a `DoD-10`.
- **Prioridad:** `P0`
- **Story Points:** `8` (`XL`)
- **Skills requeridas:** `AI Engineer`, `Agentic AI Architect`, `Python/Django Engineer`.

---

## Épica E6.2 — Repo-Map, RAG Vectorial Local y Ensamblador Inteligente de Contexto
### Historia Técnica H6.2 — Búsqueda Híbrida `sqlite-vec`, Presupuesto de Tokens e Inspector de Privacidad

#### `KC-06-T04` — Generador de *Repo-Map* estructural compacto y resúmenes incrementales para modelos con contexto limitado
- **Identificador único:** `KC-06-T04`
- **Título:** Generador de *Repo-Map* estructural compacto y resúmenes incrementales para modelos con contexto limitado
- **Descripción:** Implementar `apps/projects/context_engine/repomap.py`: algoritmo que puntúa la centralidad de archivos/símbolos en el grafo de dependencias (ponderando cercanía a los archivos abiertos o mencionados en la consulta) y renderiza un mapa jerárquico ultracompacto de rutas + firmas de clases/métodos/endpoints ajustado dinámicamente a un presupuesto objetivo (ej. `1.024` o `2.048` tokens), junto con compresión/resumen incremental de turnos antiguos de conversación.
- **Objetivo:** Permitir que incluso un modelo GGUF local con `n_ctx = 8192` comprenda el mapa completo de un proyecto de cientos de archivos sin alucinar módulos inexistentes.
- **Justificación técnica:** Inspirado en las mejores prácticas verificadas en el benchmark (Aider Repo-Map), reduce en >85 % los tokens necesarios para orientación arquitectónica.
- **Estado inicial:** `Por hacer`
- **Dependencias:** `KC-06-T02`, `KC-06-T03`.
- **Archivos o componentes afectados:** `apps/projects/context_engine/repomap.py`, `apps/projects/tests/test_repomap.py`.
- **Cambios requeridos:** Ranking sobre `module_edges`, formateador compacto de firmas AST y ajuste binario exacto al límite `max_map_tokens`.
- **Riesgos:** Ciclos de importación circular en proyectos Python/JS (manejar grafos con ciclos con amortiguación estándar sin recursión infinita).
- **Consideraciones de seguridad:** Nunca incluir valores literales de constantes que pudieran contener credenciales dentro del resumen de firmas.
- **Criterios de aceptación:** Genera un *Repo-Map* válido que nunca supera `max_map_tokens`, prioriza los módulos conectados al archivo consultado y maneja importaciones circulares sin error.
- **Pruebas requeridas:** Tests con grafos cíclicos y verificación estricta `count_tokens(repomap) <= max_map_tokens`.
- **Evidencias esperadas:** `pytest apps/projects/tests/test_repomap.py` en verde.
- **Definition of Done:** Cumple `ADR-0009` y `DoD-01` a `DoD-10`.
- **Prioridad:** `P1`
- **Story Points:** `3` (`M`)
- **Skills requeridas:** `Agentic AI Architect`, `AI Engineer`.

#### `KC-06-T05` — Indexación semántica vectorial local con `sqlite-vec` y fusión híbrida Reciprocal Rank Fusion (RRF = FTS5 + Vec)
- **Identificador único:** `KC-06-T05`
- **Título:** Indexación semántica vectorial local con `sqlite-vec` y fusión híbrida Reciprocal Rank Fusion (RRF = FTS5 + Vec)
- **Descripción:** Implementar `apps/projects/context_engine/vector_store.py` y `hybrid_retriever.py` (cerrando Sprint 16.4): carga la extensión ligera `sqlite-vec` en la BD de índice del workspace, genera embeddings por lotes sobre `ast_chunks` en segundo plano a través de `InferenceGateway.embed()` (cuando existe un modelo de embeddings configurado, local o autorizado), y combina búsqueda KNN vectorial con búsqueda léxica BM25 `FTS5` + coincidencias de símbolos AST mediante **Reciprocal Rank Fusion (RRF)**, degradando de forma transparente a `AST + FTS5` cuando no hay motor de embeddings activo.
- **Objetivo:** Habilitar RAG de código 100 % local y sin servidores externos para consultas conceptuales (*"¿dónde se valida el límite de memoria antes de cargar un modelo?"*).
- **Justificación técnica:** `sqlite-vec` corre embebido en el mismo archivo SQLite de caché sin requerir Docker, Qdrant ni Chroma (`ADR-0009`).
- **Estado inicial:** `Por hacer`
- **Dependencias:** `KC-03-T05`, `KC-06-T02`, `KC-06-T03`.
- **Archivos o componentes afectados:** `apps/projects/context_engine/vector_store.py`, `apps/projects/context_engine/hybrid_retriever.py`, `requirements.txt` (`sqlite-vec`), `apps/projects/tests/test_hybrid_rag.py`.
- **Cambios requeridos:** Gestión de dimensiones dinámicas de tabla `vec0` según el modelo de embeddings activo (ej. 384, 768 o 1536 dims), reindexación vectorial incremental por hash de chunk y algoritmo RRF.
- **Riesgos:** Si el usuario cambia a un modelo de embeddings de distinta dimensión, invalidar y reconstruir limpiamente solo la tabla `vec0` conservando intactos `FTS5` y `AST`.
- **Consideraciones de seguridad:** Si el workspace es `STRICT_LOCAL_ONLY`, bloquear generación de embeddings a través de proveedores remotos.
- **Criterios de aceptación:** Recupera chunks relevantes combinando RRF (`FTS5` + `sqlite-vec`), actualiza solo los chunks modificados al editar un archivo y funciona sin errores cuando `sqlite-vec` o el modelo de embeddings están desactivados.
- **Pruebas requeridas:** Tests con embeddings deterministas de prueba en `sqlite-vec`, cambio de dimensión de vector y modo fallback sin embeddings.
- **Evidencias esperadas:** `pytest apps/projects/tests/test_hybrid_rag.py` en verde.
- **Definition of Done:** Cumple `RF-CTX-04`, `ADR-0009` y `DoD-01` a `DoD-10`.
- **Prioridad:** `P1`
- **Story Points:** `5` (`L`)
- **Skills requeridas:** `AI Engineer`, `Python/Django Engineer`.

#### `KC-06-T06` — *Token-Budget Context Assembler*, menciones `@file`/`@symbol` y panel Context & Privacy Inspector en UI
- **Identificador único:** `KC-06-T06`
- **Título:** *Token-Budget Context Assembler*, menciones `@file`/`@symbol` y panel Context & Privacy Inspector en UI
- **Descripción:** Implementar `apps/projects/context_engine/assembler.py` y el componente visual **Context & Privacy Inspector** (`static/js/ide/context-inspector.js`) cerrando Sprint 14.6 y la Sección 18: autocompletado de menciones `@archivo`, `@carpeta`, `@símbolo` y `@selección` en el composer del chat/agente; ensamblador que empaqueta prioridades (`P0` menciones explícitas/selección activa → `P1` resultados híbridos RRF y vecinos del grafo → `P2` *Repo-Map* compacto) garantizando matemáticamente no exceder `effective_n_ctx - reserved_output_tokens`; y panel transparente en UI que muestra cada archivo incluido, tokens por elemento, archivos bloqueados por `PrivacyGuard` y destino (`Local` vs `Remoto`).
- **Objetivo:** Dar al desarrollador control y visibilidad total sobre qué contexto lee la IA y eliminar para siempre errores de desbordamiento de ventana de contexto.
- **Justificación técnica:** Conecta el `Context Engine` con el usuario y con el `Agentic Core` bajo el principio *Privacy-First*.
- **Estado inicial:** `Por hacer`
- **Dependencias:** `KC-06-T04`, `KC-06-T05`.
- **Archivos o componentes afectados:** `apps/projects/context_engine/assembler.py`, `apps/chat/views.py`, `static/js/ide/context-inspector.js`, `static/js/chat.js`, `templates/ide/workspace.html`, `apps/projects/tests/test_context_assembler.py`.
- **Cambios requeridos:** Parser de menciones `@...`, API de previsualización de presupuesto de contexto en vivo y drawer de inspección de contexto por mensaje/sesión.
- **Riesgos:** Adjuntar explícitamente `@archivo_gigante.log` que supere toda la ventana del modelo (truncar de forma inteligente inicio+fin o rangos relevantes informándolo claramente en el *Context Inspector*).
- **Consideraciones de seguridad:** Si el usuario intenta mencionar manualmente `@.env`, exigir confirmación explícita de anulación puntual advirtiendo el riesgo, y bloquearlo por completo si el proveedor activo es remoto salvo desbloqueo deliberado.
- **Criterios de aceptación:** El prompt ensamblado jamás excede el presupuesto de tokens del modelo activo; las menciones `@file` y `@symbol` autocompletan en el composer; el *Context & Privacy Inspector* detalla con exactitud archivos enviados, tokens y exclusiones.
- **Pruebas requeridas:** Tests con ventanas pequeñas (`2048`, `4096`) y grandes (`32768`), archivos gigantes y bloqueo de `@.env` hacia proveedor remoto.
- **Evidencias esperadas:** Suite `test_context_assembler.py` al 100 %.
- **Definition of Done:** Cumple `RF-CTX-03`, `RF-CTX-04`, `RNF-PRI-01` y `DoD-01` a `DoD-10`.
- **Prioridad:** `P0`
- **Story Points:** `5` (`L`)
- **Skills requeridas:** `Agentic AI Architect`, `UX/UI Engineer`, `Cybersecurity Engineer`.
