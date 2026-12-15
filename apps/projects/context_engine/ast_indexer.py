"""Indexador sintáctico AST multi-lenguaje con Tree-sitter (`KC-06-T03`).

Opera exclusivamente sobre bytes UTF-8 en memoria en modo de solo lectura:
jamás importa, evalúa ni ejecuta código del repositorio analizado (`ADR-0009`).
"""

from __future__ import annotations

from dataclasses import dataclass, field
import hashlib
import importlib
from pathlib import Path
import re
from threading import Lock, local
from typing import Any

from tree_sitter import Language, Node, Parser

from .scanner import _is_minified_or_sourcemap, detect_language

MAX_AST_LINE_CHARS = 10_000
DEFAULT_MAX_CHUNK_CHARS = 2_400
_MAX_DOCSTRING_CHARS = 480
_MAX_SIGNATURE_CHARS = 260

_GRAMMAR_LOCK = Lock()
_UNAVAILABLE_GRAMMARS: set[str] = set()
_LANGUAGE_CACHE: dict[str, Language] = {}
_THREAD_PARSERS = local()

# Mapa determinista de extensión / lenguaje a cadena de gramáticas precompiladas offline.
# En Windows con Smart App Control activo, `scss` actúa como respaldo compatible de `css`.
_EXTENSION_GRAMMARS: dict[str, tuple[str, ...]] = {
    ".py": ("python",),
    ".pyi": ("python",),
    ".pyw": ("python",),
    ".js": ("javascript",),
    ".mjs": ("javascript",),
    ".cjs": ("javascript",),
    ".jsx": ("javascript",),
    ".ts": ("typescript",),
    ".mts": ("typescript",),
    ".cts": ("typescript",),
    ".tsx": ("tsx", "typescript"),
    ".html": ("html",),
    ".htm": ("html",),
    ".jinja": ("html",),
    ".jinja2": ("html",),
    ".css": ("css", "scss"),
    ".less": ("scss", "css"),
    ".scss": ("scss",),
    ".sass": ("scss",),
    ".json": ("json",),
    ".jsonc": ("json",),
    ".rs": ("rust",),
    ".go": ("go",),
    ".java": ("java",),
    ".kt": ("kotlin",),
    ".kts": ("kotlin",),
    ".c": ("c", "cpp"),
    ".h": ("cpp", "c"),
    ".cpp": ("cpp",),
    ".cc": ("cpp",),
    ".cxx": ("cpp",),
    ".hpp": ("cpp",),
    ".hh": ("cpp",),
    ".cs": ("csharp",),
    ".php": ("php",),
    ".rb": ("ruby",),
    ".swift": ("swift",),
    ".scala": ("scala",),
    ".lua": ("lua",),
    ".r": ("r",),
    ".ex": ("elixir",),
    ".exs": ("elixir",),
    ".sh": ("bash",),
    ".bash": ("bash",),
    ".zsh": ("bash",),
    ".sql": ("sql",),
    ".graphql": ("graphql",),
    ".gql": ("graphql",),
    ".proto": ("proto",),
    ".yaml": ("yaml",),
    ".yml": ("yaml",),
    ".toml": ("toml",),
    ".ini": ("ini",),
    ".cfg": ("ini",),
    ".md": ("markdown",),
    ".mdx": ("markdown",),
    ".vue": ("vue", "html"),
    ".svelte": ("svelte", "html"),
    ".astro": ("astro", "html"),
}

_LANGUAGE_NAME_GRAMMARS: dict[str, tuple[str, ...]] = {
    "Python": ("python",),
    "JavaScript": ("javascript",),
    "TypeScript": ("typescript",),
    "HTML": ("html",),
    "CSS": ("css", "scss"),
    "SCSS": ("scss",),
    "JSON": ("json",),
    "Rust": ("rust",),
    "Go": ("go",),
    "Java": ("java",),
    "Kotlin": ("kotlin",),
    "C": ("c", "cpp"),
    "C++": ("cpp",),
    "C#": ("csharp",),
    "PHP": ("php",),
    "Ruby": ("ruby",),
    "Swift": ("swift",),
    "Scala": ("scala",),
    "Lua": ("lua",),
    "R": ("r",),
    "Elixir": ("elixir",),
    "Shell": ("bash",),
    "SQL": ("sql",),
    "GraphQL": ("graphql",),
    "Protocol Buffers": ("proto",),
    "YAML": ("yaml",),
    "TOML": ("toml",),
    "INI": ("ini",),
    "Markdown": ("markdown",),
    "Vue": ("vue", "html"),
    "Svelte": ("svelte", "html"),
    "Astro": ("astro", "html"),
    "Dockerfile": ("dockerfile",),
    "Makefile": ("make",),
    "CMake": ("cmake",),
}

_EXTERNAL_GRAMMAR_MODULES: dict[str, str] = {
    "yaml": "tree_sitter_yaml",
    "csharp": "tree_sitter_c_sharp",
    "embeddedtemplate": "tree_sitter_embedded_template",
}

_UPPER_CONST_RE = re.compile(r"^[A-Z][A-Z0-9_]{1,}$")
_WHITESPACE_RE = re.compile(r"\s+")
_TEMPLATE_INTERP_RE = re.compile(r"\$\{[^}]+\}")
_DJANGO_TAG_RE = re.compile(r"\{%\s*(\w+)\s+([^%]*?)%\}")
_QUOTED_ARG_RE = re.compile(r"""['"]([^'"]+)['"]""")
_HTML_SCRIPT_CONTENT_RE = re.compile(r"<script\b[^>]*>(.*?)</script>", re.IGNORECASE | re.DOTALL)
_DJANGO_BLOCK_OPEN_RE = re.compile(r"\{%\s*block\s+([A-Za-z0-9_]+)\s*%\}")
_DJANGO_BLOCK_CLOSE_RE = re.compile(r"\{%\s*endblock(?:\s+([A-Za-z0-9_]+))?\s*%\}")
_HTTP_DECORATOR_METHODS = frozenset({"get", "post", "put", "delete", "patch", "options", "head", "route", "websocket", "api_route"})
_SPRING_MAPPING_RE = re.compile(r"^@?(Get|Post|Put|Delete|Patch|Request)Mapping$")
_DJANGO_RENDER_FUNCS = frozenset({"render", "render_to_string", "get_template", "TemplateResponse"})
_JS_HTTP_METHODS = frozenset({"get", "post", "put", "delete", "patch", "head", "options"})


@dataclass(frozen=True, slots=True)
class ExtractedSymbol:
    rel_path: str
    name: str
    qualified_name: str
    kind: str
    language: str | None
    signature: str
    parent_name: str | None
    start_line: int
    end_line: int
    docstring: str | None = None
    metadata: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True, slots=True)
class RawReference:
    source_path: str
    raw_specifier: str
    edge_kind: str
    imported_symbols: tuple[str, ...] = ()
    line_number: int = 1


@dataclass(frozen=True, slots=True)
class ASTChunk:
    chunk_id: str
    rel_path: str
    chunk_index: int
    symbol_name: str | None
    symbol_kind: str | None
    language: str | None
    start_line: int
    end_line: int
    content_sha256: str
    content: str


@dataclass(frozen=True, slots=True)
class ASTFileResult:
    rel_path: str
    language: str | None
    grammar: str | None
    skipped_reason: str | None
    has_syntax_errors: bool
    symbols: tuple[ExtractedSymbol, ...]
    references: tuple[RawReference, ...]
    chunks: tuple[ASTChunk, ...]


def _load_ts_language(grammar_name: str) -> Language | None:
    """Carga de forma segura una gramática CPython compilada sin invocar `ctypes.cdll.LoadLibrary`."""
    with _GRAMMAR_LOCK:
        if grammar_name in _UNAVAILABLE_GRAMMARS:
            return None
        cached = _LANGUAGE_CACHE.get(grammar_name)
        if cached is not None:
            return cached

        module_path = _EXTERNAL_GRAMMAR_MODULES.get(
            grammar_name,
            f"tree_sitter_language_pack.bindings.{grammar_name}",
        )
        try:
            mod = importlib.import_module(module_path)
            capsule = mod.language()
            ts_lang = Language(capsule)
        except (ImportError, OSError, LookupError, AttributeError, TypeError, ValueError):
            _UNAVAILABLE_GRAMMARS.add(grammar_name)
            return None

        _LANGUAGE_CACHE[grammar_name] = ts_lang
        return ts_lang


def get_thread_parser(rel_path: str, language_name: str | None = None) -> tuple[str | None, Parser | None]:
    """Obtiene un `tree_sitter.Parser` aislado en el hilo actual para el archivo indicado."""
    suffix = Path(rel_path).suffix.casefold()
    candidates = _EXTENSION_GRAMMARS.get(suffix)
    if candidates is None and language_name:
        candidates = _LANGUAGE_NAME_GRAMMARS.get(language_name)
    if not candidates:
        return None, None

    parsers_map: dict[str, Parser] | None = getattr(_THREAD_PARSERS, "parsers", None)
    if parsers_map is None:
        parsers_map = {}
        _THREAD_PARSERS.parsers = parsers_map

    for grammar in candidates:
        existing = parsers_map.get(grammar)
        if existing is not None:
            return grammar, existing
        ts_lang = _load_ts_language(grammar)
        if ts_lang is not None:
            parser = Parser(ts_lang)
            parsers_map[grammar] = parser
            return grammar, parser

    return None, None


def has_oversized_line(content: str, *, max_line_chars: int = MAX_AST_LINE_CHARS) -> bool:
    if len(content) <= max_line_chars:
        return False
    start = 0
    total = len(content)
    while start < total:
        nl = content.find("\n", start)
        end = total if nl == -1 else nl
        if (end - start) > max_line_chars:
            return True
        if nl == -1:
            break
        start = nl + 1
    return False


