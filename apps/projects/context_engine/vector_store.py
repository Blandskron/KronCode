"""Almacén vectorial local embebido con `sqlite-vec` sobre `ast_chunks` (`KC-06-T05`).

Características clave:
- Carga segura y opcional de la extensión nativa `sqlite-vec` (`vec0`) en la misma base SQLite
  de caché del workspace (`user_cache_dir/indexes/<uuid>.sqlite3`), degradando sin errores si la
  extensión o el motor de embeddings no están disponibles (`ADR-0009`).
- Gestión dinámica de dimensiones (ej. 384, 768, 1536): si cambia la dimensión o el identificador
  del modelo de embeddings, reconstruye únicamente `vec_chunks`, `vector_chunk_map` y
  `vector_hash_cache`, conservando 100 % intactos `indexed_files`, `files_fts` y las tablas AST.
- Reindexación incremental por hash `content_sha256` de cada chunk: sólo envía a `InferenceGateway.embed()`
  los chunks nuevos o modificados, reutilizando instantáneamente los vectores cuyos bytes no cambiaron
  (incluso si se desplazaron sus números de línea).
- Respeto estricto de `workspace.local_only` (`STRICT_LOCAL_ONLY`): bloquea con `PrivacyPolicyViolationError`
  auditado cualquier intento de generar embeddings mediante proveedores remotos.
"""

from __future__ import annotations

import atexit
from collections.abc import Callable, Sequence
from concurrent.futures import Future, ThreadPoolExecutor
from contextlib import closing
from dataclasses import dataclass
import logging
import math
import sqlite3
import struct
from threading import Lock
import time
from typing import TYPE_CHECKING, Any

from apps.inference.contracts import EmbeddingRequest, EmbeddingResult
from apps.inference.exceptions import InferenceError, PrivacyPolicyViolationError

if TYPE_CHECKING:
    from apps.inference.gateway import InferenceGateway
    from apps.projects.models import Workspace

_LOG = logging.getLogger(__name__)

DEFAULT_EMBED_BATCH_SIZE = 32
MAX_EMBED_CHUNK_CHARS = 6_000
MIN_VECTOR_DIM = 1
MAX_VECTOR_DIM = 8_192

EmbedCallable = Callable[[Sequence[str]], EmbeddingResult | Sequence[Sequence[float]]]

try:
    import sqlite_vec as _sqlite_vec_mod
except ImportError:  # pragma: no cover - entorno sin wheel instalado
    _sqlite_vec_mod = None

_BG_LOCK = Lock()
_BG_EXECUTOR: ThreadPoolExecutor | None = None
_BG_INFLIGHT: dict[str, Future["VectorSyncReport"]] = {}


def _shutdown_bg_executor() -> None:
    global _BG_EXECUTOR
    with _BG_LOCK:
        executor = _BG_EXECUTOR
        _BG_EXECUTOR = None
        _BG_INFLIGHT.clear()
    if executor is not None:
        executor.shutdown(wait=False, cancel_futures=True)


atexit.register(_shutdown_bg_executor)


@dataclass(frozen=True, slots=True)
class VectorSyncReport:
    active: bool
    dimension: int | None
    model_id: str | None
    embedded_chunks: int
    reused_cached: int
    unchanged_chunks: int
    deleted_chunks: int
    total_vectors: int
    dimension_rebuilt: bool
    skipped_reason: str | None
    elapsed_ms: float


@dataclass(frozen=True, slots=True)
class VectorMatch:
    chunk_id: str
    rel_path: str
    symbol_name: str | None
    symbol_kind: str | None
    language: str | None
    start_line: int
    end_line: int
    content: str
    distance: float
    similarity: float


def is_sqlite_vec_available() -> bool:
    """Comprueba si el módulo `sqlite_vec` está instalado y `sqlite3` soporta extensiones cargables."""
    if _sqlite_vec_mod is None:
        return False
    probe = sqlite3.connect(":memory:")
    try:
        return load_sqlite_vec(probe)
    finally:
        probe.close()


