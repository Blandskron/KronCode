# Etapa 6 — Context Intelligence

> **Estado de la Etapa:** `En progreso` (`13 SP` · 3 tareas · Hito objetivo: `v0.6.0-beta.1`)
> **Objetivo de la Etapa:** Construir el **Context Engine** híbrido e incremental de KronCode (`ADR-0009`) para que los agentes comprendan arquitecturas, símbolos, endpoints y dependencias de proyectos complejos sin enviar repositorios enteros al modelo, combinando `pathspec` + `Privacy Guard`, **Tree-sitter** AST, SQLite **FTS5**, **`sqlite-vec`**, *file watchers* (`watchdog`) y un ensamblador exacto por presupuesto de tokens con **Context & Privacy Inspector** visible.

---

## Épica E6.1 — Perfilado de Repositorios e Indexación Incremental Léxica + Sintáctica
### Historia Técnica H6.1 — Analizador de Proyecto, FTS5 con File Watchers y Árboles AST Tree-sitter

> El escáner y el analizador (`KC-06-T01`) están terminados en `apps/projects/context_engine/`: `WorkspaceScanner` aplica `CanonicalPathGuard`, el filtro inmutable `PrivacyGuard` (rutas sensibles, patrones de secretos y alta entropía de Shannon), composición jerárquica de `.gitignore` + `.kronignore` con `pathspec`, y descarte de binarios y bundles minificados. `analyze_workspace(workspace)` genera y persiste `WorkspaceProfile` en `Workspace.profile`. `KC-06-T02` y `KC-06-T03` deben usar `WorkspaceScanner` y `PrivacyGuard` como única puerta de admisión al índice.
>
> La base de índice SQLite dedicada y la vigilancia incremental (`KC-06-T02`) están terminadas en `apps/projects/context_engine/index_store.py` y `watcher.py`: cada workspace guarda su índice en `local_cache_path() / "indexes" / "<ws_uuid>.sqlite3"` (modo WAL, `busy_timeout=5000`), con tablas `index_meta`, `indexed_files`, `privacy_blocked_files` y `files_fts` (`FTS5` BM25 con `unicode61 tokenchars '_.'`). `sync_workspace_index()` y `sync_paths()` aplican actualización diferencial por `mtime_ns`/`size`/`SHA-256`, y `watcher_manager` (`watchdog` con filtro anti-tormenta y *debounce* de 400 ms) cierra descriptores al cambiar o eliminar un workspace y al apagar el servidor Desktop.
>
> El indexador sintáctico AST y el grafo dirigido de dependencias (`KC-06-T03`) están terminados en `apps/projects/context_engine/ast_indexer.py` y `dependency_graph.py`, integrados incrementalmente en `index_store.py` (`SCHEMA_VERSION = "3"`): parsea en memoria con `tree-sitter` + `tree-sitter-language-pack (<1.0)` (offline, tolerante a errores de sintaxis y omitiendo líneas > 10.000 caracteres) poblando `code_symbols` (clases, funciones, métodos, tipos, endpoints, firmas sin literales secretos y docstrings), `ast_chunks` (bloques sintácticos completos con `content_sha256` listos para `KC-06-T05`) y `module_edges` (importaciones multi-lenguaje y puente Frontend ↔ Backend: `urlpatterns`/`include`, `render()`, plantillas Django y llamadas `fetch('/api/...')`). Expone `search_symbols()`, `get_file_outline()`, `get_ast_chunks()`, `get_file_neighbors()` y `get_dependency_graph()` para `KC-06-T04`, `KC-06-T05`, `KC-06-T06` y `KC-07-T02`.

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