def _iter_top_nodes(root: Node) -> list[Node]:
    """Recorre hijos de nivel superior desenvolviendo contenedores `ERROR` para rescatar declaraciones válidas."""
    out: list[Node] = []
    for child in root.named_children:
        if child.type == "ERROR":
            stack = list(reversed(child.named_children))
            while stack:
                curr = stack.pop()
                if curr.type == "ERROR":
                    stack.extend(reversed(curr.named_children))
                else:
                    out.append(curr)
        else:
            out.append(child)
    return out


_TOP_DECL_START_RE = re.compile(
    r"^(?:class\s+|def\s+|async\s+def\s+|@[A-Za-z_]|import\s+|from\s+|"
    r"export\s+|function\s+|async\s+function\s+|interface\s+|type\s+|enum\s+|"
    r"pub\s+|fn\s+|struct\s+|trait\s+|impl\s+|func\s+)"
)


def _recover_unclosed_blocks_tree(content: str, parser: Parser, root: Node) -> tuple[bytes, Node]:
    """Aísla bloques con paréntesis/llaves sin cerrar conservando intactos los números de línea del resto."""
    lines = content.splitlines()
    if len(lines) < 2:
        return content.encode("utf-8"), root

    # Identificar inicios de bloques de columna 0 (uniendo decoradores `@...` contiguos con su definición).
    block_starts: list[int] = [0]
    in_decorator_run = False
    for idx, line in enumerate(lines):
        if idx == 0:
            in_decorator_run = line.startswith("@")
            continue
        if _TOP_DECL_START_RE.match(line):
            if in_decorator_run and (line.startswith("@") or line.startswith(("def ", "async def ", "class "))):
                in_decorator_run = line.startswith("@")
                continue
            block_starts.append(idx)
            in_decorator_run = line.startswith("@")
        elif line.strip():
            in_decorator_run = False

    if len(block_starts) < 2:
        return content.encode("utf-8"), root

    blocks: list[tuple[int, int]] = []
    for i, start_idx in enumerate(block_starts):
        end_idx = block_starts[i + 1] if (i + 1) < len(block_starts) else len(lines)
        blocks.append((start_idx, end_idx))

    # Encontrar nodos `ERROR` que nacen en un bloque y devoran el siguiente por delimitadores sin cerrar.
    error_rows: set[int] = set()
    stack = [root]
    while stack:
        curr = stack.pop()
        if curr.type == "ERROR" or curr.is_missing:
            error_rows.add(curr.start_point[0])
        for ch in curr.children:
            if ch.has_error or ch.type == "ERROR" or ch.is_missing:
                stack.append(ch)

    if not error_rows:
        return content.encode("utf-8"), root

    masked_lines = list(lines)
    masked_any = False
    for b_start, b_end in blocks:
        if any(b_start <= r < b_end for r in error_rows):
            # Verificar si ese bloque individual tiene realmente error de sintaxis al aislarlo.
            isolated = "\n".join(lines[b_start:b_end]).encode("utf-8")
            if parser.parse(isolated).root_node.has_error:
                for line_idx in range(b_start, b_end):
                    masked_lines[line_idx] = ""
                masked_any = True

    if not masked_any or not any(masked_lines):
        return content.encode("utf-8"), root

    recovered_bytes = ("\n".join(masked_lines) + ("\n" if content.endswith("\n") else "")).encode("utf-8")
    return recovered_bytes, parser.parse(recovered_bytes).root_node


def _node_text(source: bytes, node: Node | None) -> str:
    if node is None:
        return ""
    return source[node.start_byte:node.end_byte].decode("utf-8", errors="replace")


def _clean_one_line(text: str, limit: int = _MAX_SIGNATURE_CHARS) -> str:
    compact = _WHITESPACE_RE.sub(" ", text.strip())
    if len(compact) <= limit:
        return compact
    return compact[: limit - 1].rstrip() + "…"


def _strip_quotes(raw: str) -> str:
    val = raw.strip()
    for quote in ('"""', "'''", '"', "'", "`"):
        if len(val) >= 2 * len(quote) and val.startswith(quote) and val.endswith(quote):
            return val[len(quote) : -len(quote)]
    return val


def _clean_docstring(raw: str) -> str | None:
    text = _strip_quotes(raw).strip()
    if not text:
        return None
    lines = [line.strip().lstrip("*").strip() for line in text.splitlines()]
    lines = [line for line in lines if line and line != "/"]
    if not lines:
        return None
    joined = " ".join(lines[:4]).strip()
    if len(joined) > _MAX_DOCSTRING_CHARS:
        return joined[: _MAX_DOCSTRING_CHARS - 1].rstrip() + "…"
    return joined


def _preceding_comment_doc(source: bytes, node: Node) -> str | None:
    """Extrae comentario de documentación inmediatamente anterior (`/** ... */` o `/// ...`)."""
    comments: list[str] = []
    prev = node.prev_sibling
    expected_row = node.start_point[0]
    while prev is not None and prev.type in {"comment", "line_comment", "block_comment"}:
        if expected_row - prev.end_point[0] > 1:
            break
        raw = _node_text(source, prev).strip()
        if raw.startswith(("/**", "///", "//!")):
            cleaned = raw.removeprefix("/**").removesuffix("*/").removeprefix("///").removeprefix("//!").strip()
            comments.append(cleaned)
            expected_row = prev.start_point[0]
            prev = prev.prev_sibling
        else:
            break
    if not comments:
        return None
    comments.reverse()
    return _clean_docstring("\n".join(comments))


def _normalize_endpoint_url(raw_url: str) -> str:
    url = raw_url.strip()
    if not url:
        return ""
    url = _TEMPLATE_INTERP_RE.sub("{param}", url)
    # Normalizar parámetros de ruta Django `<int:pk>` o Express `:id` cuando se compara luego,
    # pero conservar la ruta legible sin query string.
    q_pos = url.find("?")
    if q_pos > 0:
        url = url[:q_pos]
    return url


def _looks_like_url_path(value: str) -> bool:
    if not value or len(value) > 240 or any(ch.isspace() for ch in value):
        return False
    return value.startswith(("/", "ws://", "wss://", "http://", "https://")) or value.startswith("api/")


def _sanitize_python_params(source: bytes, params_node: Node | None) -> str:
    """Construye la lista de parámetros ocultando valores por defecto literales extensos."""
    if params_node is None:
        return "()"
    parts: list[str] = []
    for child in params_node.named_children:
        if child.type in {"default_parameter", "typed_default_parameter"}:
            name_n = child.child_by_field_name("name")
            type_n = child.child_by_field_name("type")
            val_n = child.child_by_field_name("value")
            name_txt = _node_text(source, name_n)
            type_txt = f": {_node_text(source, type_n)}" if type_n is not None else ""
            val_txt = _node_text(source, val_n).strip()
            if val_n is not None and val_n.type == "string" and len(val_txt) > 16:
                val_txt = '"…"'
            elif len(val_txt) > 32:
                val_txt = "…"
            parts.append(f"{name_txt}{type_txt}={val_txt}")
        else:
            parts.append(_clean_one_line(_node_text(source, child), 80))
    return f"({', '.join(parts)})"


# ---------------------------------------------------------------------------
# Extractor Python (clases, funciones/métodos, firmas seguras, imports, Django/FastAPI/Flask)
# ---------------------------------------------------------------------------


def _python_docstring(source: bytes, body: Node | None) -> str | None:
    if body is None or not body.named_children:
        return None
    first = body.named_children[0]
    if first.type == "string":
        return _clean_docstring(_node_text(source, first))
    if first.type == "expression_statement" and first.named_children and first.named_children[0].type == "string":
        return _clean_docstring(_node_text(source, first.named_children[0]))
    return None


def _python_string_value(source: bytes, node: Node | None) -> str | None:
    if node is None:
        return None
    if node.type == "string":
        return _strip_quotes(_node_text(source, node))
    if node.type == "concatenated_string":
        chunks = [_strip_quotes(_node_text(source, c)) for c in node.named_children if c.type == "string"]
        return "".join(chunks) if chunks else None
    return None