def load_sqlite_vec(conn: sqlite3.Connection) -> bool:
    """Carga `sqlite-vec` en la conexión SQLite dada, desactivando `enable_load_extension` al salir."""
    if _sqlite_vec_mod is None or not hasattr(conn, "enable_load_extension"):
        return False
    enabled = False
    try:
        conn.enable_load_extension(True)
        enabled = True
        _sqlite_vec_mod.load(conn)
        return True
    except (OSError, sqlite3.Error, AttributeError, RuntimeError):
        return False
    finally:
        if enabled:
            try:
                conn.enable_load_extension(False)
            except sqlite3.Error:
                pass


def serialize_f32(vector: Sequence[float]) -> bytes:
    """Serializa un vector float32 en little-endian compatible con `sqlite-vec` (`vec0`)."""
    if _sqlite_vec_mod is not None and hasattr(_sqlite_vec_mod, "serialize_float32"):
        return _sqlite_vec_mod.serialize_float32(list(vector))
    return struct.pack(f"<{len(vector)}f", *(float(v) for v in vector))


def _coerce_embedding_result(raw: EmbeddingResult | Sequence[Sequence[float]]) -> EmbeddingResult:
    if isinstance(raw, EmbeddingResult):
        return raw
    rows = [[float(x) for x in vec] for vec in raw]
    if not rows or not rows[0]:
        raise ValueError("El motor de embeddings devolvió una lista vacía.")
    return EmbeddingResult(vectors=rows, dimension=len(rows[0]))


def _validate_dimension(dimension: int) -> int:
    dim = int(dimension)
    if dim < MIN_VECTOR_DIM or dim > MAX_VECTOR_DIM:
        raise ValueError(f"Dimensión vectorial fuera de rango permitido ({MIN_VECTOR_DIM}..{MAX_VECTOR_DIM}): {dim}")
    return dim


def _vec_table_exists(conn: sqlite3.Connection) -> bool:
    row = conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'vec_chunks' LIMIT 1"
    ).fetchone()
    return row is not None


def purge_orphan_vectors_in_conn(conn: sqlite3.Connection, *, vec_loaded: bool) -> int:
    """Elimina de `vec_chunks`, `vector_chunk_map` y `vector_hash_cache` todo chunk ausente en `ast_chunks`."""
    has_map = conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'vector_chunk_map' LIMIT 1"
    ).fetchone()
    if has_map is None:
        return 0

    orphan_ids = [
        str(r[0])
        for r in conn.execute(
            """
            SELECT m.chunk_id
            FROM vector_chunk_map AS m
            LEFT JOIN ast_chunks AS c ON c.chunk_id = m.chunk_id
            WHERE c.chunk_id IS NULL
            """
        ).fetchall()
    ]
    if orphan_ids:
        if vec_loaded and _vec_table_exists(conn):
            conn.executemany("DELETE FROM vec_chunks WHERE chunk_id = ?", [(cid,) for cid in orphan_ids])
        conn.executemany("DELETE FROM vector_chunk_map WHERE chunk_id = ?", [(cid,) for cid in orphan_ids])

    # Purgar también de la caché por SHA-256 cualquier hash que ya no exista en ningún chunk admitido
    # (garantiza que un archivo borrado o bloqueado por `PrivacyGuard` no conserve su vector en caché).
    conn.execute(
        """
        DELETE FROM vector_hash_cache
        WHERE content_sha256 NOT IN (SELECT DISTINCT content_sha256 FROM ast_chunks)
        """
    )
    return len(orphan_ids)


