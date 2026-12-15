"""Base de índice SQLite dedicada en `user_cache_dir` con motor diferencial y `FTS5` (`KC-06-T02`).

Cada workspace mantiene su propio archivo SQLite en `local_cache_path() / "indexes" / "<uuid>.sqlite3"`
configurado en modo WAL (`busy_timeout=5000`), completamente aislado de `kroncode.sqlite3` (`RSK-05`)
y fuera de la carpeta del repositorio del usuario.
"""

from __future__ import annotations

from collections.abc import Iterable
from contextlib import closing
from dataclasses import dataclass
import hashlib
import json
from pathlib import Path
import re
import sqlite3
from threading import RLock
import time
from typing import TYPE_CHECKING, Literal
import uuid

from apps.core.db import persistent_journal_mode
from apps.core.paths import local_cache_path
from apps.projects.services import CanonicalPathGuard

from .ast_indexer import index_file_ast
from .dependency_graph import (
    build_lookup_from_conn,
    rebuild_all_edges_in_conn,
    rebuild_source_edges_in_conn,
)
from .scanner import (
    MAX_INDEX_FILE_BYTES,
    MAX_SCAN_FILES,
    ExcludedFile,
    ScannedFile,
    WorkspaceScanner,
)
from .vector_store import load_sqlite_vec, purge_orphan_vectors_in_conn

if TYPE_CHECKING:
    from apps.projects.models import Workspace

SCHEMA_VERSION = "4"
STORM_BATCH_THRESHOLD = 250
_TOKEN_RE = re.compile(r"[\w.]+", re.UNICODE)
_PATH_SPLIT_RE = re.compile(r"[/._-]+")


def _path_search_terms(rel_path: str) -> str:
    slash_parts = [seg for seg in rel_path.split("/") if seg]
    stems = [seg.rsplit(".", 1)[0] for seg in slash_parts if "." in seg]
    subwords = [tok for tok in _PATH_SPLIT_RE.split(rel_path) if tok]
    return " ".join([rel_path, *slash_parts, *stems, *subwords])

_LOCK_GUARD = RLock()
_DB_LOCKS: dict[str, RLock] = {}


def _lock_for(db_path: Path) -> RLock:
    key = str(db_path.resolve())
    with _LOCK_GUARD:
        lock = _DB_LOCKS.get(key)
        if lock is None:
            lock = RLock()
            _DB_LOCKS[key] = lock
        return lock


def workspace_index_uuid(workspace: "Workspace") -> str:
    """UUIDv5 determinista para nombrar el archivo de índice del workspace en `user_cache_dir`."""
    raw_root = str(getattr(workspace, "root_path", "") or "")
    root_posix = Path(raw_root).expanduser().absolute().as_posix()
    pk = getattr(workspace, "pk", None)
    seed = f"kroncode:context-index:{pk if pk is not None else 'local'}:{root_posix}"
    return str(uuid.uuid5(uuid.NAMESPACE_URL, seed))


def index_db_path(workspace: "Workspace") -> Path:
    indexes_dir = local_cache_path() / "indexes"
    indexes_dir.mkdir(mode=0o700, parents=True, exist_ok=True)
    return indexes_dir / f"{workspace_index_uuid(workspace)}.sqlite3"


def _open_connection(db_path: Path) -> sqlite3.Connection:
    db_path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    conn = sqlite3.connect(db_path, timeout=5.0)
    try:
        conn.execute("PRAGMA busy_timeout=5000")
        conn.execute("PRAGMA foreign_keys=ON")
        journal = persistent_journal_mode()
        current = conn.execute("PRAGMA journal_mode").fetchone()[0]
        if str(current).lower() != journal:
            conn.execute(f"PRAGMA journal_mode={journal}")
        synchronous = "FULL" if journal == "delete" else "NORMAL"
        conn.execute(f"PRAGMA synchronous={synchronous}")
        conn.execute("PRAGMA temp_store=MEMORY")
        load_sqlite_vec(conn)
        _ensure_schema(conn)
    except Exception:
        conn.close()
        raise
    return conn