def _extract_python(
    rel_path: str,
    language: str,
    source: bytes,
    root: Node,
) -> tuple[list[ExtractedSymbol], list[RawReference]]:
    symbols: list[ExtractedSymbol] = []
    refs: list[RawReference] = []

    def visit_import(node: Node) -> None:
        line_no = node.start_point[0] + 1
        if node.type == "import_statement":
            for item in node.named_children:
                target_n = item.child_by_field_name("name") if item.type == "aliased_import" else item
                mod_name = _node_text(source, target_n).strip()
                if mod_name:
                    refs.append(RawReference(rel_path, mod_name, "import", (), line_no))
        elif node.type == "import_from_statement":
            mod_node = node.child_by_field_name("module_name")
            mod_name = _node_text(source, mod_node).strip() if mod_node is not None else ""
            imported: list[str] = []
            for child in node.named_children:
                if mod_node is not None and child.id == mod_node.id:
                    continue
                if child.type == "wildcard_import":
                    imported.append("*")
                elif child.type == "aliased_import":
                    orig = child.child_by_field_name("name")
                    if orig is not None:
                        imported.append(_node_text(source, orig).strip())
                elif child.type in {"dotted_name", "identifier"}:
                    imported.append(_node_text(source, child).strip())
            if mod_name:
                refs.append(RawReference(rel_path, mod_name, "import", tuple(imported), line_no))

    def inspect_decorator_endpoint(dec_node: Node, func_name: str, end_line: int) -> None:
        expr = dec_node.named_children[0] if dec_node.named_children else None
        if expr is None or expr.type != "call":
            return
        fn = expr.child_by_field_name("function")
        args = expr.child_by_field_name("arguments")
        if fn is None or args is None:
            return
        fn_txt = _node_text(source, fn).strip()
        tail = fn_txt.rsplit(".", 1)[-1].lower()
        if tail not in _HTTP_DECORATOR_METHODS:
            return
        first_str: str | None = None
        for arg in args.named_children:
            first_str = _python_string_value(source, arg)
            if first_str is not None:
                break
        if first_str is None:
            return
        http_method = tail.upper() if tail not in {"route", "api_route"} else "ANY"
        norm_route = _normalize_endpoint_url(first_str)
        symbols.append(
            ExtractedSymbol(
                rel_path=rel_path,
                name=norm_route or first_str,
                qualified_name=f"{http_method}:{norm_route or first_str}",
                kind="endpoint",
                language=language,
                signature=_clean_one_line(f"@{fn_txt}('{first_str}') -> {func_name}"),
                parent_name=func_name,
                start_line=dec_node.start_point[0] + 1,
                end_line=end_line,
                metadata={"method": http_method, "route": norm_route or first_str, "handler": func_name},
            )
        )

    def inspect_urlpattern_call(call_node: Node, prefix: str = "") -> None:
        fn = call_node.child_by_field_name("function")
        args = call_node.child_by_field_name("arguments")
        if fn is None or args is None:
            return
        fn_name = _node_text(source, fn).strip().rsplit(".", 1)[-1]
        if fn_name not in {"path", "re_path", "url"}:
            return

        positional = [a for a in args.named_children if a.type != "keyword_argument"]
        keywords = {
            _node_text(source, a.child_by_field_name("name")): a.child_by_field_name("value")
            for a in args.named_children
            if a.type == "keyword_argument" and a.child_by_field_name("name") is not None
        }
        if not positional:
            return
        raw_route = _python_string_value(source, positional[0])
        if raw_route is None:
            return
        full_route = "/" + "/".join(
            part for part in (prefix.strip("/"), raw_route.lstrip("^").rstrip("$").strip("/")) if part
        )
        if raw_route.endswith("/") and not full_route.endswith("/"):
            full_route += "/"

        target_node = positional[1] if len(positional) >= 2 else keywords.get("view")
        url_name = _python_string_value(source, keywords.get("name"))
        line_no = call_node.start_point[0] + 1

        if target_node is not None and target_node.type == "call":
            inner_fn = _node_text(source, target_node.child_by_field_name("function")).rsplit(".", 1)[-1]
            inner_args = target_node.child_by_field_name("arguments")
            if inner_fn == "include" and inner_args is not None and inner_args.named_children:
                inc_target = _python_string_value(source, inner_args.named_children[0])
                if inc_target:
                    refs.append(RawReference(rel_path, inc_target, "include_urls", (), line_no))
                    symbols.append(
                        ExtractedSymbol(
                            rel_path=rel_path,
                            name=full_route,
                            qualified_name=f"urlpatterns:include:{inc_target}",
                            kind="endpoint",
                            language=language,
                            signature=_clean_one_line(f"{fn_name}('{raw_route}', include('{inc_target}'))"),
                            parent_name="urlpatterns",
                            start_line=line_no,
                            end_line=call_node.end_point[0] + 1,
                            metadata={"framework": "django", "route": full_route, "include": inc_target},
                        )
                    )
                return

        view_txt = _clean_one_line(_node_text(source, target_node), 100) if target_node is not None else ""
        if view_txt:
            clean_view = view_txt.split(".as_view", 1)[0].strip()
            if clean_view and re.match(r"^[A-Za-z_][A-Za-z0-9_.]*$", clean_view):
                refs.append(RawReference(rel_path, clean_view, "url_callback", (), line_no))

        symbols.append(
            ExtractedSymbol(
                rel_path=rel_path,
                name=full_route,
                qualified_name=f"urlpatterns:{url_name or full_route}",
                kind="endpoint",
                language=language,
                signature=_clean_one_line(
                    f"{fn_name}('{raw_route}', {view_txt}" + (f", name='{url_name}')" if url_name else ")")
                ),
                parent_name="urlpatterns",
                start_line=line_no,
                end_line=call_node.end_point[0] + 1,
                metadata={
                    "framework": "django",
                    "route": full_route,
                    "url_name": url_name or "",
                    "view": view_txt,
                },
            )
        )

    def scan_calls_in_subtree(subtree: Node) -> None:
        stack = [subtree]
        while stack:
            curr = stack.pop()
            if curr.type == "call":
                fn = curr.child_by_field_name("function")
                args = curr.child_by_field_name("arguments")
                if fn is not None and args is not None:
                    fn_tail = _node_text(source, fn).strip().rsplit(".", 1)[-1]
                    if fn_tail in _DJANGO_RENDER_FUNCS:
                        pos = [a for a in args.named_children if a.type != "keyword_argument"]
                        idx = 1 if fn_tail in {"render", "TemplateResponse"} and len(pos) >= 2 else 0
                        tpl = _python_string_value(source, pos[idx]) if idx < len(pos) else None
                        if tpl and (tpl.endswith((".html", ".htm", ".jinja", ".jinja2", ".txt")) or "/" in tpl):
                            refs.append(
                                RawReference(rel_path, tpl, "view_renders_template", (), curr.start_point[0] + 1)
                            )
                    elif fn_tail in {"path", "re_path"}:
                        inspect_urlpattern_call(curr)
            for ch in reversed(curr.named_children):
                if ch.type not in {"class_definition", "function_definition", "decorated_definition"}:
                    stack.append(ch)

    def visit_definition(node: Node, parent_qual: str | None) -> None:
        decorators: list[Node] = []
        actual = node
        if node.type == "decorated_definition":
            decorators = [c for c in node.named_children if c.type == "decorator"]
            defn = node.child_by_field_name("definition")
            if defn is None:
                for c in node.named_children:
                    if c.type in {"class_definition", "function_definition"}:
                        defn = c
                        break
            if defn is None:
                return
            actual = defn

        start_line = node.start_point[0] + 1
        end_line = node.end_point[0] + 1
        dec_names = [_clean_one_line(_node_text(source, d), 80) for d in decorators]

        if actual.type == "class_definition":
            name_n = actual.child_by_field_name("name")
            if name_n is None:
                return
            cls_name = _node_text(source, name_n).strip()
            if not cls_name:
                return
            qual = f"{parent_qual}.{cls_name}" if parent_qual else cls_name
            super_n = actual.child_by_field_name("superclasses")
            bases = _clean_one_line(_node_text(source, super_n), 100) if super_n is not None else ""
            sig = _clean_one_line(f"class {cls_name}{bases}:")
            body = actual.child_by_field_name("body")
            doc = _python_docstring(source, body)
            symbols.append(
                ExtractedSymbol(
                    rel_path=rel_path,
                    name=cls_name,
                    qualified_name=qual,
                    kind="class",
                    language=language,
                    signature=sig,
                    parent_name=parent_qual,
                    start_line=start_line,
                    end_line=end_line,
                    docstring=doc,
                    metadata={"decorators": dec_names} if dec_names else {},
                )
            )
            if body is not None:
                for stmt in body.named_children:
                    if stmt.type in {"function_definition", "class_definition", "decorated_definition"}:
                        visit_definition(stmt, qual)
                    else:
                        assign = stmt.named_children[0] if stmt.type == "expression_statement" and stmt.named_children else stmt
                        if assign.type == "assignment":
                            left_txt = _node_text(source, assign.child_by_field_name("left")).strip()
                            right_str = _python_string_value(source, assign.child_by_field_name("right"))
                            if left_txt == "template_name" and right_str:
                                refs.append(
                                    RawReference(
                                        rel_path, right_str, "view_renders_template", (), assign.start_point[0] + 1
                                    )
                                )

        elif actual.type == "function_definition":
            name_n = actual.child_by_field_name("name")
            if name_n is None:
                return
            fn_name = _node_text(source, name_n).strip()
            if not fn_name:
                return
            qual = f"{parent_qual}.{fn_name}" if parent_qual else fn_name
            is_async = any(c.type == "async" or _node_text(source, c) == "async" for c in actual.children[:2])
            prefix_kw = "async def" if is_async else "def"
            params_txt = _sanitize_python_params(source, actual.child_by_field_name("parameters"))
            ret_n = actual.child_by_field_name("return_type")
            ret_txt = f" -> {_clean_one_line(_node_text(source, ret_n), 60)}" if ret_n is not None else ""
            sig = _clean_one_line(f"{prefix_kw} {fn_name}{params_txt}{ret_txt}:")
            body = actual.child_by_field_name("body")
            doc = _python_docstring(source, body)
            kind = "method" if parent_qual else "function"
            symbols.append(
                ExtractedSymbol(
                    rel_path=rel_path,
                    name=fn_name,
                    qualified_name=qual,
                    kind=kind,
                    language=language,
                    signature=sig,
                    parent_name=parent_qual,
                    start_line=start_line,
                    end_line=end_line,
                    docstring=doc,
                    metadata={"decorators": dec_names, "async": is_async} if (dec_names or is_async) else {},
                )
            )
            for dec in decorators:
                inspect_decorator_endpoint(dec, qual, end_line)
            if body is not None:
                scan_calls_in_subtree(body)

    for top in _iter_top_nodes(root):
        if top.type in {"import_statement", "import_from_statement"}:
            visit_import(top)
        elif top.type in {"class_definition", "function_definition", "decorated_definition"}:
            visit_definition(top, None)
        else:
            stmt = top.named_children[0] if top.type == "expression_statement" and top.named_children else top
            if stmt.type == "assignment":
                left = stmt.child_by_field_name("left")
                left_name = _node_text(source, left).strip()
                if left_name and _UPPER_CONST_RE.match(left_name):
                    type_n = stmt.child_by_field_name("type")
                    sig = f"{left_name}: {_clean_one_line(_node_text(source, type_n), 60)}" if type_n else left_name
                    symbols.append(
                        ExtractedSymbol(
                            rel_path=rel_path,
                            name=left_name,
                            qualified_name=left_name,
                            kind="constant",
                            language=language,
                            signature=sig,
                            parent_name=None,
                            start_line=stmt.start_point[0] + 1,
                            end_line=stmt.end_point[0] + 1,
                        )
                    )
            scan_calls_in_subtree(top)

    return symbols, refs