def _ensure_vec0_dimension(
    conn: sqlite3.Connection,
    dimension: int,
    model_id: str,
) -> bool:
    """Garantiza que `vec_chunks` coincida con `(dimension, model_id)`.

    Si cambió la dimensión o el modelo, recrea únicamente las tablas vectoriales sin tocar FTS5 ni AST.
    Devuelve `True` si se reconstruyó la tabla `vec0`.
    """
    dim = _validate_dimension(dimension)
    meta = dict(
        conn.execute(
            "SELECT key, value FROM index_meta WHERE key IN ('vector_dimension', 'vector_model_id')"
        ).fetchall()
    )
    stored_dim = meta.get("vector_dimension")
    stored_model = meta.get("vector_model_id")
    table_present = _vec_table_exists(conn)

    needs_rebuild = (
        not table_present
        or stored_dim != str(dim)
        or (bool(stored_model) and bool(model_id) and stored_model != model_id)
    )
    is_dim_or_model_switch = bool(
        table_present
        and (
            (stored_dim is not None and stored_dim != str(dim))
            or (bool(stored_model) and bool(model_id) and stored_model != model_id)
        )
    )

    if needs_rebuild:
        conn.execute("DROP TABLE IF EXISTS vec_chunks")
        conn.execute("DELETE FROM vector_chunk_map")
        conn.execute("DELETE FROM vector_hash_cache")
        conn.execute(
            f"CREATE VIRTUAL TABLE vec_chunks USING vec0("
            f"chunk_id TEXT PRIMARY KEY, "
            f"embedding float[{dim}] distance_metric=cosine"
            f")"
        )
        conn.executemany(
            "INSERT OR REPLACE INTO index_meta(key, value) VALUES (?, ?)",
            [
                ("vector_dimension", str(dim)),
                ("vector_model_id", model_id),
            ],
        )
    elif stored_model != model_id and model_id:
        conn.execute(
            "INSERT OR REPLACE INTO index_meta(key, value) VALUES ('vector_model_id', ?)",
            (model_id,),
        )

    return is_dim_or_model_switch


def format_chunk_for_embedding(
    rel_path: str,
    symbol_name: str | None,
    symbol_kind: str | None,
    language: str | None,
    content: str,
) -> str:
    header_parts = [f"File: {rel_path}"]
    if language:
        header_parts.append(f"Language: {language}")
    if symbol_name:
        kind_tag = f" ({symbol_kind})" if symbol_kind else ""
        header_parts.append(f"Symbol: {symbol_name}{kind_tag}")
    body = content.strip()
    if len(body) > MAX_EMBED_CHUNK_CHARS:
        half = MAX_EMBED_CHUNK_CHARS // 2
        body = body[:half] + "\n…\n" + body[-half:]
    return "\n".join(header_parts) + "\n\n" + body


def resolve_workspace_embedder(
    workspace: "Workspace",
    *,
    user: Any = None,
    gateway: "InferenceGateway | None" = None,
    embed_fn: EmbedCallable | None = None,
    model_id: str | None = None,
    require_explicit_assignment: bool = True,
) -> tuple[Callable[[Sequence[str]], EmbeddingResult] | None, str | None, str | None]:
    """Resuelve el ejecutor de embeddings aplicando la política `local_only` del workspace.

    Devuelve `(callable, model_id, skipped_reason)`.
    Lanza `PrivacyPolicyViolationError` si el workspace es `local_only` y el proveedor elegido es remoto.
    """
    local_only = bool(getattr(workspace, "local_only", False))

    if embed_fn is not None:
        fn_is_local = bool(getattr(embed_fn, "is_local", True))
        if local_only and not fn_is_local:
            raise PrivacyPolicyViolationError(
                "Este workspace está en modo solo local: se bloqueó la generación remota de embeddings."
            )

        def _wrapped_custom(texts: Sequence[str]) -> EmbeddingResult:
            return _coerce_embedding_result(embed_fn(texts))

        return _wrapped_custom, (model_id or getattr(embed_fn, "model_id", None) or "custom"), None

    if gateway is None and user is None:
        return None, None, "no_embedder"

    from apps.inference.gateway import InferenceGateway, engine
    from apps.models_registry.models import ModelRoleAssignment

    gw = gateway if gateway is not None else InferenceGateway(user, workspace)
    if gw.workspace is None and workspace is not None:
        gw = InferenceGateway(gw.user, workspace)

    if require_explicit_assignment and gw.user is not None:
        has_assignment = ModelRoleAssignment.objects.filter(
            user=gw.user,
            role=ModelRoleAssignment.Role.EMBEDDINGS,
        ).exists()
        if not has_assignment:
            return None, None, "no_embeddings_role_assigned"

    try:
        route = gw.route("embeddings")
    except InferenceError as exc:
        return None, None, f"route_error:{exc.code}"

    # `gw.authorize(route)` registra el `AuditEvent` y lanza `PrivacyPolicyViolationError` si `workspace.local_only`
    # bloquea un proveedor remoto, resolviéndose en el hilo llamador sin contención posterior sobre `kroncode.sqlite3`.
    gw.authorize(route)

    resolved_id = model_id or f"{route.kind}:{route.model}"

    def _wrapped_gateway(texts: Sequence[str]) -> EmbeddingResult:
        req = EmbeddingRequest(texts=list(texts))
        if route.client is not None:
            return route.client.embed(req)
        with engine.lease(route.kind, route.model, None, route.options) as backend:
            return backend.embed(req)

    _wrapped_gateway.is_local = route.is_local  # type: ignore[attr-defined]
    _wrapped_gateway.model_id = resolved_id  # type: ignore[attr-defined]
    return _wrapped_gateway, resolved_id, None


