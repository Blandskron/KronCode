"""Generador de *Repo-Map* estructural compacto y compresión incremental de conversación (`KC-06-T04`).

Combina:
1. Ranking de centralidad amortiguada (PageRank personalizado iterativo sin recursión, seguro ante
   ciclos de importación) ponderado por cercanía en `module_edges` a los archivos abiertos/mencionados
   y coincidencias léxicas con la consulta activa.
2. Renderizado jerárquico ultracompacto de rutas y firmas AST sanitizadas (cero valores literales de
   constantes o secretos) ajustado mediante búsqueda binaria exacta al presupuesto `max_map_tokens`.
3. Compresión incremental determinista de turnos antiguos de conversación (`compress_conversation_history`)
   que pliega únicamente los turnos recién desplazados fuera de la ventana activa.
"""

from __future__ import annotations

from collections import defaultdict, deque
from collections.abc import Callable, Iterable, Mapping, Sequence
from contextlib import closing
from dataclasses import dataclass
import json
from pathlib import PurePosixPath
import re
from typing import TYPE_CHECKING, Any

from apps.audit.utils import redact_secrets
from apps.inference.backends.base import estimate_tokens
from apps.inference.contracts import ChatTurn

from .dependency_graph import SymbolRecord
from .scanner import PrivacyGuard

if TYPE_CHECKING:
    from apps.projects.models import Workspace

DEFAULT_MAX_MAP_TOKENS = 1_024
DEFAULT_PAGERANK_DAMPING = 0.85
DEFAULT_PAGERANK_ITERATIONS = 40
_PAGERANK_TOLERANCE = 1e-6

_QUERY_TOKEN_RE = re.compile(r"[A-Za-z_][A-Za-z0-9_./:-]{1,}")
_DEFAULT_STR_LITERAL_RE = re.compile(
    r"""(=\s*)(?:"(?:\\.|[^"\\])+"|'(?:\\.|[^'\\])+'|`(?:\\.|[^`\\])+`)"""
)
_CODE_FENCE_RE = re.compile(r"```([A-Za-z0-9_+-]*)\n(.*?)```", re.DOTALL)
_PATH_OR_SYMBOL_HINT_RE = re.compile(
    r"(?:@[A-Za-z0-9_./-]+|\b[A-Za-z0-9_-]+(?:/[A-Za-z0-9_.-]+)+\b|\b[A-Z][A-Za-z0-9_]{2,}\b|\b[a-z_][a-z0-9_]{2,}\(\))"
)
_WHITESPACE_RE = re.compile(r"\s+")

TokenCounter = Callable[[str], int]

_BRIDGE_EDGE_KINDS = frozenset({
    "view_renders_template",
    "frontend_calls_endpoint",
    "include_urls",
    "template_url_reverse",
    "template_extends",
    "template_includes",
    "template_static",
})

_SYMBOL_BASE_WEIGHTS: dict[str, float] = {
    "class": 1.00,
    "interface": 0.98,
    "struct": 0.96,
    "trait": 0.96,
    "endpoint": 0.95,
    "enum": 0.90,
    "type": 0.88,
    "function": 0.86,
    "impl": 0.82,
    "method": 0.74,
    "sql_object": 0.72,
    "namespace": 0.68,
    "template_block": 0.58,
    "route_call": 0.54,
    "constant": 0.45,
    "css_rule": 0.42,
    "property": 0.38,
}


@dataclass(frozen=True, slots=True)
class RankedFile:
    rel_path: str
    score: float
    distance_from_focus: int | None = None


@dataclass(frozen=True, slots=True)
class RepoMapResult:
    text: str
    token_count: int
    max_map_tokens: int
    included_files: tuple[str, ...]
    included_symbols: int
    total_indexed_files: int
    ranked_files: tuple[RankedFile, ...]
    truncated: bool


