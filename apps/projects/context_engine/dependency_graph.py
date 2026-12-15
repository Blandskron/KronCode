"""Grafo dirigido de dependencias entre módulos y puente Frontend ↔ Backend (`KC-06-T03`).

Resuelve de forma determinista (sin importar ni ejecutar código del workspace):
- Importaciones Python absolutas, relativas y layouts `src/`.
- Módulos ES6 / CommonJS / TypeScript / CSS (`./`, `../`, `@/`, `index.*`).
- Inclusiones y módulos en Rust (`mod`, `use crate::`), Go, Java/Kotlin/C# y C/C++ (`#include`).
- Relaciones web Django y políglotas: `urlpatterns` (`include`, `views.*`, `name=...`),
  `render(request, 'template.html')`, `{% extends %}`, `{% include %}`, `{% static %}`,
  `{% url %}` y llamadas cliente `fetch('/api/...')` / `<form action>` hacia endpoints backend.
"""

from __future__ import annotations

from collections import defaultdict, deque
from collections.abc import Iterable
from contextlib import closing
from dataclasses import dataclass
import json
from pathlib import Path, PurePosixPath
import re
import sqlite3
from typing import TYPE_CHECKING, Any, Literal

from .ast_indexer import ASTChunk, RawReference

if TYPE_CHECKING:
    from apps.projects.models import Workspace

_DYN_ROUTE_SEGMENT_RE = re.compile(
    r"^(?:\{[^}]+\}|<[^>]+>|:[A-Za-z_][A-Za-z0-9_]*|\([^)]+\)|\[[^\]]+\]|\*+|\d+)$"
)
_JS_EXTENSIONS = (
    "",
    ".ts",
    ".tsx",
    ".js",
    ".jsx",
    ".mjs",
    ".cjs",
    ".vue",
    ".svelte",
    ".astro",
    ".json",
    ".css",
    ".scss",
    "/index.ts",
    "/index.tsx",
    "/index.js",
    "/index.jsx",
    "/index.mjs",
)
_CSS_EXTENSIONS = ("", ".css", ".scss", ".sass", ".less")


@dataclass(frozen=True, slots=True)
class SymbolRecord:
    id: int
    rel_path: str
    name: str
    qualified_name: str
    kind: str
    language: str | None
    signature: str
    parent_name: str | None
    start_line: int
    end_line: int
    docstring: str | None
    metadata: dict[str, Any]


@dataclass(frozen=True, slots=True)
class ResolvedEdge:
    source_path: str
    target_path: str | None
    raw_specifier: str
    edge_kind: str
    imported_symbols: tuple[str, ...]
    line_number: int


@dataclass(frozen=True, slots=True)
class NeighborLink:
    rel_path: str
    direction: Literal["outgoing", "incoming"]
    edge_kind: str
    raw_specifier: str
    imported_symbols: tuple[str, ...]
    line_number: int
    distance: int = 1


@dataclass(frozen=True, slots=True)
class FileNeighbors:
    rel_path: str
    outgoing: tuple[NeighborLink, ...]
    incoming: tuple[NeighborLink, ...]

    @property
    def all_paths(self) -> tuple[str, ...]:
        ordered: list[str] = []
        seen: set[str] = set()
        for item in (*self.outgoing, *self.incoming):
            if item.rel_path not in seen:
                seen.add(item.rel_path)
                ordered.append(item.rel_path)
        return tuple(ordered)


@dataclass(frozen=True, slots=True)
class DependencyGraph:
    nodes: tuple[str, ...]
    edges: tuple[ResolvedEdge, ...]


def _norm_posix(path_str: str) -> str | None:
    """Normaliza una ruta POSIX relativa rechazando cualquier intento de escapar sobre la raíz (`..`)."""
    raw = path_str.strip().replace("\\", "/")
    parts: list[str] = []
    for seg in raw.split("/"):
        if not seg or seg == ".":
            continue
        if seg == "..":
            if not parts:
                return None
            parts.pop()
        else:
            parts.append(seg)
    return "/".join(parts)


def _route_to_segments(route: str) -> tuple[str, ...]:
    cleaned = route.strip()
    for prefix in ("http://", "https://", "ws://", "wss://"):
        if cleaned.lower().startswith(prefix):
            slash = cleaned.find("/", len(prefix))
            cleaned = cleaned[slash:] if slash >= 0 else "/"
            break
    q_idx = cleaned.find("?")
    if q_idx >= 0:
        cleaned = cleaned[:q_idx]
    segs: list[str] = []
    for part in cleaned.strip("/").split("/"):
        if not part:
            continue
        if _DYN_ROUTE_SEGMENT_RE.match(part) or "<" in part or "{" in part:
            segs.append("*")
        else:
            segs.append(part.lower())
    return tuple(segs)