def _embed_batches(
    embedder: Callable[[Sequence[str]], EmbeddingResult],
    sha_to_text: dict[str, str],
    batch_size: int,
    *,
    expected_dim: int | None = None,
) -> tuple[dict[str, bytes], int | None, bool]:
    """Ejecuta embeddings por lotes validando longitudes y detectando cambios de dimensión."""
    blobs: dict[str, bytes] = {}
    detected_dim = expected_dim
    dimension_mismatch = False
    unique_shas = list(sha_to_text.keys())

    for start_idx in range(0, len(unique_shas), batch_size):
        batch_shas = unique_shas[start_idx : start_idx + batch_size]
        batch_texts = [sha_to_text[s] for s in batch_shas]
        emb_res = embedder(batch_texts)
        if len(emb_res.vectors) != len(batch_shas):
            raise InferenceError(
                f"El motor de embeddings devolvió {len(emb_res.vectors)} vectores para {len(batch_shas)} fragmentos."
            )
        batch_dim = _validate_dimension(emb_res.dimension)
        if detected_dim is not None and batch_dim != detected_dim:
            dimension_mismatch = True
        detected_dim = batch_dim
        for sha_key, vec in zip(batch_shas, emb_res.vectors):
            blobs[sha_key] = serialize_f32(vec)

    return blobs, detected_dim, dimension_mismatch