@dataclass(frozen=True, slots=True)
class CompressedHistoryResult:
    summary_text: str
    kept_turns: tuple[ChatTurn, ...]
    summarized_turn_count: int
    evicted_this_step: int
    total_tokens: int

    def as_turns(self, *, summary_role: str = "system") -> list[ChatTurn]:
        """Devuelve la lista lista para inferencia anteponiendo el bloque de resumen si existe."""
        out: list[ChatTurn] = []
        if self.summary_text:
            header = "[Resumen incremental de conversación previa]\n" + self.summary_text
            out.append(ChatTurn(role=summary_role, content=header))
        out.extend(self.kept_turns)
        return out


def count_tokens(text: str, token_counter: TokenCounter | None = None) -> int:
    """Cuenta tokens usando el contador nativo del modelo o la cota conservadora `estimate_tokens`."""
    if not text:
        return 0
    if token_counter is not None:
        return max(0, int(token_counter(text)))
    return int(estimate_tokens(text))


def _clean_rel_path(raw: str) -> str:
    norm = str(raw or "").strip().replace("\\", "/").lstrip("/")
    while norm.startswith("./"):
        norm = norm[2:]
    return norm.rstrip("/")


def _is_low_signal_boilerplate(rel_path: str) -> bool:
    parts = PurePosixPath(rel_path).parts
    if "migrations" in parts:
        return True
    leaf = parts[-1].lower() if parts else ""
    return leaf in {"__init__.py", "apps.py", "admin.py"}


def sanitize_signature_for_map(signature: str, kind: str) -> str:
    """Elimina cualquier valor literal de constantes o defaults largos para impedir fugas en el Repo-Map."""
    raw = _WHITESPACE_RE.sub(" ", str(signature or "").strip())
    if not raw:
        return ""

    if kind in {"constant", "property"}:
        # Conservar únicamente identificador y anotación de tipo, jamás el valor literal asignado.
        head = raw.split("=", 1)[0].strip().rstrip(";")
        if kind == "property" and ":" in head and head.startswith(('"', "'")):
            head = head.split(":", 1)[0].strip()
        raw = head
    elif kind not in {"endpoint", "route_call", "template_block"}:
        # En funciones/métodos/clases, enmascarar literales string no vacíos en valores por defecto.
        raw = _DEFAULT_STR_LITERAL_RE.sub(r'\1"…"', raw)

    safe = redact_secrets(raw)
    if PrivacyGuard.check_content(safe).blocked:
        # Defensa en profundidad: si aún quedara un patrón sensible de alta entropía, truncar tras el nombre.
        safe = safe.split("=", 1)[0].split("(", 1)[0].strip()
        if PrivacyGuard.check_content(safe).blocked:
            return ""

    if len(safe) > 180:
        safe = safe[:179].rstrip() + "…"
    return safe


def compute_personalized_pagerank(
    nodes: Sequence[str],
    weighted_edges: Iterable[tuple[str, str, float]],
    personalization: Mapping[str, float] | None = None,
    *,
    damping: float = DEFAULT_PAGERANK_DAMPING,
    max_iterations: int = DEFAULT_PAGERANK_ITERATIONS,
    tolerance: float = _PAGERANK_TOLERANCE,
) -> dict[str, float]:
    """PageRank personalizado iterativo (sin recursión): converge con seguridad en grafos cíclicos."""
    node_list = list(dict.fromkeys(nodes))
    n_nodes = len(node_list)
    if n_nodes == 0:
        return {}
    if n_nodes == 1:
        return {node_list[0]: 1.0}

    damping = min(0.99, max(0.0, float(damping)))
    node_set = set(node_list)

    # Normalizar vector de personalización `p`.
    raw_p = {u: max(0.0, float((personalization or {}).get(u, 0.0))) for u in node_list}
    total_p = sum(raw_p.values())
    if total_p <= 0.0:
        uniform = 1.0 / n_nodes
        p_vec = {u: uniform for u in node_list}
    else:
        p_vec = {u: val / total_p for u, val in raw_p.items()}

    out_edges: dict[str, dict[str, float]] = {u: {} for u in node_list}
    for src, tgt, weight in weighted_edges:
        if src == tgt or weight <= 0.0 or src not in node_set or tgt not in node_set:
            continue
        out_edges[src][tgt] = out_edges[src].get(tgt, 0.0) + float(weight)

    out_totals: dict[str, float] = {u: sum(targets.values()) for u, targets in out_edges.items()}
    dangling_nodes = [u for u, tot in out_totals.items() if tot <= 0.0]

    # Precalcular transiciones normalizadas `src -> (tgt, prob)` para iterar en O(E).
    transitions: list[tuple[str, list[tuple[str, float]]]] = [
        (src, [(tgt, w / out_totals[src]) for tgt, w in targets.items()])
        for src, targets in out_edges.items()
        if out_totals[src] > 0.0
    ]

    scores: dict[str, float] = dict(p_vec)
    teleport_scale = 1.0 - damping

    for _ in range(max(1, int(max_iterations))):
        dangling_mass = sum(scores[u] for u in dangling_nodes)
        base_factor = teleport_scale + damping * dangling_mass
        nxt: dict[str, float] = {u: base_factor * p_vec[u] for u in node_list}

        for src, nbrs in transitions:
            src_mass = damping * scores[src]
            if src_mass <= 0.0:
                continue
            for tgt, prob in nbrs:
                nxt[tgt] += src_mass * prob

        delta = sum(abs(nxt[u] - scores[u]) for u in node_list)
        scores = nxt
        if delta < tolerance:
            break

    return scores


