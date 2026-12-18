# Etapa 6 — Context Intelligence

> **Estado de la Etapa:** `Terminado` (`0 SP` pendientes · 0 tareas pendientes · Hito objetivo: `v0.6.0-beta.1`)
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

> El generador de *Repo-Map* estructural compacto y la compresión incremental de historial (`KC-06-T04`) están terminados en `apps/projects/context_engine/repomap.py`: `compute_personalized_pagerank()` calcula la centralidad amortiguada sobre `module_edges` de forma iterativa sin recursión (seguro ante ciclos, auto-importaciones y nodos sumidero), ponderando cercanía a `focus_files` y coincidencias léxicas con `query` con rendimientos decrecientes por archivo; `sanitize_signature_for_map()` elimina cualquier valor literal de constantes o defaults sensibles; `build_repo_map()` ajusta por búsqueda binaria exacta el árbol jerárquico garantizando `count_tokens(repomap.text) <= max_map_tokens` (`exclude_files` permite usar archivos abiertos como semilla sin duplicarlos en la salida); y `compress_conversation_history()` pliega incrementalmente sólo los turnos recién desplazados fuera de `max_history_tokens` redactando secretos y bloques de código extensos.
>
> La indexación semántica vectorial local y la fusión híbrida RRF (`KC-06-T05`) están terminadas en `apps/projects/context_engine/vector_store.py` y `hybrid_retriever.py` (`SCHEMA_VERSION = "4"` en `index_store.py`): carga la extensión `sqlite-vec` (`vec0` con distancia coseno) en la misma base SQLite por workspace, genera embeddings por lotes sobre `ast_chunks` mediante `InferenceGateway` (o `schedule_vector_sync()` en segundo plano sin contención sobre `kroncode.sqlite3`), reutiliza vectores por `content_sha256` (`vector_hash_cache`) incluso ante desplazamiento de líneas, reconstruye sólo `vec_chunks` al cambiar dimensión/modelo conservando `FTS5` y `AST` intactos, purga vectores al instante ante bloqueos de `PrivacyGuard` y bloquea proveedores remotos en workspaces `local_only`. `search_hybrid()` fusiona `FTS5` BM25 + símbolos `AST` + `sqlite-vec` KNN con `reciprocal_rank_fusion()`, degradando de forma transparente a `AST + FTS5` cuando no hay motor de embeddings activo. `KC-06-T06` consume `search_hybrid()` en la prioridad `P1` y `build_repo_map()`/`compress_conversation_history()` en `P2`.

#### `KC-06-T06` — *Token-Budget Context Assembler*, menciones `@file`/`@symbol` y panel Context & Privacy Inspector en UI
- **Identificador único:** `KC-06-T06`
- **Título:** *Token-Budget Context Assembler*, menciones `@file`/`@symbol` y panel Context & Privacy Inspector en UI
- **Descripción:** Implementar `apps/projects/context_engine/assembler.py` y el componente visual **Context & Privacy Inspector** (`static/js/ide/context-inspector.js`) cerrando Sprint 14.6 y la Sección 18: autocompletado de menciones `@archivo`, `@carpeta`, `@símbolo` y `@selección` en el composer del chat/agente; ensamblador que empaqueta prioridades (`P0` menciones explícitas/selección activa → `P1` resultados híbridos RRF y vecinos del grafo → `P2` *Repo-Map* compacto) garantizando matemáticamente no exceder `effective_n_ctx - reserved_output_tokens`; y panel transparente en UI que muestra cada archivo incluido, tokens por elemento, archivos bloqueados por `PrivacyGuard` y destino (`Local` vs `Remoto`).
- **Objetivo:** Dar al desarrollador control y visibilidad total sobre qué contexto lee la IA y eliminar para siempre errores de desbordamiento de ventana de contexto.
- **Justificación técnica:** Conecta el `Context Engine` con el usuario y con el `Agentic Core` bajo el principio *Privacy-First*.
- **Estado:** `Terminado`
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

### Evidencia de KC-06-T06 · 2026-12-17

- El IDE y el chat vinculado comparten ContextInput y el inspector. El agente recibe la selección en el primer paso. Las aprobaciones de archivos sensibles caducan tras el envío.
- La vista previa estima los tokens con los datos disponibles. Antes de inferir, el backend local permite contar con el tokenizador cargado. Los proveedores remotos usan una estimación sin llamadas adicionales de conteo.
- `python tests/smoke/ui_quality.py --modules ../KronDesignSystem/node_modules` en Chrome completó 472 combinaciones y 28 de 28 flujos con cero fallos en ambos temas. La pantalla chat-contexto comprueba que Enter elige el archivo sugerido y lo muestra en el inspector.
- `python .agents/skills/kron-design-system/scripts/kds.py check` pasó. `python manage.py makemigrations --check --dry-run` no detectó cambios pendientes.
- `python manage.py test --noinput` con KRONCODE_DATA_DIR temporal en Windows completó 530 pruebas, 13 omitidas y cero fallos. Incluye las nueve pruebas de test_context_assembler.py.
