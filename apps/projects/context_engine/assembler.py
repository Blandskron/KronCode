"""Ensamblador de contexto por presupuesto de tokens, menciones `@` e Inspector (`KC-06-T06`).

Conecta `WorkspaceScanner`, `PrivacyGuard`, `dependency_graph`, `hybrid_retriever` (`RRF`)
y `repomap` bajo garantías matemáticas estrictas de presupuesto de ventana `n_ctx`:

1. Prioridad `P0`: Menciones explícitas (`@archivo`, `@carpeta`, `@símbolo`, `@selección`),
   selección activa en Monaco, archivo activo y errores recientes de terminal/pruebas.
2. Prioridad `P1`: Vecinos directos en `dependency_graph` y resultados híbridos RRF (`FTS5 + AST + sqlite-vec`).
3. Prioridad `P2`: *Repo-Map* estructural compacto (`build_repo_map`) y compresión incremental
   de historial conversacional (`compress_conversation_history`).

Seguridad (*Privacy-First*):
- Ningún archivo bloqueado por `PrivacyGuard` entra automáticamente en `P0`/`P1`/`P2`.
- Si el usuario menciona manualmente `@.env` (u otro archivo sensible), se excluye por defecto y se
  solicita confirmación puntual advirtiendo el riesgo; si el destino activo es remoto, permanece
  bloqueado salvo anulación remota deliberada y explícita (`allow_remote_sensitive_override=True`).
"""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from contextlib import closing
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath
import re
from typing import TYPE_CHECKING, Any, Literal

from apps.inference.contracts import ChatTurn
from apps.projects import files as project_files
from apps.projects.services import CanonicalPathGuard, FileSystemException

from .dependency_graph import SymbolRecord, get_file_neighbors, search_symbols
from .hybrid_retriever import search_hybrid
from .index_store import _lock_for, _open_connection, index_db_path, sync_workspace_index
from .repomap import (
    CompressedHistoryResult,
    TokenCounter,
    build_repo_map,
    compress_conversation_history,
    count_tokens,
)
from .scanner import PrivacyDecision, PrivacyGuard, WorkspaceScanner
from .vector_store import EmbedCallable

if TYPE_CHECKING:
    from apps.inference.gateway import InferenceGateway
    from apps.projects.models import Workspace

DEFAULT_LOCAL_N_CTX = 4_096
DEFAULT_REMOTE_N_CTX = 32_768
MAX_RESERVED_OUTPUT_TOKENS = 4_096
DEFAULT_FOLDER_FILE_LIMIT = 8
MAX_MENTION_FILE_BYTES = 2 * 1024 * 1024

_MENTION_RE = re.compile(
    r"(?<![A-Za-z0-9_.\-])@"
    r"(?:(?P<prefix>file|archivo|folder|carpeta|symbol|simbolo|símbolo):)?"
    r"(?P<target>(?:[^\s,;!?()\[\]{}\"']+))",
    re.IGNORECASE,
)
_SELECTION_TARGETS = frozenset({"selection", "selección", "seleccion"})
_PREFIX_KIND_MAP: dict[str, Literal["file", "folder", "symbol"]] = {
    "file": "file",
    "archivo": "file",
    "folder": "folder",
    "carpeta": "folder",
    "symbol": "symbol",
    "simbolo": "symbol",
    "símbolo": "symbol",
}


@dataclass(frozen=True, slots=True)
class ParsedMention:
    raw: str
    kind: Literal["file", "folder", "symbol", "selection", "auto"]
    target: str
    fragment: str | None = None


@dataclass(frozen=True, slots=True)
class ActiveSelection:
    rel_path: str
    text: str
    start_line: int = 1
    end_line: int = 1


@dataclass(frozen=True, slots=True)
class MentionSuggestion:
    kind: Literal["selection", "file", "folder", "symbol"]
    token: str
    label: str
    detail: str
    rel_path: str | None = None
    line_number: int | None = None
    sensitive: bool = False

    def to_dict(self) -> dict[str, Any]:
        return {
            "kind": self.kind,
            "token": self.token,
            "label": self.label,
            "detail": self.detail,
            "rel_path": self.rel_path,
            "line_number": self.line_number,
            "sensitive": self.sensitive,
        }


@dataclass(frozen=True, slots=True)
class ContextItem:
    id: str
    priority: Literal["P0", "P1", "P2"]
    kind: str
    title: str
    rel_path: str | None
    tokens: int
    original_tokens: int
    truncated: bool
    content: str
    start_line: int | None = None
    end_line: int | None = None
    sources: tuple[str, ...] = ()
    sensitive_override: bool = False

    def to_inspector_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "priority": self.priority,
            "kind": self.kind,
            "title": self.title,
            "rel_path": self.rel_path,
            "tokens": self.tokens,
            "original_tokens": self.original_tokens,
            "truncated": self.truncated,
            "start_line": self.start_line,
            "end_line": self.end_line,
            "sources": list(self.sources),
            "sensitive_override": self.sensitive_override,
        }


@dataclass(frozen=True, slots=True)
class ExcludedContextItem:
    rel_path: str
    priority: Literal["P0", "P1", "P2"]
    reason: str
    rule_id: str | None = None
    detail: str = ""
    requires_override: bool = False
    requires_remote_unlock: bool = False

    def to_dict(self) -> dict[str, Any]:
        return {
            "rel_path": self.rel_path,
            "priority": self.priority,
            "reason": self.reason,
            "rule_id": self.rule_id,
            "detail": self.detail,
            "requires_override": self.requires_override,
            "requires_remote_unlock": self.requires_remote_unlock,
        }


@dataclass(frozen=True, slots=True)
class SensitiveConfirmationRequest:
    rel_path: str
    rule_id: str
    reason: str
    destination_is_local: bool
    requires_remote_unlock: bool
    warning: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "rel_path": self.rel_path,
            "rule_id": self.rule_id,
            "reason": self.reason,
            "destination_is_local": self.destination_is_local,
            "requires_remote_unlock": self.requires_remote_unlock,
            "warning": self.warning,
        }