def _segments_match(pattern_segs: tuple[str, ...], call_segs: tuple[str, ...]) -> bool:
    if not pattern_segs or len(pattern_segs) != len(call_segs):
        return False
    for pat, cal in zip(pattern_segs, call_segs):
        if pat == "*" or cal == "*":
            continue
        if pat != cal:
            return False
    return True


class WorkspaceLookupIndex:
    """Índice O(1) en memoria de rutas, plantillas, estáticos y endpoints del workspace."""

    def __init__(
        self,
        all_paths: Iterable[str],
        endpoint_rows: Iterable[tuple[str, str, str]] = (),
    ) -> None:
        sorted_paths = sorted(set(all_paths))
        self.path_set: set[str] = set(sorted_paths)
        self.lower_map: dict[str, str] = {p.lower(): p for p in sorted_paths}
        self.by_template_suffix: dict[str, list[str]] = defaultdict(list)
        self.by_static_suffix: dict[str, list[str]] = defaultdict(list)
        self.go_dir_files: dict[str, list[str]] = defaultdict(list)
        self.java_suffix_map: dict[str, list[str]] = defaultdict(list)
        self.header_suffix_map: dict[str, list[str]] = defaultdict(list)

        has_src = False
        has_backend = False
        has_app = False

        for rel in sorted_paths:
            if rel.startswith("src/"):
                has_src = True
            elif rel.startswith("backend/"):
                has_backend = True
            elif rel.startswith("app/"):
                has_app = True

            # Índices de sufijos para plantillas (`templates/...`) y estáticos (`static/...`).
            if rel.startswith("templates/"):
                self.by_template_suffix[rel[len("templates/"):]].append(rel)
            if "/templates/" in rel:
                _, after = rel.split("/templates/", 1)
                if rel not in self.by_template_suffix[after]:
                    self.by_template_suffix[after].append(rel)

            if rel.startswith("static/"):
                self.by_static_suffix[rel[len("static/"):]].append(rel)
            if "/static/" in rel:
                _, after_st = rel.split("/static/", 1)
                if rel not in self.by_static_suffix[after_st]:
                    self.by_static_suffix[after_st].append(rel)

            if rel.endswith(".go") and not rel.endswith("_test.go"):
                parent = str(PurePosixPath(rel).parent)
                self.go_dir_files["" if parent == "." else parent].append(rel)
            elif rel.endswith((".java", ".kt", ".cs")):
                no_ext = rel.rsplit(".", 1)[0]
                parts = no_ext.split("/")
                for idx in range(len(parts)):
                    self.java_suffix_map["/".join(parts[idx:])].append(rel)
            elif rel.endswith((".h", ".hpp", ".hh")):
                parts = rel.split("/")
                for idx in range(len(parts)):
                    self.header_suffix_map["/".join(parts[idx:])].append(rel)

        roots = [""]
        if has_src:
            roots.append("src/")
        if has_backend:
            roots.append("backend/")
        if has_app:
            roots.append("app/")
        self.python_roots: tuple[str, ...] = tuple(roots)

        # Construcción del mapa de rutas web y nombres `urlpatterns` (incluyendo prefijos `include(...)`).
        self.url_name_to_files: dict[str, list[str]] = defaultdict(list)
        self.route_patterns: list[tuple[tuple[str, ...], str]] = []

        include_links: list[tuple[str, str, str]] = []
        parsed_endpoints: list[tuple[str, str, dict[str, Any]]] = []
        for ep_path, ep_name, meta_raw in endpoint_rows:
            try:
                meta = json.loads(meta_raw) if meta_raw else {}
            except ValueError:
                meta = {}
            parsed_endpoints.append((ep_path, ep_name, meta))
            inc_mod = meta.get("include")
            inc_route = meta.get("route") or ep_name
            if inc_mod and inc_route is not None:
                for target_urls in self._resolve_python_module(ep_path, str(inc_mod), ()):
                    include_links.append((ep_path, target_urls, str(inc_route)))

        # Propagar prefijos encadenados (`root urls.py` -> `api/urls.py` -> `app/urls.py`) evitando ciclos.
        includes_by_target: dict[str, list[str]] = defaultdict(list)
        for src_u, tgt_u, seg_prefix in include_links:
            includes_by_target[tgt_u].append(seg_prefix)
        for _ in range(3):
            changed = False
            for src_u, tgt_u, seg_prefix in include_links:
                for parent_pref in list(includes_by_target.get(src_u, ())):
                    joined_pref = "/" + "/".join(
                        p for p in (parent_pref.strip("/"), seg_prefix.strip("/")) if p
                    )
                    if joined_pref not in includes_by_target[tgt_u]:
                        includes_by_target[tgt_u].append(joined_pref)
                        changed = True
            if not changed:
                break

        for ep_path, ep_name, meta in parsed_endpoints:
            if meta.get("include"):
                continue
            handler_files = [ep_path]
            view_ref = str(meta.get("view") or "").strip()
            if view_ref and "." in view_ref:
                mod_head = view_ref.split(".", 1)[0]
                src_dir = PurePosixPath(ep_path).parent
                sib_cand = f"{src_dir.as_posix()}/{mod_head}.py" if str(src_dir) != "." else f"{mod_head}.py"
                sib_hit = self.match_exact(sib_cand)
                if sib_hit and sib_hit not in handler_files:
                    handler_files.append(sib_hit)

            url_name = str(meta.get("url_name") or "").strip()
            if url_name:
                for hf in handler_files:
                    if hf not in self.url_name_to_files[url_name]:
                        self.url_name_to_files[url_name].append(hf)

            base_route = str(meta.get("route") or ep_name or "").strip()
            if not base_route:
                continue
            prefixes = includes_by_target.get(ep_path) or [""]
            for pref in prefixes:
                composed = "/" + "/".join(
                    p for p in (pref.strip("/"), base_route.strip("/")) if p
                )
                segs = _route_to_segments(composed)
                if segs:
                    for hf in handler_files:
                        self.route_patterns.append((segs, hf))

    def match_exact(self, candidate: str | None) -> str | None:
        if not candidate:
            return None
        if candidate in self.path_set:
            return candidate
        return self.lower_map.get(candidate.lower())

    def _resolve_python_module(
        self,
        source_path: str,
        raw_specifier: str,
        imported_symbols: tuple[str, ...],
    ) -> list[str]:
        spec = raw_specifier.strip()
        if not spec:
            return []

        dots = len(spec) - len(spec.lstrip("."))
        remainder = spec[dots:].strip(".")
        base_candidates: list[str] = []

        if dots > 0:
            src_dir = PurePosixPath(source_path).parent
            cur_parts = [] if str(src_dir) == "." else list(src_dir.parts)
            up = dots - 1
            if up > len(cur_parts):
                return []
            anchor = cur_parts[: len(cur_parts) - up]
            if remainder:
                anchor.extend(remainder.split("."))
            base_candidates.append("/".join(anchor))
        else:
            rel_mod = remainder.replace(".", "/")
            for root_prefix in self.python_roots:
                base_candidates.append(f"{root_prefix}{rel_mod}".strip("/"))

        resolved: list[str] = []

        def add_if_found(cand: str) -> bool:
            hit = self.match_exact(cand)
            if hit and hit != source_path and hit not in resolved:
                resolved.append(hit)
                return True
            return False

        for base in base_candidates:
            # 1. Verificar si los símbolos importados (`from pkg import mod_a, mod_b`) son submódulos reales.
            matched_submod = False
            for sym in imported_symbols:
                if not sym or sym == "*":
                    continue
                sub_prefix = f"{base}/{sym}" if base else sym
                if add_if_found(f"{sub_prefix}.py") or add_if_found(f"{sub_prefix}.pyi") or add_if_found(
                    f"{sub_prefix}/__init__.py"
                ):
                    matched_submod = True

            # 2. Si no era un submódulo (o no había lista de símbolos), resolver el módulo/paquete en sí.
            if not matched_submod and base:
                if not add_if_found(f"{base}.py") and not add_if_found(f"{base}.pyi"):
                    add_if_found(f"{base}/__init__.py")
            elif not matched_submod and not base and dots > 0:
                src_dir = PurePosixPath(source_path).parent
                init_cand = "__init__.py" if str(src_dir) == "." else f"{src_dir.as_posix()}/__init__.py"
                add_if_found(init_cand)

        return resolved

    def _resolve_js_like(self, source_path: str, raw_specifier: str) -> list[str]:
        spec = raw_specifier.strip().split("?", 1)[0].split("#", 1)[0]
        if not spec or spec.startswith(("http://", "https://", "data:", "node:")):
            return []

        src_dir = PurePosixPath(source_path).parent
        src_dir_str = "" if str(src_dir) == "." else src_dir.as_posix()
        bases: list[str] = []

        if spec.startswith("."):
            joined = _norm_posix(f"{src_dir_str}/{spec}" if src_dir_str else spec)
            if joined:
                bases.append(joined)
        elif spec.startswith(("@/", "~/")):
            tail = spec[2:]
            bases.extend([f"src/{tail}", tail])
        elif spec.startswith(("/static/", "static/")):
            clean_st = spec.lstrip("/")
            if clean_st.startswith("static/"):
                st_key = clean_st[len("static/"):]
                if st_key in self.by_static_suffix:
                    return [p for p in self.by_static_suffix[st_key] if p != source_path]
            bases.append(clean_st)
        elif spec.startswith("/"):
            norm = _norm_posix(spec.lstrip("/"))
            if norm:
                bases.append(norm)
        else:
            # Puede ser alias tsconfig/webpack relativo a `src/` o raíz (si no coincide, es paquete npm externo -> `[]`).
            norm = _norm_posix(spec)
            if norm and "/" in norm:
                bases.extend([norm, f"src/{norm}"])

        for base in bases:
            for ext in _JS_EXTENSIONS:
                hit = self.match_exact(f"{base}{ext}")
                if hit and hit != source_path:
                    return [hit]
        return []

    def _resolve_css(self, source_path: str, raw_specifier: str) -> list[str]:
        spec = raw_specifier.strip().split("?", 1)[0].split("#", 1)[0]
        if not spec:
            return []
        src_dir = PurePosixPath(source_path).parent
        src_dir_str = "" if str(src_dir) == "." else src_dir.as_posix()
        candidates: list[str] = []
        if spec.startswith(("/static/", "static/")):
            st_key = spec.lstrip("/").removeprefix("static/")
            if st_key in self.by_static_suffix:
                return [p for p in self.by_static_suffix[st_key] if p != source_path]
        rel_joined = _norm_posix(f"{src_dir_str}/{spec}" if src_dir_str else spec)
        if rel_joined:
            candidates.append(rel_joined)
            p_obj = PurePosixPath(rel_joined)
            if not p_obj.name.startswith("_"):
                partial = f"{p_obj.parent.as_posix()}/_{p_obj.name}" if str(p_obj.parent) != "." else f"_{p_obj.name}"
                candidates.append(partial)

        for cand in candidates:
            for ext in _CSS_EXTENSIONS:
                hit = self.match_exact(f"{cand}{ext}")
                if hit and hit != source_path:
                    return [hit]
        return []

    def _resolve_rust(self, source_path: str, raw_specifier: str) -> list[str]:
        src_p = PurePosixPath(source_path)
        src_dir = "" if str(src_p.parent) == "." else src_p.parent.as_posix()

        if raw_specifier.startswith("mod:"):
            mod_name = raw_specifier[4:].strip()
            if not mod_name:
                return []
            bases = [src_dir]
            if src_p.name not in {"main.rs", "lib.rs", "mod.rs"}:
                sub = f"{src_dir}/{src_p.stem}" if src_dir else src_p.stem
                bases.insert(0, sub)
            for b_dir in bases:
                prefix = f"{b_dir}/{mod_name}" if b_dir else mod_name
                for cand in (f"{prefix}.rs", f"{prefix}/mod.rs"):
                    hit = self.match_exact(cand)
                    if hit and hit != source_path:
                        return [hit]
            return []

        clean = raw_specifier.split("{", 1)[0].strip().rstrip(":")
        parts = [seg for seg in clean.split("::") if seg]
        if not parts:
            return []

        if parts[0] == "crate":
            # Determinar raíz del crate (`src` o carpeta ancestro con `lib.rs`/`main.rs`).
            crate_root = "src" if "src" in src_p.parts else src_dir
            parts = parts[1:]
            base_dir = crate_root
        elif parts[0] == "self":
            parts = parts[1:]
            base_dir = src_dir
        elif parts[0] == "super":
            parent_p = src_p.parent.parent
            base_dir = "" if str(parent_p) == "." else parent_p.as_posix()
            parts = parts[1:]
        else:
            return []

        for length in range(len(parts), 0, -1):
            sub_path = "/".join(parts[:length])
            full = _norm_posix(f"{base_dir}/{sub_path}" if base_dir else sub_path)
            if not full:
                continue
            for cand in (f"{full}.rs", f"{full}/mod.rs"):
                hit = self.match_exact(cand)
                if hit and hit != source_path:
                    return [hit]
        return []

    def _resolve_go(self, source_path: str, raw_specifier: str) -> list[str]:
        spec = raw_specifier.strip().strip("/")
        if not spec or "." not in spec.split("/", 1)[0]:
            # Paquete de stdlib de Go (ej. `fmt`, `net/http`) -> externo.
            if spec in self.go_dir_files:
                return [p for p in self.go_dir_files[spec][:2] if p != source_path]
            return []
        parts = spec.split("/")
        for idx in range(1, len(parts)):
            sub_dir = "/".join(parts[idx:])
            if sub_dir in self.go_dir_files:
                return [p for p in self.go_dir_files[sub_dir][:3] if p != source_path]
        return []

    def _resolve_java_like(self, source_path: str, raw_specifier: str) -> list[str]:
        spec = raw_specifier.strip().rstrip(".*")
        if not spec:
            return []
        slash_spec = spec.replace(".", "/")
        hits = self.java_suffix_map.get(slash_spec, [])
        return [p for p in hits[:2] if p != source_path]

    def _resolve_c_cpp(self, source_path: str, raw_specifier: str) -> list[str]:
        spec = raw_specifier.strip().replace("\\", "/")
        if not spec:
            return []
        src_dir = PurePosixPath(source_path).parent
        src_dir_str = "" if str(src_dir) == "." else src_dir.as_posix()
        rel_cand = _norm_posix(f"{src_dir_str}/{spec}" if src_dir_str else spec)
        for cand in (rel_cand, _norm_posix(f"include/{spec}"), _norm_posix(f"src/{spec}"), _norm_posix(spec)):
            hit = self.match_exact(cand)
            if hit and hit != source_path:
                return [hit]
        suffix_hits = [p for p in self.header_suffix_map.get(spec, []) if p != source_path]
        if len(suffix_hits) == 1:
            return suffix_hits
        return []

    def resolve_reference(
        self,
        ref: RawReference,
        *,
        local_symbol_targets: dict[str, str] | None = None,
    ) -> list[str]:
        """Resuelve una `RawReference` a 0..N rutas POSIX internas del workspace."""
        src = ref.source_path
        spec = ref.raw_specifier.strip()
        kind = ref.edge_kind
        suffix = PurePosixPath(src).suffix.lower()

        if kind in {"view_renders_template", "template_extends", "template_includes"}:
            clean_tpl = spec.lstrip("/")
            if clean_tpl in self.by_template_suffix:
                return [p for p in self.by_template_suffix[clean_tpl] if p != src]
            src_dir = PurePosixPath(src).parent
            rel_tpl = _norm_posix(f"{src_dir.as_posix()}/{clean_tpl}" if str(src_dir) != "." else clean_tpl)
            for cand in (rel_tpl, _norm_posix(f"templates/{clean_tpl}"), _norm_posix(clean_tpl)):
                hit = self.match_exact(cand)
                if hit and hit != src:
                    return [hit]
            return []

        if kind == "template_static":
            clean_st = spec.lstrip("/")
            if clean_st.startswith("static/"):
                clean_st = clean_st[len("static/"):]
            if clean_st in self.by_static_suffix:
                return [p for p in self.by_static_suffix[clean_st] if p != src]
            hit = self.match_exact(_norm_posix(f"static/{clean_st}")) or self.match_exact(_norm_posix(clean_st))
            return [hit] if (hit and hit != src) else []

        if kind == "template_url_reverse":
            url_key = spec.rsplit(":", 1)[-1].strip()
            targets = [p for p in self.url_name_to_files.get(url_key, []) if p != src]
            return targets

        if kind == "frontend_calls_endpoint":
            call_segs = _route_to_segments(spec)
            if not call_segs:
                return []
            matched: list[str] = []
            for pat_segs, ep_file in self.route_patterns:
                if ep_file != src and _segments_match(pat_segs, call_segs) and ep_file not in matched:
                    matched.append(ep_file)
            return matched

        if kind == "include_urls":
            return self._resolve_python_module(src, spec, ())

        if kind == "url_callback":
            root_sym = spec.split(".", 1)[0]
            if local_symbol_targets and root_sym in local_symbol_targets:
                tgt = local_symbol_targets[root_sym]
                return [tgt] if tgt != src else []
            # Si `views.fn` referencia un hermano en el mismo paquete.
            src_dir = PurePosixPath(src).parent
            sib = _norm_posix(f"{src_dir.as_posix()}/{root_sym}.py" if str(src_dir) != "." else f"{root_sym}.py")
            hit = self.match_exact(sib)
            return [hit] if (hit and hit != src) else []

        # `kind == "import"` según lenguaje del archivo origen.
        if suffix in {".py", ".pyi", ".pyw"}:
            return self._resolve_python_module(src, spec, ref.imported_symbols)
        if suffix in {".js", ".mjs", ".cjs", ".jsx", ".ts", ".tsx", ".mts", ".cts", ".vue", ".svelte", ".astro"}:
            return self._resolve_js_like(src, spec)
        if suffix in {".css", ".scss", ".sass", ".less"}:
            return self._resolve_css(src, spec)
        if suffix == ".rs":
            return self._resolve_rust(src, spec)
        if suffix == ".go":
            return self._resolve_go(src, spec)
        if suffix in {".java", ".kt", ".kts", ".cs"}:
            return self._resolve_java_like(src, spec)
        if suffix in {".c", ".h", ".cpp", ".cc", ".cxx", ".hpp", ".hh"}:
            return self._resolve_c_cpp(src, spec)
        return []