# ---------------------------------------------------------------------------
# Extractor JavaScript / TypeScript / JSX / TSX
# ---------------------------------------------------------------------------


def _js_string_value(source: bytes, node: Node | None) -> str | None:
    if node is None:
        return None
    if node.type in {"string", "template_string"}:
        return _strip_quotes(_node_text(source, node))
    return None


def _extract_js_ts(
    rel_path: str,
    language: str,
    source: bytes,
    root: Node,
) -> tuple[list[ExtractedSymbol], list[RawReference]]:
    symbols: list[ExtractedSymbol] = []
    refs: list[RawReference] = []

    def add_import_from_node(stmt: Node) -> None:
        src_n = stmt.child_by_field_name("source")
        spec = _js_string_value(source, src_n)
        if not spec:
            return
        imported: list[str] = []
        for child in stmt.named_children:
            if child.type in {"import_clause", "export_clause"}:
                for ident in re.findall(r"[A-Za-z_$][A-Za-z0-9_$]*", _node_text(source, child)):
                    if ident not in {"as", "type", "from", "default"}:
                        imported.append(ident)
        refs.append(RawReference(rel_path, spec, "import", tuple(dict.fromkeys(imported)), stmt.start_point[0] + 1))

    def scan_js_calls(subtree: Node) -> None:
        stack = [subtree]
        while stack:
            curr = stack.pop()
            if curr.type in {"call_expression", "new_expression"}:
                target = curr.child_by_field_name("function") or curr.child_by_field_name("constructor")
                args = curr.child_by_field_name("arguments")
                if target is not None and args is not None:
                    fn_txt = _node_text(source, target).strip()
                    pos_args = [a for a in args.named_children if a.type != "comment"]
                    first_str = _js_string_value(source, pos_args[0]) if pos_args else None
                    line_no = curr.start_point[0] + 1

                    # CommonJS require('...') o import('...') dinámico.
                    if fn_txt in {"require", "import"} and first_str:
                        refs.append(RawReference(rel_path, first_str, "import", (), line_no))
                    # fetch('/api/...') o window.fetch(...)
                    elif fn_txt in {"fetch", "window.fetch", "globalThis.fetch"} and first_str:
                        norm = _normalize_endpoint_url(first_str)
                        if _looks_like_url_path(norm):
                            refs.append(RawReference(rel_path, norm, "frontend_calls_endpoint", (), line_no))
                            symbols.append(
                                ExtractedSymbol(
                                    rel_path=rel_path,
                                    name=norm,
                                    qualified_name=f"fetch:{norm}",
                                    kind="route_call",
                                    language=language,
                                    signature=_clean_one_line(f"fetch('{norm}')"),
                                    parent_name=None,
                                    start_line=line_no,
                                    end_line=curr.end_point[0] + 1,
                                    metadata={"client": "fetch", "url": norm},
                                )
                            )
                    elif fn_txt in {"EventSource", "WebSocket"} and first_str:
                        norm = _normalize_endpoint_url(first_str)
                        if _looks_like_url_path(norm):
                            refs.append(RawReference(rel_path, norm, "frontend_calls_endpoint", (), line_no))
                    elif "." in fn_txt:
                        obj_part, method_part = fn_txt.rsplit(".", 1)
                        low_method = method_part.lower()
                        if low_method == "open" and len(pos_args) >= 2:
                            second_str = _js_string_value(source, pos_args[1])
                            norm = _normalize_endpoint_url(second_str or "")
                            if _looks_like_url_path(norm):
                                refs.append(RawReference(rel_path, norm, "frontend_calls_endpoint", (), line_no))
                        elif low_method in _JS_HTTP_METHODS and first_str:
                            norm = _normalize_endpoint_url(first_str)
                            if _looks_like_url_path(norm):
                                # Si tiene callback como 2do+ argumento en `app`/`router`, es ruta servidor; si no, cliente HTTP.
                                is_server_route = (
                                    obj_part.rsplit(".", 1)[-1].lower() in {"app", "router", "server", "fastify"}
                                    and len(pos_args) >= 2
                                    and pos_args[1].type in {"arrow_function", "function_expression", "identifier", "member_expression"}
                                )
                                if is_server_route:
                                    symbols.append(
                                        ExtractedSymbol(
                                            rel_path=rel_path,
                                            name=norm,
                                            qualified_name=f"{low_method.upper()}:{norm}",
                                            kind="endpoint",
                                            language=language,
                                            signature=_clean_one_line(f"{fn_txt}('{norm}', ...)"),
                                            parent_name=None,
                                            start_line=line_no,
                                            end_line=curr.end_point[0] + 1,
                                            metadata={"method": low_method.upper(), "route": norm},
                                        )
                                    )
                                else:
                                    refs.append(RawReference(rel_path, norm, "frontend_calls_endpoint", (), line_no))
            for ch in reversed(curr.named_children):
                stack.append(ch)

    def visit_decl(node: Node, outer_node: Node, exported: bool, parent_cls: str | None = None) -> None:
        doc = _preceding_comment_doc(source, outer_node)
        start_line = outer_node.start_point[0] + 1
        end_line = outer_node.end_point[0] + 1
        meta = {"exported": True} if exported else {}

        if node.type in {"class_declaration", "abstract_class_declaration"}:
            name_n = node.child_by_field_name("name")
            cls_name = _node_text(source, name_n).strip()
            if not cls_name:
                return
            body = node.child_by_field_name("body")
            head_end = body.start_byte if body is not None else node.end_byte
            sig = _clean_one_line(source[node.start_byte:head_end].decode("utf-8", errors="replace"))
            symbols.append(
                ExtractedSymbol(
                    rel_path=rel_path,
                    name=cls_name,
                    qualified_name=cls_name,
                    kind="class",
                    language=language,
                    signature=sig,
                    parent_name=parent_cls,
                    start_line=start_line,
                    end_line=end_line,
                    docstring=doc,
                    metadata=meta,
                )
            )
            if body is not None:
                for member in body.named_children:
                    if member.type == "method_definition":
                        m_name = _node_text(source, member.child_by_field_name("name")).strip()
                        if not m_name:
                            continue
                        m_params = _clean_one_line(_node_text(source, member.child_by_field_name("parameters")), 120)
                        m_ret = member.child_by_field_name("return_type")
                        m_ret_txt = _clean_one_line(_node_text(source, m_ret), 60) if m_ret is not None else ""
                        symbols.append(
                            ExtractedSymbol(
                                rel_path=rel_path,
                                name=m_name,
                                qualified_name=f"{cls_name}.{m_name}",
                                kind="method",
                                language=language,
                                signature=_clean_one_line(f"{m_name}{m_params}{m_ret_txt}"),
                                parent_name=cls_name,
                                start_line=member.start_point[0] + 1,
                                end_line=member.end_point[0] + 1,
                                docstring=_preceding_comment_doc(source, member),
                            )
                        )
                    elif member.type in {"public_field_definition", "field_definition"}:
                        f_name = _node_text(source, member.child_by_field_name("name")).strip()
                        f_val = member.child_by_field_name("value")
                        if f_name and f_val is not None and f_val.type in {"arrow_function", "function_expression"}:
                            m_params = _clean_one_line(_node_text(source, f_val.child_by_field_name("parameters")), 120)
                            symbols.append(
                                ExtractedSymbol(
                                    rel_path=rel_path,
                                    name=f_name,
                                    qualified_name=f"{cls_name}.{f_name}",
                                    kind="method",
                                    language=language,
                                    signature=_clean_one_line(f"{f_name} = {m_params} =>"),
                                    parent_name=cls_name,
                                    start_line=member.start_point[0] + 1,
                                    end_line=member.end_point[0] + 1,
                                    docstring=_preceding_comment_doc(source, member),
                                )
                            )

        elif node.type in {"function_declaration", "generator_function_declaration"}:
            fn_name = _node_text(source, node.child_by_field_name("name")).strip()
            if not fn_name:
                return
            body = node.child_by_field_name("body")
            head_end = body.start_byte if body is not None else node.end_byte
            sig = _clean_one_line(source[node.start_byte:head_end].decode("utf-8", errors="replace"))
            symbols.append(
                ExtractedSymbol(
                    rel_path=rel_path,
                    name=fn_name,
                    qualified_name=fn_name,
                    kind="function",
                    language=language,
                    signature=sig,
                    parent_name=parent_cls,
                    start_line=start_line,
                    end_line=end_line,
                    docstring=doc,
                    metadata=meta,
                )
            )

        elif node.type in {"interface_declaration", "type_alias_declaration", "enum_declaration"}:
            t_name = _node_text(source, node.child_by_field_name("name")).strip()
            if not t_name:
                return
            kind_map = {
                "interface_declaration": "interface",
                "type_alias_declaration": "type",
                "enum_declaration": "enum",
            }
            body = node.child_by_field_name("body")
            if body is not None:
                sig = _clean_one_line(source[node.start_byte:body.start_byte].decode("utf-8", errors="replace"))
            else:
                sig = _clean_one_line(f"type {t_name}")
            symbols.append(
                ExtractedSymbol(
                    rel_path=rel_path,
                    name=t_name,
                    qualified_name=t_name,
                    kind=kind_map[node.type],
                    language=language,
                    signature=sig,
                    parent_name=None,
                    start_line=start_line,
                    end_line=end_line,
                    docstring=doc,
                    metadata=meta,
                )
            )

        elif node.type in {"lexical_declaration", "variable_declaration"}:
            for decl in node.named_children:
                if decl.type != "variable_declarator":
                    continue
                v_name = _node_text(source, decl.child_by_field_name("name")).strip()
                v_val = decl.child_by_field_name("value")
                if not v_name:
                    continue
                if v_val is not None and v_val.type in {"arrow_function", "function_expression"}:
                    body = v_val.child_by_field_name("body")
                    head_end = body.start_byte if body is not None else v_val.end_byte
                    fn_head = _clean_one_line(
                        source[v_val.start_byte:head_end].decode("utf-8", errors="replace"),
                        160,
                    )
                    symbols.append(
                        ExtractedSymbol(
                            rel_path=rel_path,
                            name=v_name,
                            qualified_name=v_name,
                            kind="function",
                            language=language,
                            signature=_clean_one_line(f"const {v_name} = {fn_head}"),
                            parent_name=None,
                            start_line=start_line,
                            end_line=decl.end_point[0] + 1,
                            docstring=doc,
                            metadata=meta,
                        )
                    )
                elif _UPPER_CONST_RE.match(v_name):
                    # Nunca incluir el valor literal asignado en la firma.
                    v_type = decl.child_by_field_name("type")
                    type_txt = _clean_one_line(_node_text(source, v_type), 60) if v_type is not None else ""
                    symbols.append(
                        ExtractedSymbol(
                            rel_path=rel_path,
                            name=v_name,
                            qualified_name=v_name,
                            kind="constant",
                            language=language,
                            signature=f"{v_name}{type_txt}",
                            parent_name=None,
                            start_line=decl.start_point[0] + 1,
                            end_line=decl.end_point[0] + 1,
                            metadata=meta,
                        )
                    )

    def unwrap_iife_body(stmt: Node) -> Node | None:
        if stmt.type != "expression_statement" or not stmt.named_children:
            return None
        expr = stmt.named_children[0]
        if expr.type == "unary_expression" and expr.named_children:
            expr = expr.named_children[-1]
        if expr.type != "call_expression":
            return None
        callee = expr.child_by_field_name("function")
        while callee is not None and callee.type == "parenthesized_expression" and callee.named_children:
            callee = callee.named_children[0]
        if callee is not None and callee.type in {"function_expression", "arrow_function"}:
            return callee.child_by_field_name("body")
        return None

    for top in _iter_top_nodes(root):
        if top.type == "import_statement":
            add_import_from_node(top)
        elif top.type == "export_statement":
            if top.child_by_field_name("source") is not None:
                add_import_from_node(top)
            inner = top.child_by_field_name("declaration")
            if inner is not None:
                visit_decl(inner, top, exported=True)
        else:
            iife_body = unwrap_iife_body(top)
            if iife_body is not None:
                for inner_stmt in iife_body.named_children:
                    visit_decl(inner_stmt, inner_stmt, exported=False)
            else:
                visit_decl(top, top, exported=False)

    scan_js_calls(root)
    return symbols, refs


