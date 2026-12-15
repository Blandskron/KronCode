"""Recuperador híbrido local (`FTS5` BM25 + Símbolos `AST` + `sqlite-vec` KNN) con RRF (`KC-06-T05`).

Combina tres señales complementarias proyectadas sobre `ast_chunks` mediante
**Reciprocal Rank Fusion (`RRF`)**:
1. `fts5`: coincidencia léxica exacta/BM25 para identificadores, rutas y literales.
2. `ast`: coincidencia estructural sobre definiciones de clases, métodos, funciones y endpoints.
3. `vector`: similitud semántica coseno KNN en `sqlite-vec` para consultas conceptuales.

Cuando `sqlite-vec` o el modelo de embeddings no están activos (o están bloqueados por
`workspace.local_only`), degrada de forma transparente a `AST + FTS5` sin errores (`ADR-0009`).
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Mapping, Sequence
from contextlib import closing
from dataclasses import dataclass
import re
from typing import TYPE_CHECKING, Any

from apps.inference.exceptions import InferenceError, PrivacyPolicyViolationError

from .ast_indexer import ASTChunk
from .dependency_graph import search_symbols
from .index_store import _lock_for, _open_connection, index_db_path, search_fts, sync_workspace_index
from .vector_store import (
    EmbedCallable,
    VectorMatch,
    is_sqlite_vec_available,
    resolve_workspace_embedder,
    search_vectors,
    sync_vector_index,
)

if TYPE_CHECKING:
    from apps.inference.gateway import InferenceGateway
    from apps.projects.models import Workspace

DEFAULT_RRF_K = 60
_DEFAULT_SOURCE_WEIGHTS: dict[str, float] = {
    "fts5": 1.00,
    "ast": 1.15,
    "vector": 1.10,
}

_WORD_RE = re.compile(r"[\w./:-]+", re.UNICODE)
_IDENT_RE = re.compile(r"[A-Za-z_][A-Za-z0-9_.]*")

# Palabras funcionales puras (interrogativos, artículos y preposiciones) que entorpecerían
# un `FTS5 MATCH` con operador `AND` en preguntas conceptuales en lenguaje natural.
_CONVERSATIONAL_STOPWORDS = frozenset({
    "a", "al", "como", "cómo", "con", "cual", "cuál", "cuales", "cuáles", "cuando", "cuándo",
    "de", "del", "donde", "dónde", "el", "en", "es", "esta", "está", "estas", "este", "estos",
    "hay", "la", "las", "lo", "los", "me", "mi", "no", "o", "para", "por", "que", "qué",
    "quien", "quién", "se", "si", "sí", "sin", "sobre", "son", "su", "sus", "un", "una",
    "unas", "uno", "unos", "y",
    "an", "and", "are", "at", "be", "by", "can", "do", "does", "for", "from", "how", "in",
    "into", "is", "it", "of", "on", "or", "that", "the", "this", "to", "what", "when",
    "where", "which", "who", "why", "with",
})


@dataclass(frozen=True, slots=True)
class HybridChunkHit:
    chunk_id: str
    rel_path: str
    symbol_name: str | None
    symbol_kind: str | None
    language: str | None
    start_line: int
    end_line: int
    content: str
    rrf_score: float
    sources: tuple[str, ...]
    fts_rank: int | None = None
    ast_rank: int | None = None
    vector_rank: int | None = None
    vector_distance: float | None = None


@dataclass(frozen=True, slots=True)
class HybridSearchResult:
    hits: tuple[HybridChunkHit, ...]
    vector_used: bool
    fts_candidates: int
    ast_candidates: int
    vector_candidates: int
    degraded_reason: str | None = None


def reciprocal_rank_fusion(
    ranked_lists: Mapping[str, Sequence[str]],
    *,
    k: int = DEFAULT_RRF_K,
    weights: Mapping[str, float] | None = None,
) -> list[tuple[str, float, dict[str, int]]]:
    """Fusiona múltiples rankings `1..N` mediante `sum(weight_s / (k + rank_s))`."""
    rrf_k = max(1, int(k))
    weight_map = dict(_DEFAULT_SOURCE_WEIGHTS)
    if weights:
        weight_map.update({src: float(w) for src, w in weights.items()})

    scores: dict[str, float] = defaultdict(float)
    per_source_ranks: dict[str, dict[str, int]] = defaultdict(dict)

    for source_name, items in ranked_lists.items():
        w = weight_map.get(source_name, 1.0)
        if w <= 0.0 or not items:
            continue
        seen_in_source: set[str] = set()
        rank = 0
        for item_id in items:
            if not item_id or item_id in seen_in_source:
                continue
            seen_in_source.add(item_id)
            rank += 1
            scores[item_id] += w / (rrf_k + rank)
            per_source_ranks[item_id][source_name] = rank

    fused = [
        (item_id, round(score, 8), dict(per_source_ranks[item_id]))
        for item_id, score in scores.items()
    ]
    fused.sort(
        key=lambda entry: (
            -entry[1],
            -len(entry[2]),
            min(entry[2].values()) if entry[2] else 10**9,
            entry[0],
        )
    )
    return fused


def _extract_lexical_query(raw_query: str) -> tuple[str, list[str]]:
    tokens = [tok.strip(".:/-") for tok in _WORD_RE.findall(raw_query or "")]
    tokens = [t for t in tokens if t]
    filtered = [t for t in tokens if t.casefold() not in _CONVERSATIONAL_STOPWORDS]
    chosen = filtered if filtered else tokens
    return " ".join(chosen), [t.casefold() for t in chosen]


def _load_chunks_for_paths(
    workspace: "Workspace",
    rel_paths: Sequence[str],
    language: str | None = None,
) -> dict[str, list[ASTChunk]]:
    if not rel_paths:
        return {}
    db_path = index_db_path(workspace)
    if not db_path.is_file():
        return {}

    unique_paths = list(dict.fromkeys(rel_paths))
    placeholders = ",".join("?" for _ in unique_paths)
    sql = f"""
        SELECT chunk_id, rel_path, chunk_index, symbol_name, symbol_kind,
               language, start_line, end_line, content_sha256, content
        FROM ast_chunks
        WHERE rel_path IN ({placeholders})
    """
    params: list[Any] = list(unique_paths)
    if language:
        sql += " AND language = ?"
        params.append(language)
    sql += " ORDER BY rel_path ASC, chunk_index ASC"

    with _lock_for(db_path), closing(_open_connection(db_path)) as conn:
        rows = conn.execute(sql, params).fetchall()

    grouped: dict[str, list[ASTChunk]] = defaultdict(list)
    for r in rows:
        chunk = ASTChunk(
            chunk_id=str(r[0]),
            rel_path=str(r[1]),
            chunk_index=int(r[2]),
            symbol_name=r[3],
            symbol_kind=r[4],
            language=r[5],
            start_line=int(r[6]),
            end_line=int(r[7]),
            content_sha256=str(r[8]),
            content=str(r[9]),
        )
        grouped[chunk.rel_path].append(chunk)
    return grouped


def _load_chunks_by_ids(workspace: "Workspace", chunk_ids: Sequence[str]) -> dict[str, ASTChunk]:
    if not chunk_ids:
        return {}
    db_path = index_db_path(workspace)
    if not db_path.is_file():
        return {}
    unique_ids = list(dict.fromkeys(chunk_ids))
    placeholders = ",".join("?" for _ in unique_ids)
    sql = f"""
        SELECT chunk_id, rel_path, chunk_index, symbol_name, symbol_kind,
               language, start_line, end_line, content_sha256, content
        FROM ast_chunks
        WHERE chunk_id IN ({placeholders})
    """
    with _lock_for(db_path), closing(_open_connection(db_path)) as conn:
        rows = conn.execute(sql, unique_ids).fetchall()

    return {
        str(r[0]): ASTChunk(
            chunk_id=str(r[0]),
            rel_path=str(r[1]),
            chunk_index=int(r[2]),
            symbol_name=r[3],
            symbol_kind=r[4],
            language=r[5],
            start_line=int(r[6]),
            end_line=int(r[7]),
            content_sha256=str(r[8]),
            content=str(r[9]),
        )
        for r in rows
    }


def _collect_fts_chunk_ranking(
    workspace: "Workspace",
    clean_query: str,
    lower_terms: list[str],
    *,
    candidate_k: int,
    language: str | None,
) -> list[str]:
    if not clean_query:
        return []
    fts_hits = search_fts(
        workspace,
        clean_query,
        limit=candidate_k,
        language=language,
        operator="AND",
        auto_sync_if_missing=False,
    )
    if len(fts_hits) < max(3, candidate_k // 2) and len(lower_terms) > 1:
        seen_paths = {h.rel_path for h in fts_hits}
        or_hits = search_fts(
            workspace,
            clean_query,
            limit=candidate_k,
            language=language,
            operator="OR",
            auto_sync_if_missing=False,
        )
        for h in or_hits:
            if h.rel_path not in seen_paths:
                fts_hits.append(h)
                seen_paths.add(h.rel_path)
                if len(fts_hits) >= candidate_k:
                    break

    if not fts_hits:
        return []

    chunks_by_path = _load_chunks_for_paths(workspace, [h.rel_path for h in fts_hits], language=language)
    ranked_chunk_ids: list[str] = []

    for hit in fts_hits:
        file_chunks = chunks_by_path.get(hit.rel_path, ())
        if not file_chunks:
            continue
        if len(file_chunks) == 1:
            ranked_chunk_ids.append(file_chunks[0].chunk_id)
            continue

        # Elegir hasta los 2 chunks del archivo con mayor densidad de términos y/o que contienen `hit.line_number`.
        scored: list[tuple[float, int, str]] = []
        for ch in file_chunks:
            hay = f"{ch.symbol_name or ''}\n{ch.content}".casefold()
            term_matches = sum(1.0 for tok in lower_terms if tok in hay)
            contains_line = 2.0 if (ch.start_line <= hit.line_number <= ch.end_line) else 0.0
            scored.append((term_matches + contains_line, -ch.chunk_index, ch.chunk_id))
        scored.sort(reverse=True)
        for sc, _, cid in scored[:2]:
            if sc > 0 or cid == scored[0][2]:
                ranked_chunk_ids.append(cid)

    return list(dict.fromkeys(ranked_chunk_ids))[:candidate_k]


def _collect_ast_chunk_ranking(
    workspace: "Workspace",
    raw_query: str,
    *,
    candidate_k: int,
    language: str | None,
) -> list[str]:
    idents = [
        tok.strip(".")
        for tok in _IDENT_RE.findall(raw_query or "")
        if len(tok.strip(".")) >= 3 and tok.strip(".").casefold() not in _CONVERSATIONAL_STOPWORDS
    ]
    if not idents:
        return []

    # Priorizar identificadores con pinta de símbolo (`CamelCase`, `snake_case`, `a.b`) o más específicos.
    idents_unique = list(dict.fromkeys(idents))
    idents_unique.sort(key=lambda t: (0 if ("_" in t or "." in t or any(c.isupper() for c in t)) else 1, -len(t)))

    matched_syms = []
    seen_sym_ids: set[int] = set()
    per_term_limit = max(5, candidate_k // max(1, min(len(idents_unique), 4)))

    for term in idents_unique[:6]:
        for sym in search_symbols(
            workspace,
            term,
            language=language,
            limit=per_term_limit,
            auto_sync_if_missing=False,
        ):
            if sym.id not in seen_sym_ids:
                seen_sym_ids.add(sym.id)
                matched_syms.append(sym)
                if len(matched_syms) >= candidate_k:
                    break
        if len(matched_syms) >= candidate_k:
            break

    if not matched_syms:
        return []

    chunks_by_path = _load_chunks_for_paths(workspace, [s.rel_path for s in matched_syms], language=language)
    ranked_chunk_ids: list[str] = []

    for sym in matched_syms:
        file_chunks = chunks_by_path.get(sym.rel_path, ())
        best_cid: str | None = None
        for ch in file_chunks:
            if ch.start_line <= sym.start_line <= ch.end_line:
                best_cid = ch.chunk_id
                break
            if not (ch.end_line < sym.start_line or ch.start_line > sym.end_line):
                best_cid = ch.chunk_id
        if best_cid is None and file_chunks:
            best_cid = file_chunks[0].chunk_id
        if best_cid:
            ranked_chunk_ids.append(best_cid)

    return list(dict.fromkeys(ranked_chunk_ids))[:candidate_k]


def search_hybrid(
    workspace: "Workspace",
    query: str,
    *,
    limit: int = 15,
    rrf_k: int = DEFAULT_RRF_K,
    user: Any = None,
    gateway: "InferenceGateway | None" = None,
    embed_fn: EmbedCallable | None = None,
    model_id: str | None = None,
    language: str | None = None,
    auto_sync_if_missing: bool = True,
    auto_sync_vectors: bool = True,
    require_explicit_assignment: bool = True,
    raise_on_privacy_violation: bool = False,
) -> HybridSearchResult:
    """Recuperación híbrida `RRF = FTS5 + AST + sqlite-vec` con fallback transparente a `AST + FTS5`."""
    cleaned_raw = (query or "").strip()
    if not cleaned_raw or limit <= 0:
        return HybridSearchResult(
            hits=(),
            vector_used=False,
            fts_candidates=0,
            ast_candidates=0,
            vector_candidates=0,
            degraded_reason=None,
        )

    db_path = index_db_path(workspace)
    if not db_path.is_file():
        if not auto_sync_if_missing:
            return HybridSearchResult((), False, 0, 0, 0, "index_missing")
        sync_workspace_index(workspace)

    candidate_k = min(max(int(limit) * 3, 20), 120)
    lexical_q, lower_terms = _extract_lexical_query(cleaned_raw)

    # 1. Señales locales instantáneas (0 VRAM): `FTS5` BM25 + Símbolos `AST`.
    fts_ranking = _collect_fts_chunk_ranking(
        workspace,
        lexical_q,
        lower_terms,
        candidate_k=candidate_k,
        language=language,
    )
    ast_ranking = _collect_ast_chunk_ranking(
        workspace,
        cleaned_raw,
        candidate_k=candidate_k,
        language=language,
    )

    # 2. Señal semántica vectorial (`sqlite-vec`), degradando limpiamente si no está disponible o permitida.
    vec_matches: list[VectorMatch] = []
    vector_used = False
    degraded_reason: str | None = None

    if not is_sqlite_vec_available():
        degraded_reason = "sqlite_vec_unavailable"
    else:
        try:
            embedder, resolved_model_id, skip_reason = resolve_workspace_embedder(
                workspace,
                user=user,
                gateway=gateway,
                embed_fn=embed_fn,
                model_id=model_id,
                require_explicit_assignment=require_explicit_assignment,
            )
        except PrivacyPolicyViolationError:
            if raise_on_privacy_violation:
                raise
            embedder, resolved_model_id, skip_reason = None, None, "privacy_local_only_blocked"

        if embedder is None:
            degraded_reason = skip_reason or "no_embedder"
        else:
            try:
                if auto_sync_vectors:
                    sync_rep = sync_vector_index(
                        workspace,
                        embed_fn=embedder,
                        model_id=resolved_model_id,
                        require_explicit_assignment=require_explicit_assignment,
                        auto_sync_ast_if_missing=False,
                    )
                    if not sync_rep.active:
                        degraded_reason = sync_rep.skipped_reason or "vector_sync_inactive"
                if degraded_reason is None:
                    vec_matches = search_vectors(
                        workspace,
                        cleaned_raw,
                        limit=candidate_k,
                        embed_fn=embedder,
                        model_id=resolved_model_id,
                        language=language,
                        auto_sync_vectors=False,
                        require_explicit_assignment=require_explicit_assignment,
                    )
                    if vec_matches:
                        vector_used = True
                    else:
                        degraded_reason = "empty_vector_results"
            except PrivacyPolicyViolationError:
                if raise_on_privacy_violation:
                    raise
                degraded_reason = "privacy_local_only_blocked"
            except InferenceError as exc:
                degraded_reason = f"embed_error:{exc.code}"

    vec_ranking = [m.chunk_id for m in vec_matches]
    vec_dist_by_id = {m.chunk_id: m.distance for m in vec_matches}

    # 3. Fusión RRF (`FTS5` + `AST` + `sqlite-vec`).
    fused = reciprocal_rank_fusion(
        {
            "fts5": fts_ranking,
            "ast": ast_ranking,
            "vector": vec_ranking,
        },
        k=rrf_k,
    )
    top_entries = fused[: int(limit)]
    chunk_lookup = _load_chunks_by_ids(workspace, [cid for cid, _, _ in top_entries])

    hits: list[HybridChunkHit] = []
    for cid, rrf_score, src_ranks in top_entries:
        ch = chunk_lookup.get(cid)
        if ch is None:
            continue
        ordered_sources = tuple(src for src in ("fts5", "ast", "vector") if src in src_ranks)
        hits.append(
            HybridChunkHit(
                chunk_id=ch.chunk_id,
                rel_path=ch.rel_path,
                symbol_name=ch.symbol_name,
                symbol_kind=ch.symbol_kind,
                language=ch.language,
                start_line=ch.start_line,
                end_line=ch.end_line,
                content=ch.content,
                rrf_score=rrf_score,
                sources=ordered_sources,
                fts_rank=src_ranks.get("fts5"),
                ast_rank=src_ranks.get("ast"),
                vector_rank=src_ranks.get("vector"),
                vector_distance=vec_dist_by_id.get(cid),
            )
        )

    return HybridSearchResult(
        hits=tuple(hits),
        vector_used=vector_used,
        fts_candidates=len(fts_ranking),
        ast_candidates=len(ast_ranking),
        vector_candidates=len(vec_ranking),
        degraded_reason=None if vector_used else degraded_reason,
    )