@dataclass(frozen=True, slots=True)
class ContextAssemblyResult:
    context_text: str
    query: str
    effective_n_ctx: int
    reserved_output_tokens: int
    total_prompt_budget: int
    fixed_overhead_tokens: int
    context_budget: int
    used_context_tokens: int
    history_tokens: int
    total_prompt_tokens: int
    remaining_tokens: int
    destination_is_local: bool
    destination_label: str
    model_name: str
    provider_name: str
    mentions: tuple[ParsedMention, ...] = ()
    included_items: tuple[ContextItem, ...] = ()
    excluded_items: tuple[ExcludedContextItem, ...] = ()
    privacy_blocked_files: tuple[ExcludedContextItem, ...] = ()
    pending_sensitive_confirmations: tuple[SensitiveConfirmationRequest, ...] = ()
    compressed_history: CompressedHistoryResult | None = None
    vector_used: bool = False
    degraded_reason: str | None = None

    def to_inspector_dict(self) -> dict[str, Any]:
        return {
            "destination": {
                "mode": "local" if self.destination_is_local else "remote",
                "is_local": self.destination_is_local,
                "label": self.destination_label,
                "model_name": self.model_name,
                "provider_name": self.provider_name,
            },
            "budget": {
                "effective_n_ctx": self.effective_n_ctx,
                "reserved_output_tokens": self.reserved_output_tokens,
                "total_prompt_budget": self.total_prompt_budget,
                "fixed_overhead_tokens": self.fixed_overhead_tokens,
                "context_budget": self.context_budget,
                "used_context_tokens": self.used_context_tokens,
                "history_tokens": self.history_tokens,
                "total_prompt_tokens": self.total_prompt_tokens,
                "remaining_tokens": self.remaining_tokens,
            },
            "included_items": [item.to_inspector_dict() for item in self.included_items],
            "excluded_items": [item.to_dict() for item in self.excluded_items],
            "privacy_blocked_files": [item.to_dict() for item in self.privacy_blocked_files],
            "pending_sensitive_confirmations": [
                req.to_dict() for req in self.pending_sensitive_confirmations
            ],
            "retrieval": {
                "vector_used": self.vector_used,
                "degraded_reason": self.degraded_reason,
                "mentions_parsed": [
                    {"raw": m.raw, "kind": m.kind, "target": m.target, "fragment": m.fragment}
                    for m in self.mentions
                ],
            },
        }


def _normalize_rel(raw: str) -> str:
    cleaned = str(raw or "").strip().replace("\\", "/").lstrip("/")
    while cleaned.startswith("./"):
        cleaned = cleaned[2:]
    return cleaned.rstrip("/")


def _strip_trailing_sentence_punctuation(raw_target: str) -> str:
    """Limpia puntuación final de frase (`.`, `:`, `,`) conservando nombres `.env` o rutas."""
    target = raw_target
    while target and target[-1] in {",", ";", ":", "?", "!"}:
        target = target[:-1]
    if target.endswith(".") and len(target) > 1 and not target.startswith("."):
        target = target[:-1]
    return target


def parse_mentions(text: str) -> tuple[ParsedMention, ...]:
    """Extrae menciones `@archivo`, `@carpeta`, `@símbolo`, `@selección` o `@ruta` de un prompt."""
    if not text:
        return ()
    parsed: list[ParsedMention] = []
    seen: set[tuple[str, str, str | None]] = set()

    for match in _MENTION_RE.finditer(text):
        prefix = (match.group("prefix") or "").lower()
        raw_target = _strip_trailing_sentence_punctuation(match.group("target"))
        if not raw_target:
            continue

        fragment: str | None = None
        target = raw_target
        if "#" in target and not prefix:
            target, fragment = target.split("#", 1)
            fragment = fragment.strip() or None

        low = target.casefold()
        if not prefix and low in _SELECTION_TARGETS:
            kind: Literal["file", "folder", "symbol", "selection", "auto"] = "selection"
            norm_target = "selection"
        elif prefix in _PREFIX_KIND_MAP:
            kind = _PREFIX_KIND_MAP[prefix]
            norm_target = target.replace("\\", "/")
            if kind == "folder":
                norm_target = norm_target.strip("/")
        elif target.endswith("/") and len(target) > 1:
            kind = "folder"
            norm_target = target.replace("\\", "/").strip("/")
        elif "/" in target or "\\" in target or "." in target:
            kind = "file"
            norm_target = target.replace("\\", "/").lstrip("/")
        else:
            kind = "auto"
            norm_target = target

        key = (kind, norm_target, fragment)
        if key not in seen:
            seen.add(key)
            parsed.append(
                ParsedMention(
                    raw=match.group(0),
                    kind=kind,
                    target=norm_target,
                    fragment=fragment,
                )
            )
    return tuple(parsed)


def _list_indexed_or_scanned_files(
    workspace: "Workspace",
) -> tuple[list[tuple[str, str | None]], list[ExcludedContextItem]]:
    """Lista `(rel_path, language)` y bloqueos de privacidad sin disparar re-indexación pesada."""
    db_path = index_db_path(workspace)
    if db_path.is_file():
        with _lock_for(db_path), closing(_open_connection(db_path)) as conn:
            files_rows = [
                (str(r[0]), r[1])
                for r in conn.execute("SELECT rel_path, language FROM indexed_files ORDER BY rel_path ASC").fetchall()
            ]
            blocked_rows = [
                ExcludedContextItem(
                    rel_path=str(r[0]),
                    priority="P0",
                    reason="privacy_guard",
                    rule_id=str(r[1]),
                    detail=str(r[2]),
                )
                for r in conn.execute(
                    "SELECT rel_path, rule_id, reason FROM privacy_blocked_files ORDER BY rel_path ASC"
                ).fetchall()
            ]
        return files_rows, blocked_rows

    scan = WorkspaceScanner(workspace, inspect_content_privacy=True).scan()
    files_rows = [(item.rel_path, item.language) for item in scan.files]
    blocked_rows = [
        ExcludedContextItem(
            rel_path=blk.rel_path,
            priority="P0",
            reason="privacy_guard",
            rule_id=blk.rule_id,
            detail=blk.reason,
        )
        for blk in scan.excluded_privacy
    ]
    return files_rows, blocked_rows