# ---------------------------------------------------------------------------
# Extractor HTML / Plantillas Django / Componentes Web
# ---------------------------------------------------------------------------


def _extract_html_template(
    rel_path: str,
    language: str,
    source: bytes,
    text: str,
    root: Node,
) -> tuple[list[ExtractedSymbol], list[RawReference]]:
    symbols: list[ExtractedSymbol] = []
    refs: list[RawReference] = []

    # 1. Etiquetas de plantilla Django (`extends`, `include`, `static`, `url`, `block`).
    for match in _DJANGO_TAG_RE.finditer(text):
        tag = match.group(1)
        rest = match.group(2).strip()
        line_no = text.count("\n", 0, match.start()) + 1
        quoted = _QUOTED_ARG_RE.findall(rest)
        if tag == "extends" and quoted:
            refs.append(RawReference(rel_path, quoted[0], "template_extends", (), line_no))
        elif tag == "include" and quoted:
            refs.append(RawReference(rel_path, quoted[0], "template_includes", (), line_no))
        elif tag == "static" and quoted:
            refs.append(RawReference(rel_path, quoted[0], "template_static", (), line_no))
        elif tag == "url":
            target_name = quoted[0] if quoted else (rest.split()[0] if rest else "")
            if target_name and not target_name.startswith(("'", '"')):
                refs.append(RawReference(rel_path, target_name, "template_url_reverse", (), line_no))

    # Bloques `{% block name %} ... {% endblock %}` con líneas exactas de apertura y cierre.
    block_events: list[tuple[int, str, str]] = []
    for m_open in _DJANGO_BLOCK_OPEN_RE.finditer(text):
        block_events.append((m_open.start(), "open", m_open.group(1)))
    for m_close in _DJANGO_BLOCK_CLOSE_RE.finditer(text):
        block_events.append((m_close.end(), "close", m_close.group(1) or ""))
    block_events.sort(key=lambda item: item[0])

    open_stack: list[tuple[str, int]] = []
    for pos, ev_kind, blk_name in block_events:
        line_no = text.count("\n", 0, pos) + 1
        if ev_kind == "open":
            open_stack.append((blk_name, line_no))
        elif open_stack:
            b_name, b_start = open_stack.pop()
            symbols.append(
                ExtractedSymbol(
                    rel_path=rel_path,
                    name=b_name,
                    qualified_name=f"block:{b_name}",
                    kind="template_block",
                    language=language,
                    signature=f"{{% block {b_name} %}}",
                    parent_name=None,
                    start_line=b_start,
                    end_line=max(b_start, line_no),
                )
            )

    # 2. Árbol HTML Tree-sitter: `<script src>`, `<link href>`, `<form action>`, `data-*-url`.
    stack = [root]
    while stack:
        curr = stack.pop()
        if curr.type in {"start_tag", "self_closing_tag"}:
            tag_name = ""
            attrs: dict[str, str] = {}
            for ch in curr.named_children:
                if ch.type == "tag_name":
                    tag_name = _node_text(source, ch).strip().lower()
                elif ch.type == "attribute":
                    a_name = ""
                    a_val = ""
                    for sub in ch.named_children:
                        if sub.type == "attribute_name":
                            a_name = _node_text(source, sub).strip().lower()
                        elif sub.type in {"quoted_attribute_value", "attribute_value"}:
                            a_val = _strip_quotes(_node_text(source, sub))
                    if a_name:
                        attrs[a_name] = a_val

            line_no = curr.start_point[0] + 1
            if tag_name == "script" and "src" in attrs and "{%" not in attrs["src"]:
                src_val = attrs["src"].strip()
                if src_val and not src_val.startswith(("http://", "https://", "//")):
                    refs.append(RawReference(rel_path, src_val, "template_static", (), line_no))
            elif tag_name == "link" and "href" in attrs and "{%" not in attrs["href"]:
                href_val = attrs["href"].strip()
                if href_val.endswith(".css") and not href_val.startswith(("http://", "https://", "//")):
                    refs.append(RawReference(rel_path, href_val, "template_static", (), line_no))
            elif tag_name == "form" and "action" in attrs and "{%" not in attrs["action"]:
                act = _normalize_endpoint_url(attrs["action"])
                if _looks_like_url_path(act):
                    refs.append(RawReference(rel_path, act, "frontend_calls_endpoint", (), line_no))

            for attr_key, attr_val in attrs.items():
                if (attr_key.endswith("-url") or attr_key in {"hx-get", "hx-post", "hx-put", "hx-delete"}) and "{%" not in attr_val:
                    norm = _normalize_endpoint_url(attr_val)
                    if _looks_like_url_path(norm):
                        refs.append(RawReference(rel_path, norm, "frontend_calls_endpoint", (), line_no))

        for ch in reversed(curr.named_children):
            stack.append(ch)

    # 3. Bloques `<script>` embebidos (ej. Vue/Svelte o scripts inline).
    for script_match in _HTML_SCRIPT_CONTENT_RE.finditer(text):
        script_body = script_match.group(1)
        if not script_body.strip():
            continue
        _, js_parser = get_thread_parser("inline.js", "JavaScript")
        if js_parser is not None:
            line_offset = text.count("\n", 0, script_match.start(1))
            js_bytes = script_body.encode("utf-8")
            js_tree = js_parser.parse(js_bytes)
            js_syms, js_refs = _extract_js_ts(rel_path, language, js_bytes, js_tree.root_node)
            for sym in js_syms:
                symbols.append(
                    ExtractedSymbol(
                        rel_path=sym.rel_path,
                        name=sym.name,
                        qualified_name=sym.qualified_name,
                        kind=sym.kind,
                        language=language,
                        signature=sym.signature,
                        parent_name=sym.parent_name,
                        start_line=sym.start_line + line_offset,
                        end_line=sym.end_line + line_offset,
                        docstring=sym.docstring,
                        metadata=sym.metadata,
                    )
                )
            for ref in js_refs:
                refs.append(
                    RawReference(
                        ref.source_path,
                        ref.raw_specifier,
                        ref.edge_kind,
                        ref.imported_symbols,
                        ref.line_number + line_offset,
                    )
                )

    return symbols, refs


# ---------------------------------------------------------------------------
# Extractores Políglotas (Rust, Go, Java/Kotlin/C#, C/C++, SQL, CSS/SCSS, JSON)
# ---------------------------------------------------------------------------