def _create_tables_sql() -> str:
    return """
        CREATE TABLE IF NOT EXISTS index_meta (
            key TEXT PRIMARY KEY,
            value TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS indexed_files (
            rel_path TEXT PRIMARY KEY,
            mtime_ns INTEGER NOT NULL,
            size INTEGER NOT NULL,
            sha256 TEXT NOT NULL,
            language TEXT,
            line_count INTEGER NOT NULL DEFAULT 0,
            indexed_at REAL NOT NULL
        );

        CREATE TABLE IF NOT EXISTS privacy_blocked_files (
            rel_path TEXT PRIMARY KEY,
            mtime_ns INTEGER NOT NULL,
            size INTEGER NOT NULL,
            rule_id TEXT NOT NULL,
            reason TEXT NOT NULL
        );

        CREATE VIRTUAL TABLE IF NOT EXISTS files_fts USING fts5(
            rel_path UNINDEXED,
            path_terms,
            content,
            tokenize="unicode61 tokenchars '_.'"
        );

        CREATE TABLE IF NOT EXISTS code_symbols (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            rel_path TEXT NOT NULL REFERENCES indexed_files(rel_path) ON DELETE CASCADE,
            name TEXT NOT NULL,
            qualified_name TEXT NOT NULL,
            kind TEXT NOT NULL,
            language TEXT,
            signature TEXT NOT NULL,
            parent_name TEXT,
            start_line INTEGER NOT NULL,
            end_line INTEGER NOT NULL,
            docstring TEXT,
            metadata_json TEXT NOT NULL DEFAULT '{}'
        );
        CREATE INDEX IF NOT EXISTS idx_code_symbols_path ON code_symbols(rel_path, start_line);
        CREATE INDEX IF NOT EXISTS idx_code_symbols_name ON code_symbols(name COLLATE NOCASE);
        CREATE INDEX IF NOT EXISTS idx_code_symbols_kind ON code_symbols(kind);

        CREATE TABLE IF NOT EXISTS ast_chunks (
            chunk_id TEXT PRIMARY KEY,
            rel_path TEXT NOT NULL REFERENCES indexed_files(rel_path) ON DELETE CASCADE,
            chunk_index INTEGER NOT NULL,
            symbol_name TEXT,
            symbol_kind TEXT,
            language TEXT,
            start_line INTEGER NOT NULL,
            end_line INTEGER NOT NULL,
            content_sha256 TEXT NOT NULL,
            content TEXT NOT NULL
        );
        CREATE INDEX IF NOT EXISTS idx_ast_chunks_path ON ast_chunks(rel_path, chunk_index);
        CREATE INDEX IF NOT EXISTS idx_ast_chunks_sha ON ast_chunks(content_sha256);

        CREATE TABLE IF NOT EXISTS raw_module_refs (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            source_path TEXT NOT NULL REFERENCES indexed_files(rel_path) ON DELETE CASCADE,
            raw_specifier TEXT NOT NULL,
            edge_kind TEXT NOT NULL,
            imported_symbols TEXT NOT NULL DEFAULT '',
            line_number INTEGER NOT NULL DEFAULT 1
        );
        CREATE INDEX IF NOT EXISTS idx_raw_refs_source ON raw_module_refs(source_path);

        CREATE TABLE IF NOT EXISTS module_edges (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            source_path TEXT NOT NULL REFERENCES indexed_files(rel_path) ON DELETE CASCADE,
            target_path TEXT REFERENCES indexed_files(rel_path) ON DELETE SET NULL,
            raw_specifier TEXT NOT NULL,
            edge_kind TEXT NOT NULL,
            imported_symbols TEXT NOT NULL DEFAULT '',
            line_number INTEGER NOT NULL DEFAULT 1
        );
        CREATE INDEX IF NOT EXISTS idx_module_edges_source ON module_edges(source_path);
        CREATE INDEX IF NOT EXISTS idx_module_edges_target ON module_edges(target_path);
        CREATE INDEX IF NOT EXISTS idx_module_edges_kind ON module_edges(edge_kind);

        CREATE TABLE IF NOT EXISTS vector_chunk_map (
            chunk_id TEXT PRIMARY KEY,
            rel_path TEXT NOT NULL,
            content_sha256 TEXT NOT NULL,
            updated_at REAL NOT NULL
        );
        CREATE INDEX IF NOT EXISTS idx_vector_chunk_path ON vector_chunk_map(rel_path);
        CREATE INDEX IF NOT EXISTS idx_vector_chunk_sha ON vector_chunk_map(content_sha256);

        CREATE TABLE IF NOT EXISTS vector_hash_cache (
            content_sha256 TEXT PRIMARY KEY,
            embedding BLOB NOT NULL
        );
    """