def suggest_mentions(
    workspace: "Workspace",
    query: str = "",
    *,
    kind: Literal["all", "file", "folder", "symbol", "selection"] = "all",
    active_file: str | None = None,
    has_selection: bool = False,
    limit: int = 25,
) -> list[MentionSuggestion]:
    """Genera sugerencias rápidas de autocompletado para `@archivo`, `@carpeta`, `@símbolo` y `@selección`."""
    if limit <= 0:
        return []
    needle = (query or "").strip().casefold()
    file_rows, blocked_rows = _list_indexed_or_scanned_files(workspace)
    suggestions: list[MentionSuggestion] = []

    if kind in {"all", "selection"} and (has_selection or needle in {"", "sel", "sele", "selec", "selección", "seleccion", "selection"}):
        detail = f"Selección activa en {active_file}" if active_file else "Selección actual en el editor"
        if not needle or any(tok.startswith(needle) for tok in ("selección", "seleccion", "selection")):
            suggestions.append(
                MentionSuggestion(
                    kind="selection",
                    token="@selección",
                    label="@selección",
                    detail=detail,
                    rel_path=_normalize_rel(active_file) if active_file else None,
                )
            )

    # Carpetas únicas derivadas de archivos indexados.
    if kind in {"all", "folder"}:
        folder_counts: dict[str, int] = {}
        for rel, _lang in file_rows:
            parent = PurePosixPath(rel).parent
            while str(parent) != ".":
                p_str = parent.as_posix()
                folder_counts[p_str] = folder_counts.get(p_str, 0) + 1
                parent = parent.parent
        folder_matches = [
            (f_path, cnt)
            for f_path, cnt in sorted(folder_counts.items())
            if not needle or needle in f_path.casefold()
        ]
        folder_matches.sort(
            key=lambda item: (
                0 if PurePosixPath(item[0]).name.casefold().startswith(needle) else 1,
                len(item[0]),
                item[0],
            )
        )
        for f_path, cnt in folder_matches[:limit]:
            suggestions.append(
                MentionSuggestion(
                    kind="folder",
                    token=f"@{f_path}/",
                    label=f"{f_path}/",
                    detail=f"Carpeta · {cnt} archivo{'s' if cnt != 1 else ''}",
                    rel_path=f_path,
                )
            )

    # Archivos admitidos por `WorkspaceScanner`.
    if kind in {"all", "file"}:
        active_norm = _normalize_rel(active_file) if active_file else None
        matched_files = [
            (rel, lang)
            for rel, lang in file_rows
            if not needle or needle in rel.casefold()
        ]
        matched_files.sort(
            key=lambda item: (
                0 if item[0] == active_norm else 1,
                0 if PurePosixPath(item[0]).name.casefold().startswith(needle) else 1,
                0 if needle and needle in PurePosixPath(item[0]).name.casefold() else 1,
                len(item[0]),
                item[0],
            )
        )
        for rel, lang in matched_files[:limit]:
            suggestions.append(
                MentionSuggestion(
                    kind="file",
                    token=f"@{rel}",
                    label=PurePosixPath(rel).name,
                    detail=f"{rel}" + (f" · {lang}" if lang else ""),
                    rel_path=rel,
                )
            )

        # Archivos protegidos por `PrivacyGuard`: sólo se muestran si el usuario los teclea explícitamente
        # (ej. `@.env`) para advertirle en el composer antes de enviar.
        if needle:
            for blk in blocked_rows:
                clean_blk = blk.rel_path.rstrip("/")
                if not clean_blk or blk.rel_path.endswith("/"):
                    continue
                leaf_low = PurePosixPath(clean_blk).name.casefold()
                if needle in clean_blk.casefold() or leaf_low.startswith(needle):
                    suggestions.append(
                        MentionSuggestion(
                            kind="file",
                            token=f"@{clean_blk}",
                            label=PurePosixPath(clean_blk).name,
                            detail=f"{clean_blk} · Protegido por PrivacyGuard (requiere confirmación)",
                            rel_path=clean_blk,
                            sensitive=True,
                        )
                    )

    # Símbolos AST (`class`, `function`, `method`, `endpoint`).
    if kind in {"all", "symbol"} and (needle or kind == "symbol"):
        if index_db_path(workspace).is_file():
            sym_hits = search_symbols(
                workspace,
                query=needle,
                limit=limit,
                auto_sync_if_missing=False,
            )
            for sym in sym_hits:
                if sym.kind in {"constant", "property", "css_rule"}:
                    continue
                suggestions.append(
                    MentionSuggestion(
                        kind="symbol",
                        token=f"@symbol:{sym.qualified_name}",
                        label=sym.qualified_name,
                        detail=f"{sym.kind} · {sym.rel_path}:{sym.start_line}",
                        rel_path=sym.rel_path,
                        line_number=sym.start_line,
                    )
                )

    dedup: list[MentionSuggestion] = []
    seen_tokens: set[str] = set()
    for s in suggestions:
        if s.token in seen_tokens:
            continue
        seen_tokens.add(s.token)
        dedup.append(s)
        if len(dedup) >= limit:
            break
    return dedup