def sync_vector_index(
    workspace: "Workspace",
    *,
    user: Any = None,
    gateway: "InferenceGateway | None" = None,
    embed_fn: EmbedCallable | None = None,
    model_id: str | None = None,
    batch_size: int = DEFAULT_EMBED_BATCH_SIZE,
    require_explicit_assignment: bool = True,
    auto_sync_ast_if_missing: bool = True,
) -> VectorSyncReport:
    """Sincroniza incrementalmente los vectores `sqlite-vec` de los `ast_chunks` del workspace."""
    started = time.perf_counter()
    from .index_store import _lock_for, _open_connection, index_db_path, sync_workspace_index

    # 1. Validar política de privacidad y disponibilidad del motor de embeddings antes de tocar SQLite.
    embedder, resolved_model_id, skip_reason = resolve_workspace_embedder(
        workspace,
        user=user,
        gateway=gateway,
        embed_fn=embed_fn,
        model_id=model_id,
        require_explicit_assignment=require_explicit_assignment,
    )
    if embedder is None:
        elapsed = round((time.perf_counter() - started) * 1000.0, 3)
        return VectorSyncReport(
            active=False,
            dimension=None,
            model_id=None,
            embedded_chunks=0,
            reused_cached=0,
            unchanged_chunks=0,
            deleted_chunks=0,
            total_vectors=0,
            dimension_rebuilt=False,
            skipped_reason=skip_reason or "no_embedder",
            elapsed_ms=elapsed,
        )

    if not is_sqlite_vec_available():
        elapsed = round((time.perf_counter() - started) * 1000.0, 3)
        return VectorSyncReport(
            active=False,
            dimension=None,
            model_id=resolved_model_id,
            embedded_chunks=0,
            reused_cached=0,
            unchanged_chunks=0,
            deleted_chunks=0,
            total_vectors=0,
            dimension_rebuilt=False,
            skipped_reason="sqlite_vec_unavailable",
            elapsed_ms=elapsed,
        )

    db_path = index_db_path(workspace)
    if not db_path.is_file() and auto_sync_ast_if_missing:
        sync_workspace_index(workspace)

    lock = _lock_for(db_path)
    eff_batch = max(1, min(int(batch_size), 512))

    # 2. Determinar qué chunks necesitan embedding nuevo o cambio de modelo/dimensión.
    with lock, closing(_open_connection(db_path)) as conn:
        if not load_sqlite_vec(conn):
            elapsed = round((time.perf_counter() - started) * 1000.0, 3)
            return VectorSyncReport(
                active=False,
                dimension=None,
                model_id=resolved_model_id,
                embedded_chunks=0,
                reused_cached=0,
                unchanged_chunks=0,
                deleted_chunks=0,
                total_vectors=0,
                dimension_rebuilt=False,
                skipped_reason="sqlite_vec_load_failed",
                elapsed_ms=elapsed,
            )

        meta = dict(
            conn.execute(
                "SELECT key, value FROM index_meta WHERE key IN ('vector_dimension', 'vector_model_id')"
            ).fetchall()
        )
        stored_dim_str = meta.get("vector_dimension")
        stored_model = meta.get("vector_model_id")
        vec_exists = _vec_table_exists(conn)
        model_switched = bool(
            vec_exists and stored_model and resolved_model_id and stored_model != resolved_model_id
        )

        deleted_orphans = 0
        if not model_switched:
            with conn:
                deleted_orphans = purge_orphan_vectors_in_conn(conn, vec_loaded=True)

        chunk_rows = conn.execute(
            """
            SELECT chunk_id, rel_path, symbol_name, symbol_kind, language, content_sha256, content
            FROM ast_chunks
            ORDER BY rel_path ASC, chunk_index ASC
            """
        ).fetchall()

        if not chunk_rows:
            if model_switched:
                with conn:
                    conn.execute("DROP TABLE IF EXISTS vec_chunks")
                    conn.execute("DELETE FROM vector_chunk_map")
                    conn.execute("DELETE FROM vector_hash_cache")
                    conn.execute(
                        "DELETE FROM index_meta WHERE key IN ('vector_dimension', 'vector_model_id')"
                    )
                total_v = 0
                current_dim = None
            else:
                total_v = conn.execute("SELECT COUNT(*) FROM vector_chunk_map").fetchone()[0]
                current_dim = int(stored_dim_str) if stored_dim_str and stored_dim_str.isdigit() else None
            elapsed = round((time.perf_counter() - started) * 1000.0, 3)
            return VectorSyncReport(
                active=True,
                dimension=current_dim,
                model_id=resolved_model_id,
                embedded_chunks=0,
                reused_cached=0,
                unchanged_chunks=0,
                deleted_chunks=deleted_orphans,
                total_vectors=int(total_v),
                dimension_rebuilt=model_switched,
                skipped_reason=None,
                elapsed_ms=elapsed,
            )

        if model_switched or not vec_exists:
            existing_map: dict[str, str] = {}
            cached_blobs: dict[str, bytes] = {}
        else:
            existing_map = {
                str(r[0]): str(r[1])
                for r in conn.execute("SELECT chunk_id, content_sha256 FROM vector_chunk_map").fetchall()
            }
            cached_blobs = {
                str(r[0]): bytes(r[1])
                for r in conn.execute("SELECT content_sha256, embedding FROM vector_hash_cache").fetchall()
            }

    # Clasificar chunks fuera del bloqueo de escritura SQLite para no retener el lock durante llamadas HTTP/GGUF.
    unchanged_count = 0
    to_reuse_from_cache: list[tuple[str, str, str, bytes]] = []
    missing_by_sha: dict[str, str] = {}
    pending_for_new_sha: list[tuple[str, str, str]] = []

    for cid_raw, rel_raw, sym_name, sym_kind, lang, sha_raw, content_raw in chunk_rows:
        cid = str(cid_raw)
        rel = str(rel_raw)
        sha = str(sha_raw)
        if existing_map.get(cid) == sha:
            unchanged_count += 1
            continue
        cached_blob = cached_blobs.get(sha)
        if cached_blob is not None:
            to_reuse_from_cache.append((cid, rel, sha, cached_blob))
            continue
        if sha not in missing_by_sha:
            missing_by_sha[sha] = format_chunk_for_embedding(
                rel,
                sym_name,
                sym_kind,
                lang,
                str(content_raw),
            )
        pending_for_new_sha.append((cid, rel, sha))

    # 3. Generar embeddings por lotes para los hashes `content_sha256` nuevos.
    initial_dim = int(stored_dim_str) if (stored_dim_str and stored_dim_str.isdigit()) else None
    newly_computed_blobs, detected_dim, dimension_mismatch_detected = _embed_batches(
        embedder,
        missing_by_sha,
        eff_batch,
        expected_dim=initial_dim,
    )

    # Si el usuario cambió a un modelo de distinta dimensión pero con el mismo `model_id` (ej. `custom`)
    # y había chunks antiguos sin recalcular, re-embeber todos los chunks del workspace en la nueva dimensión.
    if dimension_mismatch_detected and (unchanged_count > 0 or to_reuse_from_cache):
        unchanged_count = 0
        to_reuse_from_cache.clear()
        all_shas_needed: dict[str, str] = {}
        pending_for_new_sha = []
        for cid_raw, rel_raw, sym_name, sym_kind, lang, sha_raw, content_raw in chunk_rows:
            cid, rel, sha = str(cid_raw), str(rel_raw), str(sha_raw)
            pending_for_new_sha.append((cid, rel, sha))
            if sha not in newly_computed_blobs and sha not in all_shas_needed:
                all_shas_needed[sha] = format_chunk_for_embedding(
                    rel, sym_name, sym_kind, lang, str(content_raw)
                )
        extra_blobs, detected_dim, _ = _embed_batches(
            embedder,
            all_shas_needed,
            eff_batch,
            expected_dim=detected_dim,
        )
        newly_computed_blobs.update(extra_blobs)

    # Si no hubo ningún chunk nuevo pero aún no conocíamos la dimensión (raro: 0 faltantes), no tocar WAL.
    if not newly_computed_blobs and not to_reuse_from_cache and not model_switched:
        elapsed = round((time.perf_counter() - started) * 1000.0, 3)
        return VectorSyncReport(
            active=True,
            dimension=detected_dim,
            model_id=resolved_model_id,
            embedded_chunks=0,
            reused_cached=0,
            unchanged_chunks=unchanged_count,
            deleted_chunks=deleted_orphans,
            total_vectors=unchanged_count,
            dimension_rebuilt=False,
            skipped_reason=None,
            elapsed_ms=elapsed,
        )

    assert detected_dim is not None

    # 4. Persistir de forma atómica en `vec_chunks`, `vector_chunk_map` y `vector_hash_cache`.
    with lock, closing(_open_connection(db_path)) as conn:
        load_sqlite_vec(conn)
        with conn:
            dim_rebuilt = _ensure_vec0_dimension(conn, detected_dim, resolved_model_id or "default")

            if newly_computed_blobs:
                conn.executemany(
                    "INSERT OR REPLACE INTO vector_hash_cache(content_sha256, embedding) VALUES (?, ?)",
                    list(newly_computed_blobs.items()),
                )

            upserts: list[tuple[str, str, str, bytes]] = [
                *to_reuse_from_cache,
                *[(cid, rel, sha, newly_computed_blobs[sha]) for cid, rel, sha in pending_for_new_sha],
            ]
            for cid, rel, sha, blob in upserts:
                if not dim_rebuilt and cid in existing_map:
                    conn.execute("DELETE FROM vec_chunks WHERE chunk_id = ?", (cid,))
                conn.execute(
                    "INSERT INTO vec_chunks(chunk_id, embedding) VALUES (?, ?)",
                    (cid, blob),
                )
                conn.execute(
                    """
                    INSERT OR REPLACE INTO vector_chunk_map(chunk_id, rel_path, content_sha256, updated_at)
                    VALUES (?, ?, ?, ?)
                    """,
                    (cid, rel, sha, time.time()),
                )

            purge_orphan_vectors_in_conn(conn, vec_loaded=True)
            total_vectors = int(conn.execute("SELECT COUNT(*) FROM vector_chunk_map").fetchone()[0])

    elapsed = round((time.perf_counter() - started) * 1000.0, 3)
    return VectorSyncReport(
        active=True,
        dimension=detected_dim,
        model_id=resolved_model_id,
        embedded_chunks=len(pending_for_new_sha),
        reused_cached=len(to_reuse_from_cache),
        unchanged_chunks=unchanged_count,
        deleted_chunks=deleted_orphans,
        total_vectors=total_vectors,
        dimension_rebuilt=dim_rebuilt,
        skipped_reason=None,
        elapsed_ms=elapsed,
    )