def _extract_rust(
    rel_path: str,
    language: str,
    source: bytes,
    root: Node,
) -> tuple[list[ExtractedSymbol], list[RawReference]]:
    symbols: list[ExtractedSymbol] = []
    refs: list[RawReference] = []

    def visit_item(node: Node, parent_name: str | None = None) -> None:
        start_line = node.start_point[0] + 1
        end_line = node.end_point[0] + 1
        doc = _preceding_comment_doc(source, node)

        if node.type == "use_declaration":
            arg = node.child_by_field_name("argument")
            spec = _clean_one_line(_node_text(source, arg), 140)
            if spec:
                refs.append(RawReference(rel_path, spec, "import", (), start_line))
        elif node.type == "mod_item":
            m_name = _node_text(source, node.child_by_field_name("name")).strip()
            body = node.child_by_field_name("body")
            if m_name and body is None:
                refs.append(RawReference(rel_path, f"mod:{m_name}", "import", (), start_line))
            elif m_name and body is not None:
                for ch in body.named_children:
                    visit_item(ch, m_name)
        elif node.type in {"struct_item", "enum_item", "trait_item"}:
            name = _node_text(source, node.child_by_field_name("name")).strip()
            if not name:
                return
            kind = node.type.removesuffix("_item")
            body = node.child_by_field_name("body")
            head_end = body.start_byte if body is not None else node.end_byte
            sig = _clean_one_line(source[node.start_byte:head_end].decode("utf-8", errors="replace"))
            symbols.append(
                ExtractedSymbol(
                    rel_path, name, f"{parent_name}::{name}" if parent_name else name, kind, language,
                    sig, parent_name, start_line, end_line, doc,
                )
            )
            if node.type == "trait_item" and body is not None:
                for ch in body.named_children:
                    visit_item(ch, name)
        elif node.type == "impl_item":
            ty = _clean_one_line(_node_text(source, node.child_by_field_name("type")), 80)
            tr = node.child_by_field_name("trait")
            tr_txt = _clean_one_line(_node_text(source, tr), 60) if tr is not None else ""
            impl_label = f"{tr_txt} for {ty}" if tr_txt else ty
            body = node.child_by_field_name("body")
            if ty:
                symbols.append(
                    ExtractedSymbol(
                        rel_path, ty, f"impl:{impl_label}", "impl", language,
                        _clean_one_line(f"impl {impl_label}"), parent_name, start_line, end_line, doc,
                    )
                )
            if body is not None:
                for ch in body.named_children:
                    visit_item(ch, ty or parent_name)
        elif node.type in {"function_item", "function_signature_item"}:
            fn_name = _node_text(source, node.child_by_field_name("name")).strip()
            if not fn_name:
                return
            body = node.child_by_field_name("body")
            head_end = body.start_byte if body is not None else node.end_byte
            sig = _clean_one_line(source[node.start_byte:head_end].decode("utf-8", errors="replace"))
            qual = f"{parent_name}::{fn_name}" if parent_name else fn_name
            symbols.append(
                ExtractedSymbol(
                    rel_path, fn_name, qual, "method" if parent_name else "function", language,
                    sig, parent_name, start_line, end_line, doc,
                )
            )

    for top in root.named_children:
        visit_item(top)
    return symbols, refs


def _extract_go(
    rel_path: str,
    language: str,
    source: bytes,
    root: Node,
) -> tuple[list[ExtractedSymbol], list[RawReference]]:
    symbols: list[ExtractedSymbol] = []
    refs: list[RawReference] = []

    for top in root.named_children:
        start_line = top.start_point[0] + 1
        end_line = top.end_point[0] + 1
        doc = _preceding_comment_doc(source, top)

        if top.type == "import_declaration":
            stack = [top]
            while stack:
                curr = stack.pop()
                if curr.type == "import_spec":
                    p_node = curr.child_by_field_name("path")
                    spec = _strip_quotes(_node_text(source, p_node))
                    if spec:
                        refs.append(RawReference(rel_path, spec, "import", (), curr.start_point[0] + 1))
                for ch in reversed(curr.named_children):
                    stack.append(ch)
        elif top.type == "type_declaration":
            for spec in top.named_children:
                if spec.type != "type_spec":
                    continue
                t_name = _node_text(source, spec.child_by_field_name("name")).strip()
                t_type = spec.child_by_field_name("type")
                if not t_name:
                    continue
                kind = "struct" if (t_type and t_type.type == "struct_type") else (
                    "interface" if (t_type and t_type.type == "interface_type") else "type"
                )
                symbols.append(
                    ExtractedSymbol(
                        rel_path, t_name, t_name, kind, language,
                        f"type {t_name} {kind}", None, spec.start_point[0] + 1, spec.end_point[0] + 1, doc,
                    )
                )
        elif top.type in {"function_declaration", "method_declaration"}:
            fn_name = _node_text(source, top.child_by_field_name("name")).strip()
            if not fn_name:
                continue
            body = top.child_by_field_name("body")
            head_end = body.start_byte if body is not None else top.end_byte
            sig = _clean_one_line(source[top.start_byte:head_end].decode("utf-8", errors="replace"))
            recv = top.child_by_field_name("receiver")
            parent_type: str | None = None
            if recv is not None:
                recv_ids = re.findall(r"[A-Za-z_][A-Za-z0-9_]*", _node_text(source, recv))
                if recv_ids:
                    parent_type = recv_ids[-1]
            qual = f"{parent_type}.{fn_name}" if parent_type else fn_name
            symbols.append(
                ExtractedSymbol(
                    rel_path, fn_name, qual, "method" if parent_type else "function", language,
                    sig, parent_type, start_line, end_line, doc,
                )
            )

    return symbols, refs


def _extract_java_like(
    rel_path: str,
    language: str,
    source: bytes,
    root: Node,
) -> tuple[list[ExtractedSymbol], list[RawReference]]:
    symbols: list[ExtractedSymbol] = []
    refs: list[RawReference] = []

    def visit(node: Node, parent_cls: str | None = None) -> None:
        start_line = node.start_point[0] + 1
        end_line = node.end_point[0] + 1
        doc = _preceding_comment_doc(source, node)

        if node.type in {"import_declaration", "import_header", "using_directive"}:
            txt = _clean_one_line(_node_text(source, node), 160)
            cleaned = re.sub(r"^(?:import|using)\s+(?:static\s+)?", "", txt).rstrip(";").strip()
            if cleaned:
                refs.append(RawReference(rel_path, cleaned, "import", (), start_line))
            return

        if node.type in {"class_declaration", "interface_declaration", "enum_declaration", "record_declaration", "object_declaration"}:
            name_n = node.child_by_field_name("name")
            if name_n is None:
                for ch in node.named_children:
                    if ch.type in {"identifier", "type_identifier", "simple_identifier"}:
                        name_n = ch
                        break
            cls_name = _node_text(source, name_n).strip()
            if not cls_name:
                return
            kind = "interface" if "interface" in node.type else ("enum" if "enum" in node.type else "class")
            body = node.child_by_field_name("body")
            if body is None:
                for ch in node.named_children:
                    if ch.type.endswith("_body") or ch.type == "class_body":
                        body = ch
                        break
            head_end = body.start_byte if body is not None else node.end_byte
            sig = _clean_one_line(source[node.start_byte:head_end].decode("utf-8", errors="replace"))
            qual = f"{parent_cls}.{cls_name}" if parent_cls else cls_name
            symbols.append(
                ExtractedSymbol(rel_path, cls_name, qual, kind, language, sig, parent_cls, start_line, end_line, doc)
            )
            if body is not None:
                for ch in body.named_children:
                    visit(ch, qual)
            return

        if node.type in {"method_declaration", "constructor_declaration", "function_declaration"}:
            name_n = node.child_by_field_name("name")
            if name_n is None:
                for ch in node.named_children:
                    if ch.type in {"identifier", "simple_identifier"}:
                        name_n = ch
                        break
            m_name = _node_text(source, name_n).strip()
            if not m_name:
                return
            body = node.child_by_field_name("body")
            head_end = body.start_byte if body is not None else node.end_byte
            sig = _clean_one_line(source[node.start_byte:head_end].decode("utf-8", errors="replace"))
            qual = f"{parent_cls}.{m_name}" if parent_cls else m_name
            symbols.append(
                ExtractedSymbol(
                    rel_path, m_name, qual, "method" if parent_cls else "function", language,
                    sig, parent_cls, start_line, end_line, doc,
                )
            )
            # Detectar anotaciones Spring `@GetMapping("/...")`, `@PostMapping("/...")`.
            for ch in node.named_children:
                if ch.type == "modifiers":
                    for ann in ch.named_children:
                        if "annotation" in ann.type:
                            ann_name = _node_text(source, ann.child_by_field_name("name")).strip()
                            m_ann = _SPRING_MAPPING_RE.match(ann_name)
                            if m_ann:
                                quoted = _QUOTED_ARG_RE.findall(_node_text(source, ann))
                                if quoted:
                                    verb = m_ann.group(1).upper()
                                    route = _normalize_endpoint_url(quoted[0])
                                    symbols.append(
                                        ExtractedSymbol(
                                            rel_path, route, f"{verb}:{route}", "endpoint", language,
                                            _clean_one_line(_node_text(source, ann)), qual,
                                            ann.start_point[0] + 1, end_line,
                                            metadata={"method": verb, "route": route, "handler": qual},
                                        )
                                    )
            return

        for ch in node.named_children:
            visit(ch, parent_cls)

    for top in root.named_children:
        visit(top)
    return symbols, refs


def _cpp_declarator_name(source: bytes, node: Node | None) -> str:
    curr = node
    while curr is not None:
        if curr.type in {"identifier", "field_identifier", "type_identifier", "destructor_name"}:
            return _node_text(source, curr).strip()
        if curr.type == "qualified_identifier":
            return _clean_one_line(_node_text(source, curr), 100)
        nxt = curr.child_by_field_name("declarator") or curr.child_by_field_name("name")
        if nxt is not None:
            curr = nxt
            continue
        found = None
        for ch in curr.named_children:
            if ch.type in {"identifier", "field_identifier", "qualified_identifier", "function_declarator"}:
                found = ch
                break
        curr = found
    return ""