def _ensure_schema(conn: sqlite3.Connection) -> None:
    conn.executescript(_create_tables_sql())
    row = conn.execute("SELECT value FROM index_meta WHERE key = 'schema_version'").fetchone()
    if row is None or row[0] != SCHEMA_VERSION:
        try:
            conn.execute("DROP TABLE IF EXISTS vec_chunks")
        except sqlite3.OperationalError:
            pass
        conn.executescript(
            """
            DROP TABLE IF EXISTS vector_chunk_map;
            DROP TABLE IF EXISTS vector_hash_cache;
            DROP TABLE IF EXISTS module_edges;
            DROP TABLE IF EXISTS raw_module_refs;
            DROP TABLE IF EXISTS ast_chunks;
            DROP TABLE IF EXISTS code_symbols;
            DROP TABLE IF EXISTS files_fts;
            DELETE FROM indexed_files;
            DELETE FROM privacy_blocked_files;
            DELETE FROM index_meta;
            """
            + _create_tables_sql()
        )
        conn.execute(
            "INSERT INTO index_meta(key, value) VALUES ('schema_version', ?)",
            (SCHEMA_VERSION,),
        )
        conn.commit()


def _upsert_file_ast(
    conn: sqlite3.Connection,
    rel_path: str,
    content: str,
    language: str | None,
    *,
    is_update: bool,
) -> bool:
    """Extrae y persiste símbolos AST, chunks y referencias crudas de un archivo.

    Devuelve `True` si el archivo tenía o pasa a tener símbolos `endpoint` (lo que requiere
    re-resolver las llamadas cliente -> endpoint del workspace).
    """
    had_endpoints = False
    if is_update:
        had_endpoints = (
            conn.execute(
                "SELECT 1 FROM code_symbols WHERE rel_path = ? AND kind = 'endpoint' LIMIT 1",
                (rel_path,),
            ).fetchone()
            is not None
        )
        conn.execute("DELETE FROM code_symbols WHERE rel_path = ?", (rel_path,))
        conn.execute("DELETE FROM ast_chunks WHERE rel_path = ?", (rel_path,))
        conn.execute("DELETE FROM raw_module_refs WHERE source_path = ?", (rel_path,))

    ast_res = index_file_ast(rel_path, content, language=language)

    if ast_res.symbols:
        conn.executemany(
            """
            INSERT INTO code_symbols(
                rel_path, name, qualified_name, kind, language, signature,
                parent_name, start_line, end_line, docstring, metadata_json
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            [
                (
                    s.rel_path,
                    s.name,
                    s.qualified_name,
                    s.kind,
                    s.language,
                    s.signature,
                    s.parent_name,
                    s.start_line,
                    s.end_line,
                    s.docstring,
                    json.dumps(s.metadata, ensure_ascii=False, sort_keys=True) if s.metadata else "{}",
                )
                for s in ast_res.symbols
            ],
        )

    if ast_res.chunks:
        conn.executemany(
            """
            INSERT INTO ast_chunks(
                chunk_id, rel_path, chunk_index, symbol_name, symbol_kind,
                language, start_line, end_line, content_sha256, content
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            [
                (
                    c.chunk_id,
                    c.rel_path,
                    c.chunk_index,
                    c.symbol_name,
                    c.symbol_kind,
                    c.language,
                    c.start_line,
                    c.end_line,
                    c.content_sha256,
                    c.content,
                )
                for c in ast_res.chunks
            ],
        )

    if ast_res.references:
        conn.executemany(
            """
            INSERT INTO raw_module_refs(source_path, raw_specifier, edge_kind, imported_symbols, line_number)
            VALUES (?, ?, ?, ?, ?)
            """,
            [
                (
                    r.source_path,
                    r.raw_specifier,
                    r.edge_kind,
                    ",".join(r.imported_symbols),
                    r.line_number,
                )
                for r in ast_res.references
            ],
        )

    now_has_endpoints = any(s.kind == "endpoint" for s in ast_res.symbols)
    return had_endpoints or now_has_endpoints


def _ignore_files_fingerprint(root: Path, rel_paths: Iterable[str]) -> str:
    digest = hashlib.sha256()
    for rel in sorted(set(rel_paths)):
        candidate = root / Path(rel)
        try:
            st = candidate.stat()
            digest.update(f"{rel}:{st.st_mtime_ns}:{st.st_size}\n".encode("utf-8"))
        except OSError:
            digest.update(f"{rel}:missing\n".encode("utf-8"))
    return digest.hexdigest()


@dataclass(frozen=True, slots=True)
class SyncReport:
    db_path: str
    added: int
    updated: int
    deleted: int
    unchanged: int
    metadata_only: int
    blocked_privacy: int
    total_indexed: int
    elapsed_ms: float

    @property
    def reprocessed(self) -> int:
        return self.added + self.updated


@dataclass(frozen=True, slots=True)
class FTSMatch:
    rel_path: str
    score: float
    snippet: str
    line_number: int
    language: str | None
    sha256: str


def _line_count(text: str) -> int:
    if not text:
        return 0
    return text.count("\n") + (0 if text.endswith("\n") else 1)


def sync_workspace_index(
    workspace: "Workspace",
    *,
    max_file_bytes: int = MAX_INDEX_FILE_BYTES,
    max_files: int = MAX_SCAN_FILES,
) -> SyncReport:
    """Sincroniza diferencialmente todo el workspace contra su SQLite de índice en `user_cache_dir`."""
    started = time.perf_counter()
    root = CanonicalPathGuard.workspace_root(workspace)
    db_path = index_db_path(workspace)
    lock = _lock_for(db_path)

    with lock, closing(_open_connection(db_path)) as conn:
        existing_rows = conn.execute(
            "SELECT rel_path, mtime_ns, size, sha256 FROM indexed_files"
        ).fetchall()
        existing: dict[str, tuple[int, int, str]] = {
            row[0]: (int(row[1]), int(row[2]), str(row[3])) for row in existing_rows
        }

        blocked_rows = conn.execute(
            "SELECT rel_path, mtime_ns, size, rule_id, reason FROM privacy_blocked_files"
        ).fetchall()
        known_blocked: dict[str, tuple[int, int, str, str]] = {
            row[0]: (int(row[1]), int(row[2]), str(row[3]), str(row[4]))
            for row in blocked_rows
            if int(row[1]) > 0
        }

        meta_map = dict(conn.execute("SELECT key, value FROM index_meta").fetchall())
        stored_ignore_list = [item for item in (meta_map.get("ignore_files") or "").split("\n") if item]
        stored_ignore_fp = meta_map.get("ignore_fingerprint") or ""
        fast_path_valid = (
            bool(existing or known_blocked)
            and _ignore_files_fingerprint(root, stored_ignore_list) == stored_ignore_fp
        )

        scanner = WorkspaceScanner(
            workspace,
            max_file_bytes=max_file_bytes,
            max_files=max_files,
            inspect_content_privacy=True,
        )
        scan = scanner.scan(
            known_files=existing if fast_path_valid else None,
            known_blocked=known_blocked if fast_path_valid else None,
        )

        # Si apareció o desapareció un `.gitignore`/`.kronignore` en subdirectorios durante el fast-path, reescanear limpio.
        new_ignore_fp = _ignore_files_fingerprint(root, scan.ignore_files)
        if fast_path_valid and (scan.ignore_files != stored_ignore_list or new_ignore_fp != stored_ignore_fp):
            scan = scanner.scan(known_files=None, known_blocked=None)
            new_ignore_fp = _ignore_files_fingerprint(root, scan.ignore_files)

        seen_paths: set[str] = {item.rel_path for item in scan.files}
        removed_paths = set(existing) - seen_paths
        new_blocked_tuples = {
            (blk.rel_path, blk.mtime_ns, blk.size_bytes, blk.rule_id, blk.reason)
            for blk in scan.excluded_privacy
        }
        old_blocked_tuples = set(blocked_rows)
        needs_write = (
            any(item.content is not None for item in scan.files)
            or bool(removed_paths)
            or new_blocked_tuples != old_blocked_tuples
            or new_ignore_fp != stored_ignore_fp
            or "last_sync_ns" not in meta_map
        )

        if not needs_write:
            # Cero cambios reales en archivos, bloqueos ni reglas: evitamos ensuciar el WAL en disco.
            elapsed_ms = round((time.perf_counter() - started) * 1000.0, 3)
            return SyncReport(
                db_path=str(db_path),
                added=0,
                updated=0,
                deleted=0,
                unchanged=len(seen_paths),
                metadata_only=0,
                blocked_privacy=scan.stats.blocked_by_privacy,
                total_indexed=len(seen_paths),
                elapsed_ms=elapsed_ms,
            )

        added = 0
        updated = 0
        unchanged = 0
        metadata_only = 0
        now_ts = time.time()
        changed_ast_paths: list[str] = []
        endpoints_touched = False

        with conn:
            for item in scan.files:
                prev = existing.get(item.rel_path)
                if item.content is None and prev is not None:
                    # Vino del fast-path sin cambios en `mtime_ns` ni `size`.
                    unchanged += 1
                    continue

                assert item.content is not None and item.sha256 is not None
                if prev is None:
                    conn.execute(
                        """
                        INSERT INTO indexed_files(rel_path, mtime_ns, size, sha256, language, line_count, indexed_at)
                        VALUES (?, ?, ?, ?, ?, ?, ?)
                        """,
                        (
                            item.rel_path,
                            item.mtime_ns,
                            item.size_bytes,
                            item.sha256,
                            item.language,
                            _line_count(item.content),
                            now_ts,
                        ),
                    )
                    conn.execute(
                        "INSERT INTO files_fts(rel_path, path_terms, content) VALUES (?, ?, ?)",
                        (item.rel_path, _path_search_terms(item.rel_path), item.content),
                    )
                    if _upsert_file_ast(conn, item.rel_path, item.content, item.language, is_update=False):
                        endpoints_touched = True
                    changed_ast_paths.append(item.rel_path)
                    added += 1
                elif prev[2] == item.sha256:
                    # `touch` sin cambio real de bytes: sólo actualiza `mtime_ns`, cero reescritura en FTS5 ni AST.
                    conn.execute(
                        "UPDATE indexed_files SET mtime_ns = ?, size = ? WHERE rel_path = ?",
                        (item.mtime_ns, item.size_bytes, item.rel_path),
                    )
                    metadata_only += 1
                else:
                    conn.execute(
                        """
                        UPDATE indexed_files
                        SET mtime_ns = ?, size = ?, sha256 = ?, language = ?, line_count = ?, indexed_at = ?
                        WHERE rel_path = ?
                        """,
                        (
                            item.mtime_ns,
                            item.size_bytes,
                            item.sha256,
                            item.language,
                            _line_count(item.content),
                            now_ts,
                            item.rel_path,
                        ),
                    )
                    conn.execute("DELETE FROM files_fts WHERE rel_path = ?", (item.rel_path,))
                    conn.execute(
                        "INSERT INTO files_fts(rel_path, path_terms, content) VALUES (?, ?, ?)",
                        (item.rel_path, _path_search_terms(item.rel_path), item.content),
                    )
                    if _upsert_file_ast(conn, item.rel_path, item.content, item.language, is_update=True):
                        endpoints_touched = True
                    changed_ast_paths.append(item.rel_path)
                    updated += 1

            for dead in removed_paths:
                conn.execute("DELETE FROM indexed_files WHERE rel_path = ?", (dead,))
                conn.execute("DELETE FROM files_fts WHERE rel_path = ?", (dead,))
            deleted = len(removed_paths)

            if added > 0 or deleted > 0 or endpoints_touched:
                rebuild_all_edges_in_conn(conn)
            elif changed_ast_paths:
                lookup = build_lookup_from_conn(conn)
                rebuild_source_edges_in_conn(conn, lookup, changed_ast_paths)

            if updated > 0 or deleted > 0:
                purge_orphan_vectors_in_conn(conn, vec_loaded=True)

            conn.execute("DELETE FROM privacy_blocked_files")
            for blk in scan.excluded_privacy:
                conn.execute(
                    """
                    INSERT OR REPLACE INTO privacy_blocked_files(rel_path, mtime_ns, size, rule_id, reason)
                    VALUES (?, ?, ?, ?, ?)
                    """,
                    (blk.rel_path, blk.mtime_ns, blk.size_bytes, blk.rule_id, blk.reason),
                )

            conn.executemany(
                "INSERT OR REPLACE INTO index_meta(key, value) VALUES (?, ?)",
                [
                    ("workspace_root", str(root)),
                    ("ignore_files", "\n".join(scan.ignore_files)),
                    ("ignore_fingerprint", new_ignore_fp),
                    ("last_sync_ns", str(time.time_ns())),
                ],
            )

        total_indexed = len(seen_paths)

    elapsed_ms = round((time.perf_counter() - started) * 1000.0, 3)
    return SyncReport(
        db_path=str(db_path),
        added=added,
        updated=updated,
        deleted=deleted,
        unchanged=unchanged,
        metadata_only=metadata_only,
        blocked_privacy=scan.stats.blocked_by_privacy,
        total_indexed=total_indexed,
        elapsed_ms=elapsed_ms,
    )


def sync_paths(
    workspace: "Workspace",
    rel_paths: Iterable[str],
    *,
    max_file_bytes: int = MAX_INDEX_FILE_BYTES,
) -> SyncReport:
    """Actualiza incrementalmente un lote de rutas modificadas (ej. desde `watchdog`)."""
    cleaned: list[str] = []
    seen: set[str] = set()
    for raw in rel_paths:
        norm = str(raw or "").strip().replace("\\", "/").lstrip("/")
        while norm.startswith("./"):
            norm = norm[2:]
        norm = norm.rstrip("/")
        if not norm or norm in seen:
            continue
        seen.add(norm)
        cleaned.append(norm)

    if not cleaned:
        db_path = index_db_path(workspace)
        with _lock_for(db_path), closing(_open_connection(db_path)) as conn:
            total = conn.execute("SELECT COUNT(*) FROM indexed_files").fetchone()[0]
            blocked_cnt = conn.execute("SELECT COUNT(*) FROM privacy_blocked_files").fetchone()[0]
        return SyncReport(str(db_path), 0, 0, 0, total, 0, blocked_cnt, total, 0.0)

    # Si cambió un archivo de reglas o hubo una tormenta de rutas (ej. `git checkout`), sincronizar completo.
    if len(cleaned) > STORM_BATCH_THRESHOLD or any(
        Path(p).name.casefold() in {".gitignore", ".kronignore"} for p in cleaned
    ):
        return sync_workspace_index(workspace, max_file_bytes=max_file_bytes)

    db_path = index_db_path(workspace)
    lock = _lock_for(db_path)

    with lock:
        with closing(_open_connection(db_path)) as conn:
            initialized = conn.execute(
                "SELECT 1 FROM index_meta WHERE key = 'last_sync_ns'"
            ).fetchone()
        if initialized is None:
            return sync_workspace_index(workspace, max_file_bytes=max_file_bytes)

        started = time.perf_counter()
        scanner = WorkspaceScanner(
            workspace,
            max_file_bytes=max_file_bytes,
            inspect_content_privacy=True,
        )
        added = 0
        updated = 0
        deleted = 0
        unchanged = 0
        metadata_only = 0
        now_ts = time.time()
        changed_ast_paths: list[str] = []
        endpoints_touched = False

        with closing(_open_connection(db_path)) as conn:
            with conn:
                for rel in cleaned:
                    scanned_file, blocked_file = _inspect_path_safe(scanner, rel)
                    if scanned_file is None:
                        # Pudo borrarse un archivo o una carpeta completa, o pasar a estar bloqueado/ignorado.
                        prefix_like = rel.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "/%"
                        to_remove = [
                            row[0]
                            for row in conn.execute(
                                "SELECT rel_path FROM indexed_files WHERE rel_path = ? OR rel_path LIKE ? ESCAPE '\\'",
                                (rel, prefix_like),
                            ).fetchall()
                        ]
                        for dead in to_remove:
                            conn.execute("DELETE FROM indexed_files WHERE rel_path = ?", (dead,))
                            conn.execute("DELETE FROM files_fts WHERE rel_path = ?", (dead,))
                        deleted += len(to_remove)

                        conn.execute(
                            "DELETE FROM privacy_blocked_files WHERE rel_path = ? OR rel_path LIKE ? ESCAPE '\\'",
                            (rel, prefix_like),
                        )
                        if blocked_file is not None:
                            conn.execute(
                                """
                                INSERT OR REPLACE INTO privacy_blocked_files(rel_path, mtime_ns, size, rule_id, reason)
                                VALUES (?, ?, ?, ?, ?)
                                """,
                                (
                                    blocked_file.rel_path,
                                    blocked_file.mtime_ns,
                                    blocked_file.size_bytes,
                                    blocked_file.rule_id,
                                    blocked_file.reason,
                                ),
                            )
                        continue

                    conn.execute("DELETE FROM privacy_blocked_files WHERE rel_path = ?", (scanned_file.rel_path,))
                    prev = conn.execute(
                        "SELECT mtime_ns, size, sha256 FROM indexed_files WHERE rel_path = ?",
                        (scanned_file.rel_path,),
                    ).fetchone()
                    assert scanned_file.content is not None and scanned_file.sha256 is not None

                    if prev is None:
                        conn.execute(
                            """
                            INSERT INTO indexed_files(rel_path, mtime_ns, size, sha256, language, line_count, indexed_at)
                            VALUES (?, ?, ?, ?, ?, ?, ?)
                            """,
                            (
                                scanned_file.rel_path,
                                scanned_file.mtime_ns,
                                scanned_file.size_bytes,
                                scanned_file.sha256,
                                scanned_file.language,
                                _line_count(scanned_file.content),
                                now_ts,
                            ),
                        )
                        conn.execute(
                            "INSERT INTO files_fts(rel_path, path_terms, content) VALUES (?, ?, ?)",
                            (
                                scanned_file.rel_path,
                                _path_search_terms(scanned_file.rel_path),
                                scanned_file.content,
                            ),
                        )
                        if _upsert_file_ast(
                            conn,
                            scanned_file.rel_path,
                            scanned_file.content,
                            scanned_file.language,
                            is_update=False,
                        ):
                            endpoints_touched = True
                        changed_ast_paths.append(scanned_file.rel_path)
                        added += 1
                    elif str(prev[2]) == scanned_file.sha256:
                        if int(prev[0]) != scanned_file.mtime_ns or int(prev[1]) != scanned_file.size_bytes:
                            conn.execute(
                                "UPDATE indexed_files SET mtime_ns = ?, size = ? WHERE rel_path = ?",
                                (scanned_file.mtime_ns, scanned_file.size_bytes, scanned_file.rel_path),
                            )
                            metadata_only += 1
                        else:
                            unchanged += 1
                    else:
                        conn.execute(
                            """
                            UPDATE indexed_files
                            SET mtime_ns = ?, size = ?, sha256 = ?, language = ?, line_count = ?, indexed_at = ?
                            WHERE rel_path = ?
                            """,
                            (
                                scanned_file.mtime_ns,
                                scanned_file.size_bytes,
                                scanned_file.sha256,
                                scanned_file.language,
                                _line_count(scanned_file.content),
                                now_ts,
                                scanned_file.rel_path,
                            ),
                        )
                        conn.execute("DELETE FROM files_fts WHERE rel_path = ?", (scanned_file.rel_path,))
                        conn.execute(
                            "INSERT INTO files_fts(rel_path, path_terms, content) VALUES (?, ?, ?)",
                            (
                                scanned_file.rel_path,
                                _path_search_terms(scanned_file.rel_path),
                                scanned_file.content,
                            ),
                        )
                        if _upsert_file_ast(
                            conn,
                            scanned_file.rel_path,
                            scanned_file.content,
                            scanned_file.language,
                            is_update=True,
                        ):
                            endpoints_touched = True
                        changed_ast_paths.append(scanned_file.rel_path)
                        updated += 1

                if added > 0 or deleted > 0 or endpoints_touched:
                    rebuild_all_edges_in_conn(conn)
                elif changed_ast_paths:
                    lookup = build_lookup_from_conn(conn)
                    rebuild_source_edges_in_conn(conn, lookup, changed_ast_paths)

                if updated > 0 or deleted > 0:
                    purge_orphan_vectors_in_conn(conn, vec_loaded=True)

                conn.execute(
                    "INSERT OR REPLACE INTO index_meta(key, value) VALUES ('last_sync_ns', ?)",
                    (str(time.time_ns()),),
                )

            total_indexed = conn.execute("SELECT COUNT(*) FROM indexed_files").fetchone()[0]
            blocked_count = conn.execute("SELECT COUNT(*) FROM privacy_blocked_files").fetchone()[0]

    elapsed_ms = round((time.perf_counter() - started) * 1000.0, 3)
    return SyncReport(
        db_path=str(db_path),
        added=added,
        updated=updated,
        deleted=deleted,
        unchanged=unchanged,
        metadata_only=metadata_only,
        blocked_privacy=blocked_count,
        total_indexed=total_indexed,
        elapsed_ms=elapsed_ms,
    )


def _inspect_path_safe(
    scanner: WorkspaceScanner, rel_path: str
) -> tuple[ScannedFile | None, ExcludedFile | None]:
    return scanner.inspect_single_path(rel_path)


def build_fts_query(
    raw_query: str,
    *,
    operator: Literal["AND", "OR"] = "AND",
    prefix_last: bool = False,
) -> tuple[str, list[str]]:
    """Construye una expresión `FTS5` a prueba de inyección/errores de sintaxis."""
    tokens = [tok for tok in _TOKEN_RE.findall(raw_query or "") if tok.strip(".")]
    if not tokens:
        return "", []
    joiner = f" {operator} "
    parts: list[str] = []
    for idx, token in enumerate(tokens):
        escaped = token.replace('"', '""')
        if prefix_last and idx == len(tokens) - 1:
            parts.append(f'"{escaped}"*')
        else:
            parts.append(f'"{escaped}"')
    return joiner.join(parts), tokens


def _locate_line_number(content: str, tokens: list[str]) -> int:
    if not content or not tokens:
        return 1
    lowered = content.casefold()
    best_pos: int | None = None
    for tok in tokens:
        pos = lowered.find(tok.casefold())
        if pos >= 0 and (best_pos is None or pos < best_pos):
            best_pos = pos
    if best_pos is None:
        return 1
    return content.count("\n", 0, best_pos) + 1


def search_fts(
    workspace: "Workspace",
    query: str,
    *,
    limit: int = 30,
    language: str | None = None,
    operator: Literal["AND", "OR"] = "AND",
    prefix_last: bool = False,
    auto_sync_if_missing: bool = True,
) -> list[FTSMatch]:
    """Ejecuta búsqueda léxica BM25 sobre `FTS5` devolviendo snippets contextuales y línea."""
    fts_expr, tokens = build_fts_query(query, operator=operator, prefix_last=prefix_last)
    if not fts_expr or limit <= 0:
        return []

    db_path = index_db_path(workspace)
    if not db_path.is_file():
        if not auto_sync_if_missing:
            return []
        sync_workspace_index(workspace)

    sql = """
        SELECT
            f.rel_path,
            f.language,
            f.sha256,
            -bm25(files_fts, 0.0, 5.0, 1.0) AS score,
            snippet(files_fts, 2, '«', '»', '…', 18) AS ctx_snippet,
            files_fts.content
        FROM files_fts
        JOIN indexed_files AS f ON f.rel_path = files_fts.rel_path
        WHERE files_fts MATCH ?
    """
    params: list[object] = [fts_expr]
    if language:
        sql += " AND f.language = ?"
        params.append(language)
    sql += " ORDER BY bm25(files_fts, 0.0, 5.0, 1.0) ASC, f.rel_path ASC LIMIT ?"
    params.append(int(limit))

    lock = _lock_for(db_path)
    with lock, closing(_open_connection(db_path)) as conn:
        rows = conn.execute(sql, params).fetchall()

    results: list[FTSMatch] = []
    for rel_path, lang, sha, raw_score, ctx_snippet, full_content in rows:
        line_no = _locate_line_number(str(full_content or ""), tokens)
        results.append(
            FTSMatch(
                rel_path=str(rel_path),
                score=round(max(0.0, float(raw_score or 0.0)), 8),
                snippet=str(ctx_snippet or "").strip(),
                line_number=line_no,
                language=lang,
                sha256=str(sha),
            )
        )
    return results


def get_index_stats(workspace: "Workspace") -> dict:
    """Devuelve contadores actuales del índice SQLite sin disparar un escaneo en disco."""
    db_path = index_db_path(workspace)
    if not db_path.is_file():
        return {
            "exists": False,
            "db_path": str(db_path),
            "indexed_files": 0,
            "blocked_by_privacy": 0,
            "code_symbols": 0,
            "ast_chunks": 0,
            "module_edges": 0,
            "vector_chunks": 0,
            "vector_dimension": None,
            "last_sync_ns": None,
        }
    with _lock_for(db_path), closing(_open_connection(db_path)) as conn:
        indexed_cnt = conn.execute("SELECT COUNT(*) FROM indexed_files").fetchone()[0]
        blocked_cnt = conn.execute("SELECT COUNT(*) FROM privacy_blocked_files").fetchone()[0]
        symbols_cnt = conn.execute("SELECT COUNT(*) FROM code_symbols").fetchone()[0]
        chunks_cnt = conn.execute("SELECT COUNT(*) FROM ast_chunks").fetchone()[0]
        edges_cnt = conn.execute("SELECT COUNT(*) FROM module_edges WHERE target_path IS NOT NULL").fetchone()[0]
        vec_cnt = conn.execute("SELECT COUNT(*) FROM vector_chunk_map").fetchone()[0]
        dim_row = conn.execute("SELECT value FROM index_meta WHERE key = 'vector_dimension'").fetchone()
        row = conn.execute("SELECT value FROM index_meta WHERE key = 'last_sync_ns'").fetchone()
    return {
        "exists": True,
        "db_path": str(db_path),
        "indexed_files": int(indexed_cnt),
        "blocked_by_privacy": int(blocked_cnt),
        "code_symbols": int(symbols_cnt),
        "ast_chunks": int(chunks_cnt),
        "module_edges": int(edges_cnt),
        "vector_chunks": int(vec_cnt),
        "vector_dimension": int(dim_row[0]) if (dim_row and str(dim_row[0]).isdigit()) else None,
        "last_sync_ns": int(row[0]) if row else None,
    }


def remove_workspace_index(workspace: "Workspace") -> None:
    """Elimina el archivo SQLite de caché del workspace y sus compañeros `-wal` / `-shm`."""
    db_path = index_db_path(workspace)
    lock = _lock_for(db_path)
    with lock:
        for suffix in ("", "-wal", "-shm", "-journal"):
            candidate = Path(str(db_path) + suffix)
            candidate.unlink(missing_ok=True)