def _resolve_destination_and_budget(
    workspace: "Workspace",
    *,
    user: Any = None,
    gateway: "InferenceGateway | None" = None,
    role: str = "chat",
    effective_n_ctx: int | None = None,
    reserved_output_tokens: int | None = None,
    destination_is_local: bool | None = None,
    destination_label: str | None = None,
    model_name: str | None = None,
    provider_name: str | None = None,
) -> tuple[int, int, bool, str, str, str]:
    """Resuelve destino (`Local` vs `Remoto`) y ventana de contexto sin disparar cargas de modelo."""
    from django.conf import settings as dj_settings

    resolved_local = True if destination_is_local is None else bool(destination_is_local)
    resolved_model = model_name or ""
    resolved_provider = provider_name or ""
    resolved_ctx = effective_n_ctx

    if user is not None or gateway is not None:
        from apps.inference.exceptions import InferenceError
        from apps.inference.gateway import InferenceGateway
        from apps.models_registry.models import LocalModel

        gw = gateway if gateway is not None else InferenceGateway(user, workspace)
        try:
            route = gw.route(role)
            if destination_is_local is None:
                resolved_local = bool(route.is_local)
            if not resolved_model:
                resolved_model = route.model_name
            if not resolved_provider:
                resolved_provider = route.label
            if resolved_ctx is None and route.client is not None:
                window = route.client.capabilities().context_window
                if window and isinstance(window.effective, int):
                    resolved_ctx = window.effective
            if resolved_ctx is None and route.is_local and route.client is None:
                lm = LocalModel.objects.filter(file_path=route.model).first()
                if lm is not None:
                    manual_ctx = (lm.load_options or {}).get("n_ctx")
                    cand_ctx = manual_ctx or lm.context_length
                    if cand_ctx and int(cand_ctx) > 0:
                        resolved_ctx = int(cand_ctx)
        except InferenceError:
            pass

    if not resolved_model:
        raw_path = getattr(dj_settings, "LLM_MODEL_PATH", "") or ""
        resolved_model = Path(raw_path).stem if raw_path else "Modelo local"
    if not resolved_provider:
        resolved_provider = "Local" if resolved_local else "Proveedor remoto"

    if resolved_ctx is None or int(resolved_ctx) <= 0:
        resolved_ctx = DEFAULT_LOCAL_N_CTX if resolved_local else DEFAULT_REMOTE_N_CTX
    resolved_ctx = max(256, int(resolved_ctx))

    if reserved_output_tokens is None:
        reserved = min(MAX_RESERVED_OUTPUT_TOKENS, resolved_ctx // 2)
    else:
        reserved = max(64, min(int(reserved_output_tokens), max(64, resolved_ctx - 128)))

    dest_lbl = destination_label or (
        f"Local ({resolved_provider})" if resolved_local else f"Remoto ({resolved_provider})"
    )
    return resolved_ctx, reserved, resolved_local, dest_lbl, resolved_model, resolved_provider


def _truncate_text_smartly(
    text: str,
    max_tokens: int,
    *,
    query: str = "",
    token_counter: TokenCounter | None = None,
) -> tuple[str, int, int, bool]:
    """Recorta textos gigantes conservando cabecera, cierre y bloques coincidentes dentro de `max_tokens`."""
    orig_tokens = count_tokens(text, token_counter)
    if max_tokens <= 0:
        return "", 0, orig_tokens, bool(orig_tokens > 0)
    if orig_tokens <= max_tokens:
        return text, orig_tokens, orig_tokens, False

    lines = text.splitlines()
    if len(lines) <= 1:
        # Línea única extensa: búsqueda binaria por caracteres con cabeza + cola.
        lo, hi = 1, len(text)
        best = ""
        marker = "\n… [contenido truncado] …\n"
        while lo <= hi:
            mid = (lo + hi) // 2
            head = mid // 2
            tail = mid - head
            cand = text[:head] + marker + (text[-tail:] if tail > 0 else "")
            if count_tokens(cand, token_counter) <= max_tokens:
                best = cand
                lo = mid + 1
            else:
                hi = mid - 1
        return best, count_tokens(best, token_counter), orig_tokens, True

    # Identificar si hay líneas relevantes a la consulta en el centro del archivo.
    q_terms = [t.casefold() for t in re.findall(r"[A-Za-z0-9_]{3,}", query or "")]
    hit_indices: list[int] = []
    if q_terms:
        for idx, ln in enumerate(lines):
            low_ln = ln.casefold()
            if any(term in low_ln for term in q_terms):
                hit_indices.append(idx)

    # Búsqueda binaria sobre cuántas líneas totales (distribuidas cabeza + coincidencia central + cola) caben.
    def compose_lines(budget_lines: int) -> str:
        n_total = len(lines)
        if budget_lines >= n_total:
            return text
        head_cnt = max(2, budget_lines // 2)
        tail_cnt = max(1, budget_lines - head_cnt)
        if hit_indices and budget_lines >= 6:
            head_cnt = max(2, budget_lines // 3)
            tail_cnt = max(1, budget_lines // 3)
            mid_budget = max(1, budget_lines - head_cnt - tail_cnt)
            center = hit_indices[0]
            mid_start = max(head_cnt, center - mid_budget // 2)
            mid_end = min(n_total - tail_cnt, mid_start + mid_budget)
            parts: list[str] = []
            parts.extend(lines[:head_cnt])
            if mid_start > head_cnt:
                parts.append(f"… [{mid_start - head_cnt} líneas omitidas] …")
            parts.extend(lines[mid_start:mid_end])
            tail_start = max(mid_end, n_total - tail_cnt)
            if tail_start > mid_end:
                parts.append(f"… [{tail_start - mid_end} líneas omitidas] …")
            parts.extend(lines[tail_start:])
            return "\n".join(parts)

        tail_start = max(head_cnt, n_total - tail_cnt)
        omitted = tail_start - head_cnt
        out = list(lines[:head_cnt])
        if omitted > 0:
            out.append(f"… [{omitted} líneas omitidas de {n_total} totales] …")
        out.extend(lines[tail_start:])
        return "\n".join(out)

    lo, hi = 1, len(lines)
    best_text = ""
    while lo <= hi:
        mid = (lo + hi) // 2
        cand = compose_lines(mid)
        if count_tokens(cand, token_counter) <= max_tokens:
            best_text = cand
            lo = mid + 1
        else:
            hi = mid - 1

    if not best_text:
        return _truncate_text_smartly(lines[0], max_tokens, query=query, token_counter=token_counter)
    return best_text, count_tokens(best_text, token_counter), orig_tokens, True


def _read_workspace_text_checked(
    root: Path,
    rel_path: str,
) -> tuple[str | None, PrivacyDecision, str | None]:
    """Lee un archivo dentro del workspace comprobando `CanonicalPathGuard` y `PrivacyGuard`."""
    clean_rel = _normalize_rel(rel_path)
    if not clean_rel:
        return None, PrivacyDecision(False), "Ruta vacía."
    try:
        resolved = CanonicalPathGuard._resolve_within(root, Path(clean_rel), allow_secrets=True)
    except FileSystemException as exc:
        return None, PrivacyDecision(False), str(exc)

    if not resolved.exists() or not resolved.is_file():
        return None, PrivacyDecision(False), "El archivo no existe."

    path_decision = PrivacyGuard.check_path(Path(clean_rel))
    try:
        if resolved.stat().st_size > MAX_MENTION_FILE_BYTES:
            # Permitir lectura truncada controlada hasta 2 MB para archivos explícitos (ej. logs grandes).
            with resolved.open("rb") as fh:
                half = MAX_MENTION_FILE_BYTES // 2
                head = fh.read(half)
                fh.seek(-half, 2)
                tail = fh.read(half)
                raw = head.rstrip(b"\r\n") + b"\n[... recorte por bytes ...]\n" + tail
        else:
            raw = resolved.read_bytes()
    except OSError:
        return None, path_decision, "No se pudo leer el archivo."

    try:
        decoded, _, _, _ = project_files._decode(raw)
    except project_files.FileOperationError:
        return None, path_decision, "Archivo binario excluido del contexto."

    if path_decision.blocked:
        return decoded, path_decision, None

    content_decision = PrivacyGuard.check_content(decoded)
    return decoded, content_decision, None


def _format_block(title: str, rel_path: str | None, body: str, *, line_range: str = "") -> str:
    loc = f" ({rel_path}{line_range})" if rel_path else ""
    return f"### {title}{loc}\n```\n{body.rstrip()}\n```"


def _extract_symbol_snippet(content: str, sym: SymbolRecord) -> str:
    lines = content.splitlines()
    start = max(1, sym.start_line)
    end = min(len(lines), max(start, sym.end_line))
    return "\n".join(lines[start - 1 : end])


def _resolve_mention_target(
    mention: ParsedMention,
    indexed_paths: Sequence[str],
    root: Path,
    workspace: "Workspace",
) -> tuple[Literal["file", "folder", "symbol"], list[str], SymbolRecord | None]:
    """Resuelve una mención a ruta(s) de archivo o símbolo concreto."""
    if mention.kind == "folder":
        prefix = mention.target.rstrip("/")
        folder_files = [p for p in indexed_paths if p == prefix or p.startswith(prefix + "/")]
        return "folder", folder_files[:DEFAULT_FOLDER_FILE_LIMIT], None

    if mention.kind == "symbol":
        hits = search_symbols(workspace, mention.target, limit=5, auto_sync_if_missing=False)
        if hits:
            exact = next((s for s in hits if s.qualified_name == mention.target or s.name == mention.target), hits[0])
            return "symbol", [exact.rel_path], exact
        return "symbol", [], None

    if mention.kind == "file":
        norm = _normalize_rel(mention.target)
        if norm in indexed_paths:
            return "file", [norm], None
        # Soportar coincidencia por sufijo único si el usuario escribió `@views.py` o `@.env`.
        try:
            candidate = CanonicalPathGuard._resolve_within(root, Path(norm), allow_secrets=True)
            if candidate.is_dir():
                folder_files = [p for p in indexed_paths if p.startswith(norm + "/")]
                return "folder", folder_files[:DEFAULT_FOLDER_FILE_LIMIT], None
            if candidate.is_file():
                return "file", [norm], None
        except FileSystemException:
            pass
        suffix_hits = [p for p in indexed_paths if p.endswith("/" + norm) or PurePosixPath(p).name == norm]
        if suffix_hits:
            return "file", [suffix_hits[0]], None
        return "file", [norm], None

    # `kind == "auto"`: intentar símbolo exacto, archivo por nombre o carpeta.
    if index_db_path(workspace).is_file():
        sym_hits = search_symbols(workspace, mention.target, limit=5, auto_sync_if_missing=False)
        exact_sym = next((s for s in sym_hits if s.qualified_name == mention.target or s.name == mention.target), None)
        if exact_sym is not None:
            return "symbol", [exact_sym.rel_path], exact_sym

    norm_auto = _normalize_rel(mention.target)
    name_hits = [p for p in indexed_paths if p == norm_auto or PurePosixPath(p).name == norm_auto]
    if name_hits:
        return "file", [name_hits[0]], None
    dir_hits = [p for p in indexed_paths if p.startswith(norm_auto + "/")]
    if dir_hits:
        return "folder", dir_hits[:DEFAULT_FOLDER_FILE_LIMIT], None
    return "symbol", [], None


def assemble_context(
    workspace: "Workspace",
    query: str,
    *,
    user: Any = None,
    gateway: "InferenceGateway | None" = None,
    role: str = "chat",
    effective_n_ctx: int | None = None,
    reserved_output_tokens: int | None = None,
    system_prompt: str = "",
    tool_schemas_tokens: int = 0,
    instructions_tokens: int = 0,
    history_turns: Sequence[ChatTurn | dict[str, Any]] = (),
    active_file: str | None = None,
    selection: ActiveSelection | None = None,
    recent_errors: Sequence[str] = (),
    approved_sensitive_paths: Iterable[str] = (),
    allow_remote_sensitive_override: bool = False,
    destination_is_local: bool | None = None,
    destination_label: str | None = None,
    model_name: str | None = None,
    provider_name: str | None = None,
    embed_fn: EmbedCallable | None = None,
    token_counter: TokenCounter | None = None,
    auto_sync_if_missing: bool = True,
) -> ContextAssemblyResult:
    """Ensambla el contexto óptimo bajo presupuesto estricto de `effective_n_ctx - reserved_output_tokens`."""
    root = CanonicalPathGuard.workspace_root(workspace)
    if auto_sync_if_missing and not index_db_path(workspace).is_file():
        sync_workspace_index(workspace)

    (
        n_ctx,
        reserved_out,
        dest_local,
        dest_label,
        resolved_model,
        resolved_provider,
    ) = _resolve_destination_and_budget(
        workspace,
        user=user,
        gateway=gateway,
        role=role,
        effective_n_ctx=effective_n_ctx,
        reserved_output_tokens=reserved_output_tokens,
        destination_is_local=destination_is_local,
        destination_label=destination_label,
        model_name=model_name,
        provider_name=provider_name,
    )

    total_prompt_budget = max(0, n_ctx - reserved_out)
    # Margen fijo mínimo por envoltorio de plantilla/cabecera de contexto.
    envelope_overhead = 24
    fixed_tokens = (
        count_tokens(system_prompt, token_counter)
        + count_tokens(query, token_counter)
        + max(0, int(tool_schemas_tokens))
        + max(0, int(instructions_tokens))
        + envelope_overhead
    )
    if fixed_tokens > total_prompt_budget:
        from apps.inference.exceptions import ContextOverflowError
        raise ContextOverflowError("El mensaje y las instrucciones superan el presupuesto. Acorta el mensaje o elige otro modelo.")
    remaining_budget = total_prompt_budget - fixed_tokens

    # Reservar presupuesto de historial si existen turnos previos.
    has_history = bool(history_turns)
    history_budget = min(remaining_budget // 3, 2048) if has_history and remaining_budget > 120 else 0
    context_budget = max(0, remaining_budget - history_budget)

    mentions = parse_mentions(query)
    file_rows, privacy_blocked = _list_indexed_or_scanned_files(workspace)
    indexed_paths = [rel for rel, _ in file_rows]
    approved_set = {_normalize_rel(p) for p in approved_sensitive_paths if _normalize_rel(p)}

    included_items: list[ContextItem] = []
    excluded_items: list[ExcludedContextItem] = []
    confirmations: list[SensitiveConfirmationRequest] = []
    included_paths: set[str] = set()
    p0_seed_paths: list[str] = []

    def try_add_item(
        *,
        item_id: str,
        priority: Literal["P0", "P1", "P2"],
        kind: str,
        title: str,
        rel_path: str | None,
        raw_body: str,
        budget_limit: int,
        start_line: int | None = None,
        end_line: int | None = None,
        sources: tuple[str, ...] = (),
        sensitive_override: bool = False,
        allow_truncation: bool = True,
    ) -> bool:
        nonlocal remaining_ctx
        if budget_limit <= 12 or not raw_body.strip():
            if rel_path:
                excluded_items.append(
                    ExcludedContextItem(rel_path=rel_path, priority=priority, reason="budget_exceeded")
                )
            return False

        line_tag = f"#L{start_line}-L{end_line}" if (start_line and end_line) else ""
        header_cost = count_tokens(_format_block(title, rel_path, "", line_range=line_tag), token_counter)
        usable_body_budget = budget_limit - header_cost - 2
        if usable_body_budget <= 8:
            if rel_path:
                excluded_items.append(
                    ExcludedContextItem(rel_path=rel_path, priority=priority, reason="budget_exceeded")
                )
            return False

        orig_body_tokens = count_tokens(raw_body, token_counter)
        if orig_body_tokens > usable_body_budget:
            if not allow_truncation:
                if rel_path:
                    excluded_items.append(
                        ExcludedContextItem(rel_path=rel_path, priority=priority, reason="budget_exceeded")
                    )
                return False
            body_text, _, _, truncated = _truncate_text_smartly(
                raw_body,
                usable_body_budget,
                query=query,
                token_counter=token_counter,
            )
        else:
            body_text = raw_body
            truncated = "[... recorte por bytes ...]" in raw_body

        if not body_text.strip():
            return False

        formatted = _format_block(title, rel_path, body_text, line_range=line_tag)
        tok_cost = count_tokens(formatted, token_counter)
        if tok_cost > remaining_ctx:
            if rel_path:
                excluded_items.append(
                    ExcludedContextItem(rel_path=rel_path, priority=priority, reason="budget_exceeded")
                )
            return False

        remaining_ctx = max(0, remaining_ctx - tok_cost - 2)
        included_items.append(
            ContextItem(
                id=item_id,
                priority=priority,
                kind=kind,
                title=title,
                rel_path=rel_path,
                tokens=tok_cost,
                original_tokens=orig_body_tokens + header_cost,
                truncated=truncated,
                content=formatted,
                start_line=start_line,
                end_line=end_line,
                sources=sources,
                sensitive_override=sensitive_override,
            )
        )
        if rel_path:
            included_paths.add(rel_path)
        return True

    def process_candidate_file(
        rel_path: str,
        *,
        priority: Literal["P0", "P1"],
        kind: str,
        title: str,
        is_explicit_mention: bool,
        symbol_match: SymbolRecord | None = None,
    ) -> None:
        norm = _normalize_rel(rel_path)
        if not norm or norm in included_paths:
            return
        decoded, priv, read_err = _read_workspace_text_checked(root, norm)
        if decoded is None:
            excluded_items.append(
                ExcludedContextItem(
                    rel_path=norm,
                    priority=priority,
                    reason="unreadable",
                    detail=read_err or "",
                )
            )
            return

        is_override = False
        if priv.blocked:
            if not is_explicit_mention:
                excluded_items.append(
                    ExcludedContextItem(
                        rel_path=norm,
                        priority=priority,
                        reason="privacy_guard",
                        rule_id=priv.rule_id,
                        detail=priv.reason or "",
                    )
                )
                return

            # Mención manual explícita de un archivo sensible (ej. `@.env`):
            if norm not in approved_set:
                warn = (
                    f"«{norm}» está protegido por PrivacyGuard ({priv.reason or priv.rule_id}). "
                    + (
                        "El destino activo es REMOTO: desbloquéalo explícitamente solo si asumes el riesgo de enviar secretos fuera del equipo."
                        if not dest_local
                        else "Confirma puntualmente si deseas incluirlo en el modelo local."
                    )
                )
                confirmations.append(
                    SensitiveConfirmationRequest(
                        rel_path=norm,
                        rule_id=priv.rule_id or "privacy_guard",
                        reason=priv.reason or "",
                        destination_is_local=dest_local,
                        requires_remote_unlock=not dest_local,
                        warning=warn,
                    )
                )
                excluded_items.append(
                    ExcludedContextItem(
                        rel_path=norm,
                        priority=priority,
                        reason="privacy_confirmation_required",
                        rule_id=priv.rule_id,
                        detail=priv.reason or "",
                        requires_override=True,
                        requires_remote_unlock=not dest_local,
                    )
                )
                return

            if not dest_local and not allow_remote_sensitive_override:
                warn = (
                    f"Bloqueado envío de «{norm}» hacia proveedor remoto ({resolved_provider}). "
                    "Se requiere desbloqueo remoto deliberado."
                )
                confirmations.append(
                    SensitiveConfirmationRequest(
                        rel_path=norm,
                        rule_id=priv.rule_id or "privacy_guard",
                        reason=priv.reason or "",
                        destination_is_local=False,
                        requires_remote_unlock=True,
                        warning=warn,
                    )
                )
                excluded_items.append(
                    ExcludedContextItem(
                        rel_path=norm,
                        priority=priority,
                        reason="remote_sensitive_blocked",
                        rule_id=priv.rule_id,
                        detail=warn,
                        requires_override=True,
                        requires_remote_unlock=True,
                    )
                )
                return

            is_override = True

        body = _extract_symbol_snippet(decoded, symbol_match) if symbol_match is not None else decoded
        s_line = symbol_match.start_line if symbol_match is not None else 1
        e_line = symbol_match.end_line if symbol_match is not None else (decoded.count("\n") + 1)
        if try_add_item(
            item_id=f"{priority}:{kind}:{norm}" + (f":{symbol_match.qualified_name}" if symbol_match else ""),
            priority=priority,
            kind=kind,
            title=title,
            rel_path=norm,
            raw_body=body,
            budget_limit=remaining_ctx,
            start_line=s_line,
            end_line=e_line,
            sources=("mention",) if is_explicit_mention else (),
            sensitive_override=is_override,
            allow_truncation=True,
        ):
            if priority == "P0":
                p0_seed_paths.append(norm)

    remaining_ctx = max(0, context_budget - count_tokens("## Contexto del workspace\n\n", token_counter) - 4)

    # ------------------------------------------------------------------ P0: Selección, menciones y errores
    has_selection_mention = any(m.kind == "selection" for m in mentions)
    if selection is not None and selection.text.strip():
        sel_rel = _normalize_rel(selection.rel_path)
        sel_priv = PrivacyGuard.check_path(Path(sel_rel)) if sel_rel else PrivacyDecision(False)
        if not sel_priv.blocked:
            sel_priv = PrivacyGuard.check_content(selection.text)
        if sel_priv.blocked and sel_rel not in approved_set:
            excluded_items.append(
                ExcludedContextItem(
                    rel_path=sel_rel or "(selección)",
                    priority="P0",
                    reason="privacy_guard",
                    rule_id=sel_priv.rule_id,
                    detail=sel_priv.reason or "",
                )
            )
        elif sel_priv.blocked and not dest_local and not allow_remote_sensitive_override:
            excluded_items.append(
                ExcludedContextItem(
                    rel_path=sel_rel or "(selección)",
                    priority="P0",
                    reason="remote_sensitive_blocked",
                    rule_id=sel_priv.rule_id,
                    requires_override=True,
                    requires_remote_unlock=True,
                )
            )
        else:
            if try_add_item(
                item_id=f"P0:selection:{sel_rel}:{selection.start_line}",
                priority="P0",
                kind="selection",
                title="Selección activa" if not has_selection_mention else "Mención @selección",
                rel_path=sel_rel or None,
                raw_body=selection.text,
                budget_limit=remaining_ctx,
                start_line=selection.start_line,
                end_line=selection.end_line,
                sources=("selection",),
                sensitive_override=bool(sel_priv.blocked),
            ):
                if sel_rel:
                    p0_seed_paths.append(sel_rel)

    for mention in mentions:
        if mention.kind == "selection":
            continue
        res_kind, targets, sym_rec = _resolve_mention_target(mention, indexed_paths, root, workspace)
        if not targets:
            excluded_items.append(
                ExcludedContextItem(
                    rel_path=mention.target,
                    priority="P0",
                    reason="not_found",
                    detail=f"No se encontró coincidencia para {mention.raw}.",
                )
            )
            continue
        for tgt in targets:
            item_kind = (
                "mention_symbol"
                if res_kind == "symbol"
                else ("mention_folder" if res_kind == "folder" else "mention_file")
            )
            item_title = (
                f"Símbolo {sym_rec.qualified_name}"
                if sym_rec is not None
                else (f"Carpeta {mention.target}" if res_kind == "folder" else f"Archivo {PurePosixPath(tgt).name}")
            )
            process_candidate_file(
                tgt,
                priority="P0",
                kind=item_kind,
                title=item_title,
                is_explicit_mention=True,
                symbol_match=sym_rec,
            )

    if active_file:
        norm_active = _normalize_rel(active_file)
        if norm_active and norm_active not in included_paths:
            process_candidate_file(
                norm_active,
                priority="P0",
                kind="active_file",
                title=f"Archivo activo {PurePosixPath(norm_active).name}",
                is_explicit_mention=False,
            )

    if recent_errors and remaining_ctx > 48:
        err_text = "\n".join(str(err).strip() for err in recent_errors if str(err).strip())
        if err_text and not PrivacyGuard.check_content(err_text).blocked:
            try_add_item(
                item_id="P0:errors",
                priority="P0",
                kind="error_context",
                title="Errores recientes de ejecución/diagnósticos",
                rel_path=None,
                raw_body=err_text,
                budget_limit=min(remaining_ctx, max(64, context_budget // 4)),
                sources=("problems",),
            )

    # Reservar una fracción del contexto restante para el Repo-Map P2 si el proyecto tiene varios archivos.
    p2_reserve = min(max(96, context_budget // 5), 512) if (len(indexed_paths) > 1 and remaining_ctx > 240) else 0
    p1_budget_cap = max(0, remaining_ctx - p2_reserve)

    # ------------------------------------------------------------------ P1: Vecinos del grafo + RAG Híbrido RRF
    vector_used = False
    degraded_reason: str | None = None

    if p1_budget_cap > 32:
        # 1. Vecinos inmediatos en `dependency_graph` de los archivos P0.
        neighbor_paths: list[str] = []
        seen_nbrs: set[str] = set()
        if index_db_path(workspace).is_file():
            for seed in p0_seed_paths[:3]:
                nb = get_file_neighbors(workspace, seed, depth=1, auto_sync_if_missing=False)
                for link in (*nb.outgoing, *nb.incoming):
                    if link.rel_path not in included_paths and link.rel_path not in seen_nbrs:
                        seen_nbrs.add(link.rel_path)
                        neighbor_paths.append(link.rel_path)

        for nbr_rel in neighbor_paths[:4]:
            if remaining_ctx <= p2_reserve + 24:
                break
            decoded, priv, _ = _read_workspace_text_checked(root, nbr_rel)
            if decoded is None or priv.blocked:
                continue
            try_add_item(
                item_id=f"P1:neighbor:{nbr_rel}",
                priority="P1",
                kind="graph_neighbor",
                title=f"Dependencia relacionada {PurePosixPath(nbr_rel).name}",
                rel_path=nbr_rel,
                raw_body=decoded,
                budget_limit=min(remaining_ctx - p2_reserve, max(64, p1_budget_cap // 3)),
                sources=("dependency_graph",),
            )

        # 2. Resultados híbridos RRF (`FTS5 + AST + sqlite-vec`).
        clean_q = re.sub(r"@[^\s]+", " ", query or "").strip() or query
        hybrid_res = search_hybrid(
            workspace,
            clean_q,
            limit=8,
            user=user,
            gateway=gateway,
            embed_fn=embed_fn,
            auto_sync_if_missing=False,
            auto_sync_vectors=False,
        )
        vector_used = hybrid_res.vector_used
        degraded_reason = hybrid_res.degraded_reason

        for hit in hybrid_res.hits:
            if remaining_ctx <= p2_reserve + 24:
                break
            if hit.rel_path in included_paths:
                continue
            path_priv = PrivacyGuard.check_path(Path(hit.rel_path))
            if path_priv.blocked or PrivacyGuard.check_content(hit.content).blocked:
                excluded_items.append(
                    ExcludedContextItem(
                        rel_path=hit.rel_path,
                        priority="P1",
                        reason="privacy_guard",
                        rule_id=path_priv.rule_id or "content_secret",
                    )
                )
                continue
            sym_label = f" ({hit.symbol_name})" if hit.symbol_name else ""
            try_add_item(
                item_id=f"P1:hybrid:{hit.chunk_id}",
                priority="P1",
                kind="hybrid_chunk",
                title=f"Fragmento relevante{sym_label}",
                rel_path=hit.rel_path,
                raw_body=hit.content,
                budget_limit=remaining_ctx - p2_reserve,
                start_line=hit.start_line,
                end_line=hit.end_line,
                sources=hit.sources,
            )

    # ------------------------------------------------------------------ P2: Repo-Map compacto + Historial
    if remaining_ctx > 24 and indexed_paths:
        repomap = build_repo_map(
            workspace,
            max_map_tokens=min(remaining_ctx - 16, 1024),
            focus_files=p0_seed_paths or ([_normalize_rel(active_file)] if active_file else ()),
            exclude_files=included_paths,
            query=query,
            token_counter=token_counter,
            auto_sync_if_missing=False,
        )
        if repomap.text.strip():
            try_add_item(
                item_id="P2:repomap",
                priority="P2",
                kind="repomap",
                title="Mapa estructural del repositorio",
                rel_path=None,
                raw_body=repomap.text,
                budget_limit=remaining_ctx,
                sources=("repomap",),
                allow_truncation=False,
            )

    compressed_hist: CompressedHistoryResult | None = None
    actual_history_tokens = 0
    if history_turns:
        avail_for_hist = max(0, total_prompt_budget - fixed_tokens - (context_budget - remaining_ctx))
        compressed_hist = compress_conversation_history(
            history_turns,
            max_history_tokens=avail_for_hist,
            token_counter=token_counter,
        )
        actual_history_tokens = compressed_hist.total_tokens

    # ------------------------------------------------------------------ Invariante matemático final
    def render_context_block(items: Sequence[ContextItem]) -> str:
        if not items:
            return ""
        return "## Contexto del workspace\n\n" + "\n\n".join(it.content for it in items)

    priority_rank = {"P2": 0, "P1": 1, "P0": 2}
    context_text = render_context_block(included_items)
    used_context_tokens = count_tokens(context_text, token_counter)

    # Garantizar estrictamente `fixed_tokens + used_context_tokens + actual_history_tokens <= total_prompt_budget`.
    while included_items and (fixed_tokens + used_context_tokens + actual_history_tokens) > total_prompt_budget:
        drop_idx = min(range(len(included_items)), key=lambda i: (priority_rank[included_items[i].priority], -i))
        dropped = included_items.pop(drop_idx)
        if dropped.rel_path:
            excluded_items.append(
                ExcludedContextItem(rel_path=dropped.rel_path, priority=dropped.priority, reason="budget_exceeded")
            )
        context_text = render_context_block(included_items)
        used_context_tokens = count_tokens(context_text, token_counter)

    if (fixed_tokens + used_context_tokens + actual_history_tokens) > total_prompt_budget and history_turns:
        avail_after_trim = max(0, total_prompt_budget - fixed_tokens - used_context_tokens)
        compressed_hist = compress_conversation_history(
            history_turns,
            max_history_tokens=avail_after_trim,
            token_counter=token_counter,
        )
        actual_history_tokens = compressed_hist.total_tokens

    total_prompt_tokens = fixed_tokens + used_context_tokens + actual_history_tokens
    remaining_total = max(0, total_prompt_budget - total_prompt_tokens)

    return ContextAssemblyResult(
        context_text=context_text,
        query=query,
        effective_n_ctx=n_ctx,
        reserved_output_tokens=reserved_out,
        total_prompt_budget=total_prompt_budget,
        fixed_overhead_tokens=fixed_tokens,
        context_budget=context_budget,
        used_context_tokens=used_context_tokens,
        history_tokens=actual_history_tokens,
        total_prompt_tokens=total_prompt_tokens,
        remaining_tokens=remaining_total,
        destination_is_local=dest_local,
        destination_label=dest_label,
        model_name=resolved_model,
        provider_name=resolved_provider,
        mentions=mentions,
        included_items=tuple(included_items),
        excluded_items=tuple(excluded_items),
        privacy_blocked_files=tuple(privacy_blocked),
        pending_sensitive_confirmations=tuple(confirmations),
        compressed_history=compressed_hist,
        vector_used=vector_used,
        degraded_reason=degraded_reason,
    )