def _compute_undirected_distances(
    nodes: set[str],
    edges: Iterable[tuple[str, str]],
    seeds: set[str],
    *,
    max_depth: int = 3,
) -> dict[str, int]:
    valid_seeds = seeds & nodes
    if not valid_seeds:
        return {}
    adj: dict[str, list[str]] = defaultdict(list)
    for src, tgt in edges:
        if src != tgt and src in nodes and tgt in nodes:
            adj[src].append(tgt)
            adj[tgt].append(src)

    distances: dict[str, int] = {s: 0 for s in valid_seeds}
    queue: deque[tuple[str, int]] = deque((s, 0) for s in sorted(valid_seeds))
    while queue:
        curr, dist = queue.popleft()
        if dist >= max_depth:
            continue
        for nxt in adj.get(curr, ()):
            if nxt not in distances:
                distances[nxt] = dist + 1
                queue.append((nxt, dist + 1))
    return distances


def _extract_query_terms(query: str) -> tuple[set[str], set[str]]:
    exact_terms: set[str] = set()
    lower_terms: set[str] = set()
    for raw in _QUERY_TOKEN_RE.findall(query or ""):
        cleaned = raw.strip("./:-")
        if len(cleaned) < 2:
            continue
        exact_terms.add(cleaned)
        lower_terms.add(cleaned.lower())
        for sub in re.split(r"[/._:-]+", cleaned):
            if len(sub) >= 3:
                lower_terms.add(sub.lower())
    return exact_terms, lower_terms


def _load_workspace_graph_and_symbols(
    workspace: "Workspace",
    *,
    auto_sync_if_missing: bool = True,
) -> tuple[list[str], list[tuple[str, str, str, int]], dict[str, list[SymbolRecord]]]:
    from .index_store import _lock_for, _open_connection, index_db_path, sync_workspace_index

    db_path = index_db_path(workspace)
    if not db_path.is_file():
        if not auto_sync_if_missing:
            return [], [], {}
        sync_workspace_index(workspace)

    with _lock_for(db_path), closing(_open_connection(db_path)) as conn:
        nodes = [
            str(r[0])
            for r in conn.execute("SELECT rel_path FROM indexed_files ORDER BY rel_path ASC").fetchall()
        ]
        raw_edges = [
            (
                str(r[0]),
                str(r[1]),
                str(r[2]),
                len([s for s in str(r[3] or "").split(",") if s]),
            )
            for r in conn.execute(
                """
                SELECT source_path, target_path, edge_kind, imported_symbols
                FROM module_edges
                WHERE target_path IS NOT NULL
                """
            ).fetchall()
        ]
        sym_rows = conn.execute(
            """
            SELECT id, rel_path, name, qualified_name, kind, language, signature,
                   parent_name, start_line, end_line, docstring, metadata_json
            FROM code_symbols
            ORDER BY rel_path ASC, start_line ASC, id ASC
            """
        ).fetchall()

    symbols_by_file: dict[str, list[SymbolRecord]] = defaultdict(list)
    for row in sym_rows:
        try:
            meta = json.loads(row[11]) if row[11] else {}
        except ValueError:
            meta = {}
        rec = SymbolRecord(
            id=int(row[0]),
            rel_path=str(row[1]),
            name=str(row[2]),
            qualified_name=str(row[3]),
            kind=str(row[4]),
            language=row[5],
            signature=str(row[6]),
            parent_name=row[7],
            start_line=int(row[8]),
            end_line=int(row[9]),
            docstring=row[10],
            metadata=meta,
        )
        symbols_by_file[rec.rel_path].append(rec)

    return nodes, raw_edges, symbols_by_file