def resolve_references_for_source(
    lookup: WorkspaceLookupIndex,
    source_path: str,
    refs: Iterable[RawReference],
) -> list[ResolvedEdge]:
    """Convierte las referencias crudas de un archivo en aristas `ResolvedEdge` deduplicadas."""
    ref_list = list(refs)
    if not ref_list:
        return []

    local_sym_map: dict[str, str] = {}
    preliminary: list[tuple[RawReference, list[str]]] = []

    for ref in ref_list:
        if ref.edge_kind == "url_callback":
            preliminary.append((ref, []))
            continue
        targets = lookup.resolve_reference(ref)
        preliminary.append((ref, targets))
        if ref.edge_kind == "import" and targets:
            if len(targets) == 1:
                # Asociar tanto el nombre del módulo destino como los símbolos importados.
                tgt = targets[0]
                stem = PurePosixPath(tgt).stem
                if stem != "__init__":
                    local_sym_map.setdefault(stem, tgt)
                for sym in ref.imported_symbols:
                    if sym and sym != "*":
                        local_sym_map.setdefault(sym, tgt)
            else:
                for tgt in targets:
                    stem = PurePosixPath(tgt).stem
                    local_sym_map.setdefault(stem, tgt)

    edges: list[ResolvedEdge] = []
    seen_keys: set[tuple[str, str | None, str, str]] = set()

    for ref, pre_targets in preliminary:
        targets = (
            lookup.resolve_reference(ref, local_symbol_targets=local_sym_map)
            if ref.edge_kind == "url_callback"
            else pre_targets
        )
        if not targets:
            # Registrar la referencia externa / no resuelta con `target_path = None` (excepto callbacks redundantes).
            if ref.edge_kind == "url_callback":
                continue
            dedup_key = (source_path, None, ref.edge_kind, ref.raw_specifier)
            if dedup_key not in seen_keys:
                seen_keys.add(dedup_key)
                edges.append(
                    ResolvedEdge(
                        source_path=source_path,
                        target_path=None,
                        raw_specifier=ref.raw_specifier,
                        edge_kind=ref.edge_kind,
                        imported_symbols=ref.imported_symbols,
                        line_number=ref.line_number,
                    )
                )
        else:
            for tgt in targets:
                edge_kind = "import" if ref.edge_kind == "url_callback" else ref.edge_kind
                dedup_key = (source_path, tgt, edge_kind, ref.raw_specifier)
                if dedup_key in seen_keys:
                    continue
                seen_keys.add(dedup_key)
                edges.append(
                    ResolvedEdge(
                        source_path=source_path,
                        target_path=tgt,
                        raw_specifier=ref.raw_specifier,
                        edge_kind=edge_kind,
                        imported_symbols=ref.imported_symbols,
                        line_number=ref.line_number,
                    )
                )

    return edges


