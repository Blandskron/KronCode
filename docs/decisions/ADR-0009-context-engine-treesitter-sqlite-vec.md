# ADR 0009: Context Engine Local Incremental con Tree-sitter, SQLite FTS5 y sqlite-vec

## Estado
Aceptado (Etapa 0 — Evolución a KronCode, 2026-12-10)

## Contexto
El servicio actual `WorkspaceService.search_text()` recorre linealmente todos los archivos en Python cargándolos en memoria, ignora `.gitignore` real y carece de comprensión sintáctica o semántica. Para que los agentes de KronCode comprendan proyectos complejos sin enviar repositorios enteros al LLM (especialmente crítico en modelos GGUF locales con ventanas de 4k–16k tokens), se necesita un motor híbrido de indexación y recuperación de código que respete la restricción obligatoria de **no exigir servidores externos** (sin Docker, Qdrant, Milvus ni Postgres+pgvector).

## Decisión
Diseñar el **`Context Engine`** dentro de `apps/projects/context_engine/` almacenando un archivo de índice SQLite dedicado por workspace en `user_cache_dir` compuesto por:
1. **Filtrado y Vigilancia:** `pathspec` (`.gitignore` + `.kronignore`) + filtro estricto de archivos sensibles (`Privacy Guard`) + `watchdog` e indexación incremental por hash `SHA-256` / `mtime_ns`.
2. **Comprensión Sintáctica (AST & Repo-Map):** **`tree-sitter` (`>=0.25.2,<1`)** + **`tree-sitter-language-pack` (`>=0.13.0,<1`)** (wheels precompilados multiplataforma con más de 160 gramáticas binarias embebidas localmente; se acota a `<1.0` porque las versiones `>=1.0` descargan gramáticas desde un manifiesto remoto en tiempo de ejecución, lo que infringiría el requisito offline estricto) para extraer símbolos, firmas, clases, funciones, endpoints y grafo de importaciones, y dividir chunks respetando límites sintácticos completos.
3. **Búsqueda Híbrida Zero-Server:** **SQLite `FTS5` (BM25)** nativo (complementado oportunistamente con `ripgrep` para búsquedas en vivo) fusionado mediante *Reciprocal Rank Fusion (RRF)* con búsqueda vectorial local en **`sqlite-vec`** cuando haya un modelo de embeddings disponible.

## Consecuencias
- **Positivas:** Indexación 100 % local, incremental (< 300 ms por archivo editado) y libre de servidores externos; degradación elegante en equipos con poca RAM (AST + FTS5 funcionan con 0 MB de VRAM); ensamblado exacto por presupuesto de tokens.
- **Negativas:** Incorpora los wheels precompilados de `tree-sitter-language-pack` y `sqlite-vec` (~25–35 MB combinados), plenamente justificados por la ganancia drástica en precisión agéntica y ahorro de tokens.