@dataclass(frozen=True, slots=True)
class _RenderEntry:
    priority: float
    rel_path: str
    symbol_id: int | None
    parent_symbol_id: int | None = None


def _format_symbol_line(sym: SymbolRecord, *, indent: str) -> str | None:
    clean_sig = sanitize_signature_for_map(sym.signature, sym.kind)
    if not clean_sig:
        return None
    if sym.kind == "endpoint":
        return f"{indent}[endpoint] {clean_sig}"
    if sym.kind == "route_call":
        return f"{indent}[call] {clean_sig}"
    return f"{indent}{clean_sig}"


def _render_selected_map(
    selected_entries: Iterable[_RenderEntry],
    file_rank_order: Mapping[str, int],
    symbols_by_file: Mapping[str, Sequence[SymbolRecord]],
    formatted_lines: Mapping[int, str],
) -> tuple[str, tuple[str, ...], int]:
    included_paths: set[str] = set()
    included_sym_ids: dict[str, set[int]] = defaultdict(set)

    for entry in selected_entries:
        included_paths.add(entry.rel_path)
        if entry.parent_symbol_id is not None and entry.parent_symbol_id in formatted_lines:
            included_sym_ids[entry.rel_path].add(entry.parent_symbol_id)
        if entry.symbol_id is not None and entry.symbol_id in formatted_lines:
            included_sym_ids[entry.rel_path].add(entry.symbol_id)

    if not included_paths:
        return "", (), 0

    # Ordenar rutas de salida por ruta POSIX para lectura jerárquica limpia en el prompt,
    # y devolver `included_files` ordenados por relevancia de mayor a menor para inspección.
    posix_sorted_paths = sorted(included_paths)
    rank_sorted_paths = tuple(sorted(included_paths, key=lambda p: (file_rank_order.get(p, 10**9), p)))

    out_lines: list[str] = []
    rendered_symbols = 0

    for rel in posix_sorted_paths:
        out_lines.append(f"{rel}:")
        chosen_ids = included_sym_ids.get(rel)
        if not chosen_ids:
            continue
        for sym in symbols_by_file.get(rel, ()):
            if sym.id in chosen_ids:
                line_txt = formatted_lines.get(sym.id)
                if line_txt:
                    out_lines.append(line_txt)
                    rendered_symbols += 1

    return "\n".join(out_lines), rank_sorted_paths, rendered_symbols