def build_lookup_from_conn(conn: sqlite3.Connection) -> WorkspaceLookupIndex:
    all_paths = [row[0] for row in conn.execute("SELECT rel_path FROM indexed_files").fetchall()]
    ep_rows = conn.execute(
        "SELECT rel_path, name, metadata_json FROM code_symbols WHERE kind = 'endpoint'"
    ).fetchall()
    return WorkspaceLookupIndex(all_paths, ep_rows)


def rebuild_source_edges_in_conn(
    conn: sqlite3.Connection,
    lookup: WorkspaceLookupIndex,
    source_paths: Iterable[str],
) -> None:
    """Re-resuelve únicamente las aristas salientes de los archivos indicados."""
    for src in source_paths:
        raw_rows = conn.execute(
            """
            SELECT raw_specifier, edge_kind, imported_symbols, line_number
            FROM raw_module_refs
            WHERE source_path = ?
            ORDER BY id ASC
            """,
            (src,),
        ).fetchall()
        refs = [
            RawReference(
                source_path=src,
                raw_specifier=str(r[0]),
                edge_kind=str(r[1]),
                imported_symbols=tuple(s for s in str(r[2] or "").split(",") if s),
                line_number=int(r[3]),
            )
            for r in raw_rows
        ]
        resolved = resolve_references_for_source(lookup, src, refs)
        conn.execute("DELETE FROM module_edges WHERE source_path = ?", (src,))
        if resolved:
            conn.executemany(
                """
                INSERT INTO module_edges(source_path, target_path, raw_specifier, edge_kind, imported_symbols, line_number)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                [
                    (
                        e.source_path,
                        e.target_path,
                        e.raw_specifier,
                        e.edge_kind,
                        ",".join(e.imported_symbols),
                        e.line_number,
                    )
                    for e in resolved
                ],
            )


def rebuild_all_edges_in_conn(conn: sqlite3.Connection) -> None:
    """Re-resuelve `module_edges` para todo el workspace desde `raw_module_refs` (sin re-parsear AST)."""
    lookup = build_lookup_from_conn(conn)
    grouped: dict[str, list[RawReference]] = defaultdict(list)
    for src, spec, kind, syms, line_no in conn.execute(
        "SELECT source_path, raw_specifier, edge_kind, imported_symbols, line_number FROM raw_module_refs ORDER BY id ASC"
    ).fetchall():
        grouped[str(src)].append(
            RawReference(
                source_path=str(src),
                raw_specifier=str(spec),
                edge_kind=str(kind),
                imported_symbols=tuple(s for s in str(syms or "").split(",") if s),
                line_number=int(line_no),
            )
        )

    conn.execute("DELETE FROM module_edges")
    rows_to_insert: list[tuple[str, str | None, str, str, str, int]] = []
    for src, refs in grouped.items():
        for e in resolve_references_for_source(lookup, src, refs):
            rows_to_insert.append(
                (
                    e.source_path,
                    e.target_path,
                    e.raw_specifier,
                    e.edge_kind,
                    ",".join(e.imported_symbols),
                    e.line_number,
                )
            )
    if rows_to_insert:
        conn.executemany(
            """
            INSERT INTO module_edges(source_path, target_path, raw_specifier, edge_kind, imported_symbols, line_number)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            rows_to_insert,
        )