def schedule_vector_sync(
    workspace: "Workspace",
    *,
    user: Any = None,
    gateway: "InferenceGateway | None" = None,
    embed_fn: EmbedCallable | None = None,
    model_id: str | None = None,
    batch_size: int = DEFAULT_EMBED_BATCH_SIZE,
    require_explicit_assignment: bool = True,
) -> Future[VectorSyncReport]:
    """Encola la indexación vectorial en segundo plano coalesciendo tareas duplicadas por workspace.

    Resuelve la ruta y la política `local_only` en el hilo llamador antes de encolar, de modo que:
    1. Cualquier infracción de privacidad (`PrivacyPolicyViolationError`) se bloquea y audita al instante.
    2. El worker de segundo plano sólo opera contra el SQLite aislado en `user_cache_dir` (`RSK-05`).
    """
    from .index_store import workspace_index_uuid

    resolved_embedder, resolved_model_id, skip_reason = resolve_workspace_embedder(
        workspace,
        user=user,
        gateway=gateway,
        embed_fn=embed_fn,
        model_id=model_id,
        require_explicit_assignment=require_explicit_assignment,
    )
    if resolved_embedder is None:
        done_fut: Future[VectorSyncReport] = Future()
        done_fut.set_result(
            VectorSyncReport(
                active=False,
                dimension=None,
                model_id=None,
                embedded_chunks=0,
                reused_cached=0,
                unchanged_chunks=0,
                deleted_chunks=0,
                total_vectors=0,
                dimension_rebuilt=False,
                skipped_reason=skip_reason or "no_embedder",
                elapsed_ms=0.0,
            )
        )
        return done_fut

    ws_key = workspace_index_uuid(workspace)
    global _BG_EXECUTOR
    with _BG_LOCK:
        existing = _BG_INFLIGHT.get(ws_key)
        if existing is not None and not existing.done():
            return existing
        if _BG_EXECUTOR is None:
            _BG_EXECUTOR = ThreadPoolExecutor(max_workers=1, thread_name_prefix="kroncode-vec-sync")

        def _job() -> VectorSyncReport:
            try:
                return sync_vector_index(
                    workspace,
                    embed_fn=resolved_embedder,
                    model_id=resolved_model_id,
                    batch_size=batch_size,
                )
            finally:
                with _BG_LOCK:
                    _BG_INFLIGHT.pop(ws_key, None)

        fut = _BG_EXECUTOR.submit(_job)
        _BG_INFLIGHT[ws_key] = fut
        return fut