def build_repo_map(
    workspace: "Workspace",
    *,
    max_map_tokens: int = DEFAULT_MAX_MAP_TOKENS,
    focus_files: Iterable[str] = (),
    exclude_files: Iterable[str] = (),
    query: str = "",
    token_counter: TokenCounter | None = None,
    damping: float = DEFAULT_PAGERANK_DAMPING,
    auto_sync_if_missing: bool = True,
) -> RepoMapResult:
    """Construye un *Repo-Map* jerárquico compacto que jamás supera `max_map_tokens`."""
    nodes, raw_edges, symbols_by_file = _load_workspace_graph_and_symbols(
        workspace,
        auto_sync_if_missing=auto_sync_if_missing,
    )
    total_files = len(nodes)
    budget = max(0, int(max_map_tokens))

    if total_files == 0 or budget == 0:
        return RepoMapResult(
            text="",
            token_count=0,
            max_map_tokens=budget,
            included_files=(),
            included_symbols=0,
            total_indexed_files=total_files,
            ranked_files=(),
            truncated=bool(total_files > 0 and budget == 0),
        )

    node_set = set(nodes)
    focus_set = {_clean_rel_path(p) for p in focus_files if _clean_rel_path(p) in node_set}
    exclude_set = {_clean_rel_path(p) for p in exclude_files if _clean_rel_path(p)}
    _, lower_query_terms = _extract_query_terms(query)

    # 1. Construir aristas ponderadas (autoridad `src -> tgt` + acoplamiento inverso `tgt -> src`).
    weighted_edges: list[tuple[str, str, float]] = []
    undirected_pairs: list[tuple[str, str]] = []
    for src, tgt, edge_kind, sym_cnt in raw_edges:
        if src == tgt:
            continue
        w = 1.4 if edge_kind in _BRIDGE_EDGE_KINDS else 1.0
        if sym_cnt > 0:
            w += 0.15 * min(sym_cnt, 4)
        weighted_edges.append((src, tgt, w))
        weighted_edges.append((tgt, src, 0.5 * w))
        undirected_pairs.append((src, tgt))

    # 2. Vector de personalización por foco y coincidencias de símbolos/rutas con la consulta.
    personalization: dict[str, float] = {}
    file_query_boost: dict[str, float] = defaultdict(float)
    symbol_query_boost: dict[int, float] = defaultdict(float)

    for rel in nodes:
        prior = 0.55 if _is_low_signal_boilerplate(rel) else 1.0
        if rel in focus_set:
            prior += 14.0

        if lower_query_terms:
            p_obj = PurePosixPath(rel)
            stem_low = p_obj.stem.lower()
            rel_low = rel.lower()
            for term in lower_query_terms:
                if term == stem_low or term == p_obj.name.lower():
                    prior += 14.0
                    file_query_boost[rel] += 0.65
                elif term in rel_low:
                    prior += 5.0
                    file_query_boost[rel] += 0.25

            for sym in symbols_by_file.get(rel, ()):
                s_name_low = sym.name.lower()
                s_qual_low = sym.qualified_name.lower()
                for term in lower_query_terms:
                    if term == s_name_low or term == s_qual_low:
                        prior += 20.0
                        file_query_boost[rel] += 0.90
                        symbol_query_boost[sym.id] += 2.2
                    elif term in s_qual_low:
                        prior += 6.0
                        file_query_boost[rel] += 0.30
                        symbol_query_boost[sym.id] += 0.8

        personalization[rel] = prior

    pr_scores = compute_personalized_pagerank(
        nodes,
        weighted_edges,
        personalization,
        damping=damping,
    )
    distances = _compute_undirected_distances(node_set, undirected_pairs, focus_set, max_depth=3)

    # 3. Puntuación compuesta final por archivo.
    ranked_list: list[RankedFile] = []
    file_scores: dict[str, float] = {}
    for rel in nodes:
        dist = distances.get(rel)
        if dist == 0:
            prox_mult = 2.5
        elif dist == 1:
            prox_mult = 2.0
        elif dist == 2:
            prox_mult = 1.35
        elif dist == 3:
            prox_mult = 1.10
        else:
            prox_mult = 1.0

        q_mult = 1.0 + min(3.0, file_query_boost.get(rel, 0.0))
        final_score = round(pr_scores.get(rel, 0.0) * prox_mult * q_mult, 10)
        file_scores[rel] = final_score
        ranked_list.append(RankedFile(rel_path=rel, score=final_score, distance_from_focus=dist))

    ranked_list.sort(key=lambda item: (-item.score, item.rel_path))
    file_rank_order = {item.rel_path: idx for idx, item in enumerate(ranked_list)}

    # 4. Construir cola priorizada de elementos renderizables (cabeceras de archivo + firmas sanitizadas).
    eligible_ranked = [item for item in ranked_list if item.rel_path not in exclude_set]
    if not eligible_ranked:
        return RepoMapResult(
            text="",
            token_count=0,
            max_map_tokens=budget,
            included_files=(),
            included_symbols=0,
            total_indexed_files=total_files,
            ranked_files=tuple(ranked_list),
            truncated=False,
        )

    formatted_lines: dict[int, str] = {}
    entries: list[_RenderEntry] = []

    for rf in eligible_ranked:
        rel = rf.rel_path
        f_score = max(rf.score, 1e-9)
        # Entrada base de ruta de archivo (prioridad alta para garantizar presencia de módulos clave).
        entries.append(_RenderEntry(priority=f_score * 1.15, rel_path=rel, symbol_id=None))

        file_syms = symbols_by_file.get(rel, ())
        parent_id_by_name: dict[str, int] = {}
        for sym in file_syms:
            if sym.kind in {"class", "interface", "struct", "trait", "impl", "namespace"}:
                parent_id_by_name.setdefault(sym.qualified_name, sym.id)
                parent_id_by_name.setdefault(sym.name, sym.id)

        scored_file_syms: list[tuple[float, int, SymbolRecord, int | None]] = []
        for idx, sym in enumerate(file_syms):
            is_nested = bool(sym.parent_name and sym.kind == "method")
            indent = "    " if is_nested else "  "
            line_txt = _format_symbol_line(sym, indent=indent)
            if not line_txt:
                continue
            formatted_lines[sym.id] = line_txt

            base_w = _SYMBOL_BASE_WEIGHTS.get(sym.kind, 0.50)
            is_private = sym.name.startswith("_") and sym.name != "__init__"
            if is_private:
                base_w *= 0.20
            sym_boost = 1.0 + symbol_query_boost.get(sym.id, 0.0)
            parent_id = parent_id_by_name.get(sym.parent_name or "") if is_nested else None
            intrinsic = base_w * sym_boost * (1.0 / (1.0 + 0.01 * idx))
            scored_file_syms.append((intrinsic, idx, sym, parent_id))

        # Rendimientos decrecientes por archivo: tras incluir las clases/funciones públicas clave de un
        # módulo, reparte presupuesto hacia el resto de la arquitectura antes de listar decenas de helpers internos.
        scored_file_syms.sort(key=lambda item: (-item[0], item[1]))
        for rank_in_file, (intrinsic, _orig_idx, sym, parent_id) in enumerate(scored_file_syms):
            breadth_decay = 1.0 / (1.0 + 0.32 * (rank_in_file ** 1.3))
            entries.append(
                _RenderEntry(
                    priority=f_score * intrinsic * breadth_decay,
                    rel_path=rel,
                    symbol_id=sym.id,
                    parent_symbol_id=parent_id,
                )
            )

    entries.sort(
        key=lambda e: (
            -e.priority,
            file_rank_order.get(e.rel_path, 10**9),
            0 if e.symbol_id is None else 1,
            e.symbol_id or 0,
        )
    )

    # 5. Búsqueda binaria exacta para maximizar información sin exceder jamás `max_map_tokens`.
    lo = 1
    hi = len(entries)
    best_k = 0
    best_text = ""
    best_tokens = 0
    best_files: tuple[str, ...] = ()
    best_sym_count = 0

    while lo <= hi:
        mid = (lo + hi) // 2
        cand_text, cand_files, cand_syms = _render_selected_map(
            entries[:mid],
            file_rank_order,
            symbols_by_file,
            formatted_lines,
        )
        cand_tokens = count_tokens(cand_text, token_counter)
        if cand_tokens <= budget:
            best_k = mid
            best_text = cand_text
            best_tokens = cand_tokens
            best_files = cand_files
            best_sym_count = cand_syms
            lo = mid + 1
        else:
            hi = mid - 1

    # Salvaguarda final por si un tokenizador personalizado presentara una fusión BPE no monótona.
    while best_k > 0 and best_tokens > budget:
        best_k -= 1
        if best_k == 0:
            best_text, best_files, best_sym_count, best_tokens = "", (), 0, 0
            break
        best_text, best_files, best_sym_count = _render_selected_map(
            entries[:best_k],
            file_rank_order,
            symbols_by_file,
            formatted_lines,
        )
        best_tokens = count_tokens(best_text, token_counter)

    truncated = best_k < len(entries)
    return RepoMapResult(
        text=best_text,
        token_count=best_tokens,
        max_map_tokens=budget,
        included_files=best_files,
        included_symbols=best_sym_count,
        total_indexed_files=total_files,
        ranked_files=tuple(ranked_list),
        truncated=truncated,
    )