# ---------------------------------------------------------------------------
# Consultas de Alto Nivel sobre Símbolos, Chunks y Grafo de Vecinos
# ---------------------------------------------------------------------------


def _ensure_index_ready(workspace: "Workspace", auto_sync_if_missing: bool):
    from .index_store import _lock_for, _open_connection, index_db_path, sync_workspace_index

    db_path = index_db_path(workspace)
    if not db_path.is_file():
        if not auto_sync_if_missing:
            return None, None, None
        sync_workspace_index(workspace)
    return db_path, _lock_for(db_path), _open_connection


def _row_to_symbol(row: tuple[Any, ...]) -> SymbolRecord:
    try:
        meta = json.loads(row[11]) if row[11] else {}
    except ValueError:
        meta = {}
    return SymbolRecord(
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


def search_symbols(
    workspace: "Workspace",
    query: str = "",
    *,
    kind: str | None = None,
    rel_path: str | None = None,
    language: str | None = None,
    limit: int = 50,
    auto_sync_if_missing: bool = True,
) -> list[SymbolRecord]:
    """Busca símbolos AST por nombre/nombre cualificado con filtros opcionales."""
    if limit <= 0:
        return []
    db_path, lock, opener = _ensure_index_ready(workspace, auto_sync_if_missing)
    if db_path is None:
        return []

    cleaned_q = (query or "").strip()
    clauses: list[str] = []
    params: list[Any] = []

    if rel_path:
        norm_rel = rel_path.strip().replace("\\", "/").lstrip("/")
        clauses.append("rel_path = ?")
        params.append(norm_rel)
    if kind:
        clauses.append("kind = ?")
        params.append(kind)
    if language:
        clauses.append("language = ?")
        params.append(language)
    if cleaned_q:
        escaped = cleaned_q.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
        clauses.append("(name LIKE ? ESCAPE '\\' OR qualified_name LIKE ? ESCAPE '\\')")
        like_pat = f"%{escaped}%"
        params.extend([like_pat, like_pat])

    where_sql = (" WHERE " + " AND ".join(clauses)) if clauses else ""
    if cleaned_q:
        order_sql = """
            ORDER BY
                CASE
                    WHEN LOWER(name) = LOWER(?) THEN 0
                    WHEN LOWER(qualified_name) = LOWER(?) THEN 1
                    WHEN LOWER(name) LIKE LOWER(?) ESCAPE '\\' THEN 2
                    ELSE 3
                END ASC,
                rel_path ASC,
                start_line ASC
            LIMIT ?
        """
        prefix_pat = cleaned_q.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"
        params.extend([cleaned_q, cleaned_q, prefix_pat, int(limit)])
    else:
        order_sql = " ORDER BY rel_path ASC, start_line ASC LIMIT ?"
        params.append(int(limit))

    sql = (
        "SELECT id, rel_path, name, qualified_name, kind, language, signature, "
        "parent_name, start_line, end_line, docstring, metadata_json "
        "FROM code_symbols" + where_sql + order_sql
    )

    with lock, closing(opener(db_path)) as conn:
        rows = conn.execute(sql, params).fetchall()
    return [_row_to_symbol(r) for r in rows]


def get_file_outline(
    workspace: "Workspace",
    rel_path: str,
    *,
    auto_sync_if_missing: bool = True,
) -> list[SymbolRecord]:
    """Devuelve todos los símbolos estructurados de un archivo ordenados por línea de inicio."""
    norm_rel = rel_path.strip().replace("\\", "/").lstrip("/")
    return search_symbols(
        workspace,
        "",
        rel_path=norm_rel,
        limit=1000,
        auto_sync_if_missing=auto_sync_if_missing,
    )


def get_ast_chunks(
    workspace: "Workspace",
    rel_path: str | None = None,
    *,
    auto_sync_if_missing: bool = True,
) -> list[ASTChunk]:
    """Recupera los chunks sintácticos (`ast_chunks`) de un archivo o de todo el workspace."""
    db_path, lock, opener = _ensure_index_ready(workspace, auto_sync_if_missing)
    if db_path is None:
        return []

    sql = (
        "SELECT chunk_id, rel_path, chunk_index, symbol_name, symbol_kind, "
        "language, start_line, end_line, content_sha256, content FROM ast_chunks"
    )
    params: list[Any] = []
    if rel_path is not None:
        norm_rel = rel_path.strip().replace("\\", "/").lstrip("/")
        sql += " WHERE rel_path = ?"
        params.append(norm_rel)
    sql += " ORDER BY rel_path ASC, chunk_index ASC"

    with lock, closing(opener(db_path)) as conn:
        rows = conn.execute(sql, params).fetchall()

    return [
        ASTChunk(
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
    ]


def get_file_neighbors(
    workspace: "Workspace",
    rel_path: str,
    *,
    depth: int = 1,
    include_reverse: bool = True,
    auto_sync_if_missing: bool = True,
) -> FileNeighbors:
    """Construye el vecindario saliente y entrante de un archivo en el grafo (seguro ante ciclos)."""
    norm_rel = rel_path.strip().replace("\\", "/").lstrip("/")
    if depth <= 0:
        return FileNeighbors(rel_path=norm_rel, outgoing=(), incoming=())

    db_path, lock, opener = _ensure_index_ready(workspace, auto_sync_if_missing)
    if db_path is None:
        return FileNeighbors(rel_path=norm_rel, outgoing=(), incoming=())

    with lock, closing(opener(db_path)) as conn:
        edge_rows = conn.execute(
            """
            SELECT source_path, target_path, raw_specifier, edge_kind, imported_symbols, line_number
            FROM module_edges
            WHERE target_path IS NOT NULL
            ORDER BY source_path ASC, line_number ASC
            """
        ).fetchall()

    out_adj: dict[str, list[tuple[str, str, str, tuple[str, ...], int]]] = defaultdict(list)
    in_adj: dict[str, list[tuple[str, str, str, tuple[str, ...], int]]] = defaultdict(list)
    for src, tgt, spec, kind, syms, line_no in edge_rows:
        sym_tuple = tuple(s for s in str(syms or "").split(",") if s)
        out_adj[str(src)].append((str(tgt), str(kind), str(spec), sym_tuple, int(line_no)))
        in_adj[str(tgt)].append((str(src), str(kind), str(spec), sym_tuple, int(line_no)))

    def bfs(
        adjacency: dict[str, list[tuple[str, str, str, tuple[str, ...], int]]],
        direction: Literal["outgoing", "incoming"],
    ) -> tuple[NeighborLink, ...]:
        visited: set[str] = {norm_rel}
        queue: deque[tuple[str, int]] = deque([(norm_rel, 0)])
        collected: list[NeighborLink] = []
        while queue:
            current, dist = queue.popleft()
            if dist >= depth:
                continue
            for peer, kind, spec, syms, line_no in adjacency.get(current, ()):
                if peer == norm_rel:
                    continue
                next_dist = dist + 1
                if peer not in visited:
                    visited.add(peer)
                    collected.append(
                        NeighborLink(
                            rel_path=peer,
                            direction=direction,
                            edge_kind=kind,
                            raw_specifier=spec,
                            imported_symbols=syms,
                            line_number=line_no,
                            distance=next_dist,
                        )
                    )
                    queue.append((peer, next_dist))
        return tuple(collected)

    outgoing = bfs(out_adj, "outgoing")
    incoming = bfs(in_adj, "incoming") if include_reverse else ()
    return FileNeighbors(rel_path=norm_rel, outgoing=outgoing, incoming=incoming)


def get_dependency_graph(
    workspace: "Workspace",
    *,
    internal_only: bool = True,
    auto_sync_if_missing: bool = True,
) -> DependencyGraph:
    """Devuelve la instantánea completa de nodos y aristas dirigidas del workspace (lista para `KC-06-T04`)."""
    db_path, lock, opener = _ensure_index_ready(workspace, auto_sync_if_missing)
    if db_path is None:
        return DependencyGraph(nodes=(), edges=())

    edge_sql = (
        "SELECT source_path, target_path, raw_specifier, edge_kind, imported_symbols, line_number "
        "FROM module_edges"
    )
    if internal_only:
        edge_sql += " WHERE target_path IS NOT NULL"
    edge_sql += " ORDER BY source_path ASC, line_number ASC"

    with lock, closing(opener(db_path)) as conn:
        nodes = tuple(r[0] for r in conn.execute("SELECT rel_path FROM indexed_files ORDER BY rel_path ASC").fetchall())
        rows = conn.execute(edge_sql).fetchall()

    edges = tuple(
        ResolvedEdge(
            source_path=str(r[0]),
            target_path=str(r[1]) if r[1] is not None else None,
            raw_specifier=str(r[2]),
            edge_kind=str(r[3]),
            imported_symbols=tuple(s for s in str(r[4] or "").split(",") if s),
            line_number=int(r[5]),
        )
        for r in rows
    )
    return DependencyGraph(nodes=nodes, edges=edges)