def search_vectors(
    workspace: "Workspace",
    query: str,
    *,
    limit: int = 20,
    user: Any = None,
    gateway: "InferenceGateway | None" = None,
    embed_fn: EmbedCallable | None = None,
    model_id: str | None = None,
    language: str | None = None,
    auto_sync_vectors: bool = False,
    require_explicit_assignment: bool = True,
) -> list[VectorMatch]:
    """Ejecuta búsqueda KNN coseno en `sqlite-vec` sobre `ast_chunks`."""
    cleaned_q = (query or "").strip()
    if not cleaned_q or limit <= 0 or not is_sqlite_vec_available():
        return []

    embedder, resolved_model_id, _ = resolve_workspace_embedder(
        workspace,
        user=user,
        gateway=gateway,
        embed_fn=embed_fn,
        model_id=model_id,
        require_explicit_assignment=require_explicit_assignment,
    )
    if embedder is None:
        return []

    if auto_sync_vectors:
        sync_vector_index(
            workspace,
            embed_fn=embedder,
            model_id=resolved_model_id,
            require_explicit_assignment=require_explicit_assignment,
        )

    from .index_store import _lock_for, _open_connection, index_db_path

    db_path = index_db_path(workspace)
    if not db_path.is_file():
        return []

    lock = _lock_for(db_path)
    with lock, closing(_open_connection(db_path)) as conn:
        if not load_sqlite_vec(conn) or not _vec_table_exists(conn):
            return []
        meta = dict(
            conn.execute(
                "SELECT key, value FROM index_meta WHERE key IN ('vector_dimension', 'vector_model_id')"
            ).fetchall()
        )
        stored_dim = int(meta["vector_dimension"]) if meta.get("vector_dimension", "").isdigit() else None
        total_vecs = int(conn.execute("SELECT COUNT(*) FROM vector_chunk_map").fetchone()[0])
        if not stored_dim or total_vecs == 0:
            return []

    q_emb = embedder([cleaned_q])
    if q_emb.dimension != stored_dim:
        if auto_sync_vectors:
            sync_vector_index(
                workspace,
                embed_fn=embedder,
                model_id=resolved_model_id,
                require_explicit_assignment=require_explicit_assignment,
            )
        else:
            return []

    query_blob = serialize_f32(q_emb.vectors[0])
    fetch_k = min(max(int(limit) * (3 if language else 1), int(limit)), 250)

    with lock, closing(_open_connection(db_path)) as conn:
        if not load_sqlite_vec(conn) or not _vec_table_exists(conn):
            return []
        knn_rows = conn.execute(
            """
            SELECT chunk_id, distance
            FROM vec_chunks
            WHERE embedding MATCH ? AND k = ?
            ORDER BY distance ASC
            """,
            (query_blob, fetch_k),
        ).fetchall()
        if not knn_rows:
            return []

        dist_by_id = {str(r[0]): float(r[1]) for r in knn_rows}
        placeholders = ",".join("?" for _ in knn_rows)
        sql = f"""
            SELECT chunk_id, rel_path, symbol_name, symbol_kind, language, start_line, end_line, content
            FROM ast_chunks
            WHERE chunk_id IN ({placeholders})
        """
        params: list[Any] = [str(r[0]) for r in knn_rows]
        if language:
            sql += " AND language = ?"
            params.append(language)
        chunk_map = {
            str(r[0]): r
            for r in conn.execute(sql, params).fetchall()
        }

    matches: list[VectorMatch] = []
    for cid_raw, _ in knn_rows:
        cid = str(cid_raw)
        row = chunk_map.get(cid)
        if row is None:
            continue
        dist = dist_by_id[cid]
        if not math.isfinite(dist):
            continue
        similarity = round(max(0.0, min(1.0, 1.0 - dist)), 6)
        matches.append(
            VectorMatch(
                chunk_id=cid,
                rel_path=str(row[1]),
                symbol_name=row[2],
                symbol_kind=row[3],
                language=row[4],
                start_line=int(row[5]),
                end_line=int(row[6]),
                content=str(row[7]),
                distance=round(dist, 6),
                similarity=similarity,
            )
        )
        if len(matches) >= limit:
            break
    return matches