# ---------------------------------------------------------------------------
# Compresión y Resumen Incremental de Turnos Antiguos de Conversación
# ---------------------------------------------------------------------------


def _coerce_chat_turn(raw: ChatTurn | Mapping[str, Any]) -> ChatTurn:
    if isinstance(raw, ChatTurn):
        return raw
    return ChatTurn(
        role=str(raw.get("role") or "user"),
        content=str(raw.get("content") or ""),
    )


def _summarize_single_turn(turn: ChatTurn) -> str:
    """Sintetiza de forma determinista y sin secretos un turno antiguo desplazado del historial."""
    raw_text = redact_secrets(turn.text or "")
    if not raw_text.strip():
        return ""

    # Sustituir bloques de código extensos por marcadores compactos conservando el lenguaje y nº de líneas.
    def _replace_fence(match: re.Match[str]) -> str:
        lang = (match.group(1) or "código").strip()
        line_cnt = max(1, len(match.group(2).splitlines()))
        return f"[{lang}: {line_cnt} líneas]"

    without_code = _CODE_FENCE_RE.sub(_replace_fence, raw_text)
    hints = list(dict.fromkeys(_PATH_OR_SYMBOL_HINT_RE.findall(raw_text)))[:5]

    compact = _WHITESPACE_RE.sub(" ", without_code).strip()
    if len(compact) > 180:
        compact = compact[:177].rstrip() + "…"

    role_tag = {"user": "Usuario", "assistant": "Asistente", "tool": "Herramienta"}.get(
        turn.role, turn.role.capitalize()
    )
    hint_suffix = f" (refs: {', '.join(hints)})" if hints and not all(h in compact for h in hints) else ""
    return f"- {role_tag}: {compact}{hint_suffix}"