def _extract_c_cpp(
    rel_path: str,
    language: str,
    source: bytes,
    root: Node,
) -> tuple[list[ExtractedSymbol], list[RawReference]]:
    symbols: list[ExtractedSymbol] = []
    refs: list[RawReference] = []

    def visit(node: Node, scope: str | None = None) -> None:
        start_line = node.start_point[0] + 1
        end_line = node.end_point[0] + 1
        doc = _preceding_comment_doc(source, node)

        if node.type == "preproc_include":
            p_node = node.child_by_field_name("path")
            raw_inc = _node_text(source, p_node).strip()
            if raw_inc:
                cleaned = raw_inc.strip('"<>')
                refs.append(RawReference(rel_path, cleaned, "import", (), start_line))
            return

        if node.type in {"namespace_definition", "class_specifier", "struct_specifier", "enum_specifier"}:
            name = _node_text(source, node.child_by_field_name("name")).strip()
            body = node.child_by_field_name("body")
            if name and body is not None:
                kind_map = {
                    "namespace_definition": "namespace",
                    "class_specifier": "class",
                    "struct_specifier": "struct",
                    "enum_specifier": "enum",
                }
                qual = f"{scope}::{name}" if scope else name
                sig = _clean_one_line(source[node.start_byte:body.start_byte].decode("utf-8", errors="replace"))
                symbols.append(
                    ExtractedSymbol(
                        rel_path, name, qual, kind_map[node.type], language, sig, scope, start_line, end_line, doc
                    )
                )
                for ch in body.named_children:
                    visit(ch, qual)
                return

        if node.type == "function_definition":
            decl = node.child_by_field_name("declarator")
            fn_name = _cpp_declarator_name(source, decl)
            if fn_name:
                body = node.child_by_field_name("body")
                head_end = body.start_byte if body is not None else node.end_byte
                sig = _clean_one_line(source[node.start_byte:head_end].decode("utf-8", errors="replace"))
                qual = f"{scope}::{fn_name}" if (scope and not fn_name.startswith(f"{scope}::")) else fn_name
                short = fn_name.rsplit("::", 1)[-1]
                symbols.append(
                    ExtractedSymbol(
                        rel_path, short, qual, "method" if (scope or "::" in fn_name) else "function",
                        language, sig, scope, start_line, end_line, doc,
                    )
                )
            return

        for ch in node.named_children:
            visit(ch, scope)

    for top in root.named_children:
        visit(top)
    return symbols, refs


def _extract_sql(
    rel_path: str,
    language: str,
    source: bytes,
    root: Node,
) -> tuple[list[ExtractedSymbol], list[RawReference]]:
    symbols: list[ExtractedSymbol] = []
    stack = [root]
    while stack:
        curr = stack.pop()
        if curr.type.startswith("create_"):
            obj_kind = curr.type.removeprefix("create_")
            obj_name = ""
            for ch in curr.named_children:
                if ch.type in {"object_reference", "identifier"}:
                    obj_name = _node_text(source, ch).strip()
                    break
            if obj_name:
                first_line = _node_text(source, curr).splitlines()[0]
                symbols.append(
                    ExtractedSymbol(
                        rel_path=rel_path,
                        name=obj_name,
                        qualified_name=f"{obj_kind}:{obj_name}",
                        kind="sql_object",
                        language=language,
                        signature=_clean_one_line(first_line, 160),
                        parent_name=None,
                        start_line=curr.start_point[0] + 1,
                        end_line=curr.end_point[0] + 1,
                        metadata={"object_type": obj_kind},
                    )
                )
            continue
        for ch in reversed(curr.named_children):
            stack.append(ch)
    return symbols, []


def _extract_css_scss(
    rel_path: str,
    language: str,
    source: bytes,
    root: Node,
) -> tuple[list[ExtractedSymbol], list[RawReference]]:
    symbols: list[ExtractedSymbol] = []
    refs: list[RawReference] = []
    for top in root.named_children:
        start_line = top.start_point[0] + 1
        end_line = top.end_point[0] + 1
        if top.type == "import_statement":
            quoted = _QUOTED_ARG_RE.findall(_node_text(source, top))
            if quoted and not quoted[0].startswith(("http://", "https://", "//")):
                refs.append(RawReference(rel_path, quoted[0], "import", (), start_line))
        elif top.type == "keyframes_statement":
            for ch in top.named_children:
                if "name" in ch.type or ch.type == "identifier":
                    kf = _node_text(source, ch).strip()
                    if kf:
                        symbols.append(
                            ExtractedSymbol(
                                rel_path, kf, f"@keyframes {kf}", "css_rule", language,
                                f"@keyframes {kf}", None, start_line, end_line,
                            )
                        )
                        break
        elif top.type == "rule_set":
            sel_node = next((c for c in top.named_children if c.type == "selectors"), None)
            sel_txt = _clean_one_line(_node_text(source, sel_node), 120)
            if sel_txt and len(symbols) < 200:
                symbols.append(
                    ExtractedSymbol(
                        rel_path, sel_txt, sel_txt, "css_rule", language,
                        sel_txt, None, start_line, end_line,
                    )
                )
    return symbols, refs


def _extract_json(
    rel_path: str,
    language: str,
    source: bytes,
    root: Node,
) -> tuple[list[ExtractedSymbol], list[RawReference]]:
    symbols: list[ExtractedSymbol] = []
    top_obj = next((c for c in root.named_children if c.type == "object"), None)
    if top_obj is not None:
        for pair in top_obj.named_children[:200]:
            if pair.type != "pair":
                continue
            key_n = pair.child_by_field_name("key")
            key_name = _strip_quotes(_node_text(source, key_n)).strip()
            if key_name:
                # Sólo registramos el nombre de la clave estructural, jamás su valor.
                symbols.append(
                    ExtractedSymbol(
                        rel_path=rel_path,
                        name=key_name,
                        qualified_name=key_name,
                        kind="property",
                        language=language,
                        signature=f'"{key_name}"',
                        parent_name=None,
                        start_line=pair.start_point[0] + 1,
                        end_line=pair.end_point[0] + 1,
                    )
                )
    return symbols, []


def _extract_generic_ast(
    rel_path: str,
    language: str | None,
    source: bytes,
    root: Node,
) -> tuple[list[ExtractedSymbol], list[RawReference]]:
    """Extractor genérico seguro para gramáticas adicionales (PHP, Ruby, Swift, Lua, Shell, TOML, YAML)."""
    symbols: list[ExtractedSymbol] = []
    for top in root.named_children[:250]:
        ntype = top.type
        if any(k in ntype for k in ("function", "method", "class", "module", "table")):
            name_n = top.child_by_field_name("name")
            if name_n is None:
                name_n = next((c for c in top.named_children if "identifier" in c.type or "name" in c.type), None)
            name = _clean_one_line(_node_text(source, name_n), 80)
            if name:
                kind = "class" if ("class" in ntype or "module" in ntype) else (
                    "property" if "table" in ntype else "function"
                )
                first_line = _node_text(source, top).splitlines()[0]
                symbols.append(
                    ExtractedSymbol(
                        rel_path=rel_path,
                        name=name,
                        qualified_name=name,
                        kind=kind,
                        language=language,
                        signature=_clean_one_line(first_line, 140),
                        parent_name=None,
                        start_line=top.start_point[0] + 1,
                        end_line=top.end_point[0] + 1,
                    )
                )
    return symbols, []


# ---------------------------------------------------------------------------
# Generación de Chunks Sintácticos Completos (`ast_chunks`)
# ---------------------------------------------------------------------------

_CONTAINER_NODE_TYPES = frozenset({
    "class_definition",
    "class_declaration",
    "abstract_class_declaration",
    "impl_item",
    "trait_item",
    "interface_declaration",
    "namespace_definition",
    "class_specifier",
    "struct_specifier",
})


def _make_chunk(
    rel_path: str,
    chunk_index: int,
    lines: list[str],
    start_line: int,
    end_line: int,
    language: str | None,
    symbol_name: str | None,
    symbol_kind: str | None,
) -> ASTChunk:
    s_line = max(1, min(start_line, len(lines)))
    e_line = max(s_line, min(end_line, len(lines)))
    slice_text = "\n".join(lines[s_line - 1 : e_line])
    content_sha = hashlib.sha256(slice_text.encode("utf-8")).hexdigest()
    chunk_seed = f"{rel_path}:{chunk_index}:{s_line}:{e_line}:{content_sha[:16]}"
    chunk_id = hashlib.sha256(chunk_seed.encode("utf-8")).hexdigest()[:32]
    return ASTChunk(
        chunk_id=chunk_id,
        rel_path=rel_path,
        chunk_index=chunk_index,
        symbol_name=symbol_name,
        symbol_kind=symbol_kind,
        language=language,
        start_line=s_line,
        end_line=e_line,
        content_sha256=content_sha,
        content=slice_text,
    )


def _build_line_fallback_chunks(
    rel_path: str,
    content: str,
    language: str | None,
    max_chunk_chars: int,
) -> tuple[ASTChunk, ...]:
    lines = content.splitlines()
    if not lines:
        return ()
    chunks: list[ASTChunk] = []
    start_idx = 0
    acc_chars = 0
    for idx, line in enumerate(lines):
        line_len = len(line) + 1
        if acc_chars > 0 and (acc_chars + line_len) > max_chunk_chars:
            chunks.append(
                _make_chunk(rel_path, len(chunks), lines, start_idx + 1, idx, language, None, None)
            )
            start_idx = idx
            acc_chars = 0
        acc_chars += line_len
    if start_idx < len(lines):
        chunks.append(
            _make_chunk(rel_path, len(chunks), lines, start_idx + 1, len(lines), language, None, None)
        )
    return tuple(chunks)