def get_vector_stats(workspace: "Workspace") -> dict[str, Any]:
    """Devuelve estado actual del índice vectorial sin disparar escaneos ni llamadas de inferencia."""
    from .index_store import _lock_for, _open_connection, index_db_path

    available = is_sqlite_vec_available()
    db_path = index_db_path(workspace)
    if not db_path.is_file():
        return {
            "sqlite_vec_available": available,
            "table_ready": False,
            "dimension": None,
            "model_id": None,
            "indexed_vectors": 0,
        }

    with _lock_for(db_path), closing(_open_connection(db_path)) as conn:
        vec_loaded = load_sqlite_vec(conn)
        table_ready = vec_loaded and _vec_table_exists(conn)
        meta = dict(
            conn.execute(
                "SELECT key, value FROM index_meta WHERE key IN ('vector_dimension', 'vector_model_id')"
            ).fetchall()
        )
        has_map = conn.execute(
            "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'vector_chunk_map' LIMIT 1"
        ).fetchone()
        cnt = int(conn.execute("SELECT COUNT(*) FROM vector_chunk_map").fetchone()[0]) if has_map else 0

    dim_str = meta.get("vector_dimension")
    return {
        "sqlite_vec_available": available,
        "table_ready": table_ready,
        "dimension": int(dim_str) if (dim_str and dim_str.isdigit()) else None,
        "model_id": meta.get("vector_model_id"),
        "indexed_vectors": cnt,
    }