def _fit_summary_lines_to_budget(
    lines: list[str],
    max_summary_tokens: int,
    token_counter: TokenCounter | None,
) -> str:
    if max_summary_tokens <= 0 or not lines:
        return ""

    header_cost = count_tokens("[Resumen incremental de conversación previa]\n", token_counter)
    usable = max(0, max_summary_tokens - header_cost)
    if usable <= 0:
        return ""

    # Conservar las viñetas más recientes si el resumen acumulado supera su presupuesto.
    kept_rev: list[str] = []
    for bullet in reversed(lines):
        candidate_list = list(reversed([*kept_rev, bullet]))
        cand_txt = "\n".join(candidate_list)
        if count_tokens(cand_txt, token_counter) <= usable:
            kept_rev.append(bullet)
        elif not kept_rev:
            # Si ni siquiera una viñeta cabe entera, recortarla por caracteres hasta ajustarse.
            lo, hi = 1, len(bullet)
            best_slice = ""
            while lo <= hi:
                mid = (lo + hi) // 2
                piece = bullet[:mid].rstrip() + "…"
                if count_tokens(piece, token_counter) <= usable:
                    best_slice = piece
                    lo = mid + 1
                else:
                    hi = mid - 1
            if best_slice:
                kept_rev.append(best_slice)
            break
        else:
            break

    kept_rev.reverse()
    return "\n".join(kept_rev)