def build_ast_chunks(
    rel_path: str,
    content: str,
    language: str | None,
    root: Node | None,
    symbols: list[ExtractedSymbol],
    *,
    max_chunk_chars: int = DEFAULT_MAX_CHUNK_CHARS,
) -> tuple[ASTChunk, ...]:
    """Divide un archivo respetando fronteras de declaraciones AST sin partir funciones a la mitad."""
    if not content.strip():
        return ()
    lines = content.splitlines()
    if root is None or not root.named_children:
        return _build_line_fallback_chunks(rel_path, content, language, max_chunk_chars)

    if len(content) <= max_chunk_chars:
        primary = next((s for s in symbols if s.kind in {"class", "function", "interface", "struct"}), None)
        return (
            _make_chunk(
                rel_path,
                0,
                lines,
                1,
                len(lines),
                language,
                primary.qualified_name if primary else None,
                primary.kind if primary else None,
            ),
        )

    sym_by_start: dict[int, ExtractedSymbol] = {}
    for sym in symbols:
        if sym.kind not in {"endpoint", "route_call", "constant"} and sym.start_line not in sym_by_start:
            sym_by_start[sym.start_line] = sym

    # Construir segmentos sintácticos de primer nivel fusionando comentarios previos con su declaración.
    # Si una clase/contenedor supera `max_chunk_chars`, se descompone en cabecera + métodos completos.
    segments: list[tuple[int, int, str | None, str | None]] = []
    pending_comment_start: int | None = None

    def append_node_segments(node: Node) -> None:
        nonlocal pending_comment_start
        if node.type in {"comment", "line_comment", "block_comment"}:
            if pending_comment_start is None:
                pending_comment_start = node.start_point[0] + 1
            return

        seg_start = pending_comment_start if pending_comment_start is not None else (node.start_point[0] + 1)
        pending_comment_start = None
        seg_end = node.end_point[0] + 1
        sym = sym_by_start.get(node.start_point[0] + 1) or sym_by_start.get(seg_start)

        actual = node
        if node.type == "decorated_definition":
            defn = node.child_by_field_name("definition")
            if defn is not None:
                actual = defn
        elif node.type == "export_statement":
            decl = node.child_by_field_name("declaration")
            if decl is not None:
                actual = decl

        seg_chars = sum(len(lines[i - 1]) + 1 for i in range(seg_start, min(seg_end, len(lines)) + 1))
        if seg_chars > max_chunk_chars and actual.type == "expression_statement" and actual.named_children:
            expr = actual.named_children[0]
            if expr.type == "unary_expression" and expr.named_children:
                expr = expr.named_children[-1]
            if expr.type == "call_expression":
                callee = expr.child_by_field_name("function")
                while callee is not None and callee.type == "parenthesized_expression" and callee.named_children:
                    callee = callee.named_children[0]
                if callee is not None and callee.type in {"function_expression", "arrow_function"}:
                    iife_body = callee.child_by_field_name("body")
                    if iife_body is not None and iife_body.named_children:
                        first_inner = iife_body.named_children[0].start_point[0] + 1
                        if first_inner > seg_start:
                            segments.append((seg_start, first_inner - 1, None, None))
                        for inner in iife_body.named_children:
                            append_node_segments(inner)
                        return
        body = actual.child_by_field_name("body")
        if seg_chars > max_chunk_chars and actual.type in _CONTAINER_NODE_TYPES and body is not None and body.named_children:
            first_member_line = body.named_children[0].start_point[0] + 1
            if first_member_line > seg_start:
                segments.append(
                    (
                        seg_start,
                        first_member_line - 1,
                        sym.qualified_name if sym else None,
                        sym.kind if sym else "class",
                    )
                )
            for member in body.named_children:
                append_node_segments(member)
            return

        if seg_chars > max_chunk_chars and body is not None and len(body.named_children) > 1:
            # Función monolítica extraordinariamente larga: partir sólo entre sentencias hijas completas del cuerpo.
            first_stmt_line = body.named_children[0].start_point[0] + 1
            cur_s = seg_start
            cur_e = max(seg_start, first_stmt_line - 1)
            cur_len = sum(len(lines[i - 1]) + 1 for i in range(cur_s, min(cur_e, len(lines)) + 1))
            for stmt in body.named_children:
                st_s = stmt.start_point[0] + 1
                st_e = stmt.end_point[0] + 1
                st_len = sum(len(lines[i - 1]) + 1 for i in range(st_s, min(st_e, len(lines)) + 1))
                if cur_len > 0 and (cur_len + st_len) > max_chunk_chars and cur_e >= cur_s:
                    segments.append(
                        (cur_s, cur_e, sym.qualified_name if sym else None, sym.kind if sym else None)
                    )
                    cur_s = st_s
                    cur_len = 0
                cur_e = st_e
                cur_len += st_len
            if cur_e >= cur_s:
                segments.append((cur_s, cur_e, sym.qualified_name if sym else None, sym.kind if sym else None))
            return

        segments.append((seg_start, seg_end, sym.qualified_name if sym else None, sym.kind if sym else None))

    for child in root.named_children:
        append_node_segments(child)

    if pending_comment_start is not None:
        segments.append((pending_comment_start, len(lines), None, None))

    if not segments:
        return _build_line_fallback_chunks(rel_path, content, language, max_chunk_chars)

    # Agrupar segmentos adyacentes pequeños sin superar `max_chunk_chars`.
    chunks: list[ASTChunk] = []
    acc_start, acc_end, acc_sym, acc_kind = segments[0]

    def span_chars(s_line: int, e_line: int) -> int:
        s_clamped = max(1, min(s_line, len(lines)))
        e_clamped = max(s_clamped, min(e_line, len(lines)))
        return sum(len(lines[i - 1]) + 1 for i in range(s_clamped, e_clamped + 1))

    for seg_s, seg_e, seg_sym, seg_kind in segments[1:]:
        if seg_s <= acc_end:
            acc_end = max(acc_end, seg_e)
            if acc_sym is None and seg_sym is not None:
                acc_sym, acc_kind = seg_sym, seg_kind
            continue
        merged_chars = span_chars(acc_start, seg_e)
        if merged_chars <= max_chunk_chars:
            acc_end = seg_e
            if acc_sym is None and seg_sym is not None:
                acc_sym, acc_kind = seg_sym, seg_kind
        else:
            chunks.append(
                _make_chunk(rel_path, len(chunks), lines, acc_start, acc_end, language, acc_sym, acc_kind)
            )
            acc_start, acc_end, acc_sym, acc_kind = seg_s, seg_e, seg_sym, seg_kind

    chunks.append(
        _make_chunk(rel_path, len(chunks), lines, acc_start, max(acc_end, len(lines)), language, acc_sym, acc_kind)
    )
    return tuple(chunks)


# ---------------------------------------------------------------------------
# Punto de Entrada Principal por Archivo (`index_file_ast`)
# ---------------------------------------------------------------------------


def index_file_ast(
    rel_path: str,
    content: str,
    *,
    language: str | None = None,
    max_line_chars: int = MAX_AST_LINE_CHARS,
    max_chunk_chars: int = DEFAULT_MAX_CHUNK_CHARS,
) -> ASTFileResult:
    """Parsea en memoria un archivo y extrae símbolos, referencias crudas y chunks sintácticos."""
    norm_path = rel_path.strip().replace("\\", "/").lstrip("/")
    resolved_lang = language if language is not None else detect_language(norm_path)

    if not content or not content.strip():
        return ASTFileResult(
            rel_path=norm_path,
            language=resolved_lang,
            grammar=None,
            skipped_reason="empty",
            has_syntax_errors=False,
            symbols=(),
            references=(),
            chunks=(),
        )

    if _is_minified_or_sourcemap(Path(norm_path), content) or has_oversized_line(
        content, max_line_chars=max_line_chars
    ):
        return ASTFileResult(
            rel_path=norm_path,
            language=resolved_lang,
            grammar=None,
            skipped_reason="minified_or_long_line",
            has_syntax_errors=False,
            symbols=(),
            references=(),
            chunks=(),
        )

    grammar, parser = get_thread_parser(norm_path, resolved_lang)
    if parser is None or grammar is None:
        chunks = _build_line_fallback_chunks(norm_path, content, resolved_lang, max_chunk_chars)
        return ASTFileResult(
            rel_path=norm_path,
            language=resolved_lang,
            grammar=None,
            skipped_reason="unsupported_grammar",
            has_syntax_errors=False,
            symbols=(),
            references=(),
            chunks=chunks,
        )

    source_bytes = content.encode("utf-8")
    tree = parser.parse(source_bytes)
    root = tree.root_node
    has_errors = bool(root.has_error)
    if has_errors and grammar in {"python", "javascript", "typescript", "tsx", "rust", "go"}:
        source_bytes, root = _recover_unclosed_blocks_tree(content, parser, root)
    lang_label = resolved_lang or grammar

    if grammar == "python":
        symbols, refs = _extract_python(norm_path, lang_label, source_bytes, root)
    elif grammar in {"javascript", "typescript", "tsx"}:
        symbols, refs = _extract_js_ts(norm_path, lang_label, source_bytes, root)
    elif grammar in {"html", "vue", "svelte", "astro"}:
        symbols, refs = _extract_html_template(norm_path, lang_label, source_bytes, content, root)
    elif grammar == "rust":
        symbols, refs = _extract_rust(norm_path, lang_label, source_bytes, root)
    elif grammar == "go":
        symbols, refs = _extract_go(norm_path, lang_label, source_bytes, root)
    elif grammar in {"java", "kotlin", "csharp"}:
        symbols, refs = _extract_java_like(norm_path, lang_label, source_bytes, root)
    elif grammar in {"c", "cpp"}:
        symbols, refs = _extract_c_cpp(norm_path, lang_label, source_bytes, root)
    elif grammar == "sql":
        symbols, refs = _extract_sql(norm_path, lang_label, source_bytes, root)
    elif grammar in {"css", "scss"}:
        symbols, refs = _extract_css_scss(norm_path, lang_label, source_bytes, root)
    elif grammar == "json":
        symbols, refs = _extract_json(norm_path, lang_label, source_bytes, root)
    else:
        symbols, refs = _extract_generic_ast(norm_path, lang_label, source_bytes, root)

    chunks = build_ast_chunks(
        norm_path,
        content,
        resolved_lang,
        root,
        symbols,
        max_chunk_chars=max_chunk_chars,
    )

    return ASTFileResult(
        rel_path=norm_path,
        language=resolved_lang,
        grammar=grammar,
        skipped_reason=None,
        has_syntax_errors=has_errors,
        symbols=tuple(symbols),
        references=tuple(refs),
        chunks=chunks,
    )