def compress_conversation_history(
    turns: Sequence[ChatTurn | Mapping[str, Any]],
    *,
    max_history_tokens: int,
    previous_summary: str = "",
    summarized_turn_count: int = 0,
    preserve_recent_turns: int = 4,
    token_counter: TokenCounter | None = None,
) -> CompressedHistoryResult:
    """Comprime incrementalmente turnos antiguos respetando estrictamente `max_history_tokens`.

    Los turnos con índice `< summarized_turn_count` ya están representados en `previous_summary`
    y no se reprocesan; sólo se sintetizan los turnos nuevos que salgan de la ventana reciente.
    """
    budget = max(0, int(max_history_tokens))
    normalized = [_coerce_chat_turn(t) for t in turns if _coerce_chat_turn(t).text.strip()]
    total_turns = len(normalized)
    prior_cut = max(0, min(int(summarized_turn_count), total_turns))
    clean_prev_summary = redact_secrets(previous_summary.strip()) if previous_summary else ""

    if budget == 0 or total_turns == 0:
        return CompressedHistoryResult(
            summary_text="",
            kept_turns=(),
            summarized_turn_count=prior_cut,
            evicted_this_step=0,
            total_tokens=0,
        )

    active_slice = normalized[prior_cut:]
    turn_costs = [count_tokens(t.text, token_counter) for t in active_slice]

    # Camino rápido: no había resumen previo y toda la conversación cabe íntegra.
    if not clean_prev_summary and prior_cut == 0 and sum(turn_costs) <= budget:
        return CompressedHistoryResult(
            summary_text="",
            kept_turns=tuple(normalized),
            summarized_turn_count=0,
            evicted_this_step=0,
            total_tokens=sum(turn_costs),
        )

    # Reservar margen para el resumen incremental (~25–33 % del presupuesto de historial) y el resto para turnos vivos.
    summary_reserve = min(max(32, budget // 3), 512) if budget >= 64 else (budget // 2)
    recent_budget = max(0, budget - summary_reserve)

    kept_pairs: list[tuple[int, ChatTurn, int]] = []
    used_recent = 0
    for offset in range(len(active_slice) - 1, -1, -1):
        turn = active_slice[offset]
        cost = turn_costs[offset]
        if kept_pairs and len(kept_pairs) >= max(1, preserve_recent_turns) and (used_recent + cost) > recent_budget:
            break
        if (used_recent + cost) > recent_budget and kept_pairs:
            break
        if (used_recent + cost) <= recent_budget:
            kept_pairs.append((prior_cut + offset, turn, cost))
            used_recent += cost
        else:
            break

    kept_pairs.reverse()

    # No iniciar la ventana recortada con una respuesta huérfana sin su mensaje `user` cuando hay más turnos.
    if not kept_pairs or kept_pairs[0][0] > 0:
        while len(kept_pairs) > 1 and kept_pairs[0][1].role in {"assistant", "tool"}:
            _, _, dropped_cost = kept_pairs.pop(0)
            used_recent -= dropped_cost

    new_cutoff = kept_pairs[0][0] if kept_pairs else total_turns
    newly_evicted = normalized[prior_cut:new_cutoff]

    summary_lines = [line.strip() for line in clean_prev_summary.splitlines() if line.strip()]
    for ev_turn in newly_evicted:
        bullet = _summarize_single_turn(ev_turn)
        if bullet:
            summary_lines.append(bullet)

    remaining_for_summary = max(0, budget - used_recent)
    fitted_summary = _fit_summary_lines_to_budget(summary_lines, remaining_for_summary, token_counter)

    summary_tokens = (
        count_tokens("[Resumen incremental de conversación previa]\n" + fitted_summary, token_counter)
        if fitted_summary
        else 0
    )

    # Si aún excediera por 1 token (p.ej. turno reciente único enorme y presupuesto minúsculo), ajustar con exactitud.
    while kept_pairs and (used_recent + summary_tokens) > budget:
        _, _, removed_cost = kept_pairs.pop(0)
        used_recent -= removed_cost
        new_cutoff = kept_pairs[0][0] if kept_pairs else total_turns

    total_used = used_recent + summary_tokens
    return CompressedHistoryResult(
        summary_text=fitted_summary,
        kept_turns=tuple(t for _, t, _ in kept_pairs),
        summarized_turn_count=new_cutoff,
        evicted_this_step=max(0, new_cutoff - prior_cut),
        total_tokens=total_used,
    )
