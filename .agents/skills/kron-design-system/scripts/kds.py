"""Mantener y verificar el Kron Design System. Sólo usa la biblioteca estándar.

    python .agents/skills/kron-design-system/scripts/kds.py check
    python .agents/skills/kron-design-system/scripts/kds.py tokens
    python .agents/skills/kron-design-system/scripts/kds.py icons --lucide RUTA/lucide-static

`check` falla si hay colores sueltos, variables inexistentes, estilos en línea,
iconos que no están en el sprite, pares con contraste insuficiente o un
tokens.json desactualizado. `tokens` regenera la exportación para otros stacks.
`icons` reconstruye el sprite desde un paquete oficial de Lucide ya descargado.
"""

import argparse
import json
import re
import sys
from hashlib import sha256
from pathlib import Path


ROOT = Path(__file__).resolve().parents[4]
KDS = ROOT / "static" / "kds"
BRAND = ROOT / "static" / "css" / "brand.css"
TOKENS = KDS / "tokens"
EXPORT = TOKENS / "tokens.json"
SPRITE = ROOT / "static" / "vendor" / "lucide" / "sprite.svg"
MANIFEST = ROOT / "static" / "vendor" / "manifest.json"
# Únicos archivos que pueden contener colores en bruto.
COLOR_SOURCES = {TOKENS / "primitives.css", TOKENS / "semantic.css", BRAND, ROOT / "static" / "css" / "code-theme.css"}
ICONS = (
    "arrow-up bot check chevron-right circle-alert circle-check copy cpu file file-text folder folder-open git-branch hard-drive "
    "info keyboard layout-dashboard loader-circle lock log-out menu message-square messages-square monitor moon "
    "panel-bottom panel-left panel-right play plus search settings shield sliders-horizontal sparkles square sun terminal trash-2 triangle-alert wrench x"
).split()
_FILLED = {"square"}

_COMMENT = re.compile(r"/\*.*?\*/", re.S)
_COLOR = re.compile(r"#[0-9a-fA-F]{3,8}\b(?!-)|\b(?:rgb|hsl|oklch|lab)a?\(", re.I)
_DECLARATION = re.compile(r"(--[\w-]+)\s*:\s*([^;]+);")
_USE = re.compile(r"var\((--kron-[\w-]+)")
# (texto, fondo, mínimo WCAG)
PAIRS = [
    *((text, surface, 4.5) for text in ("text", "text-secondary", "text-tertiary")
      for surface in ("bg", "bg-subtle", "surface")),
    ("text", "bg-emphasis", 4.5), ("text-secondary", "bg-muted", 4.5), ("text-secondary", "hover", 4.5),
    ("text-secondary", "selected", 4.5),
    ("on-action", "action", 4.5), ("on-action", "action-hover", 4.5),
    ("accent", "bg", 4.5), ("accent", "bg-subtle", 4.5), ("accent", "surface", 4.5),
    ("accent-strong", "accent-subtle", 4.5),
    *((state, f"{state}-subtle", 4.5) for state in ("success", "warning", "danger", "info")),
    *((state, "surface", 4.5) for state in ("success", "warning", "danger", "info")),
    ("border-input", "bg", 3), ("border-input", "bg-subtle", 3), ("focus-ring", "bg", 3),
    ("focus-ring", "bg-subtle", 3), ("focus-ring", "bg-muted", 3),
    ("accent-solid", "bg", 3), ("accent-solid", "bg-subtle", 3),
]


def _css(path):
    return _COMMENT.sub("", path.read_text(encoding="utf-8"))


def _rules(path):
    for selector, body in re.findall(r"([^{}]+)\{([^{}]*)\}", _css(path)):
        yield [part.strip() for part in selector.split(",")], dict(_DECLARATION.findall(body))


def themes():
    """Valores declarados en los tokens y en la marca, por tema."""
    light, dark = {}, {}
    for path in (TOKENS / "primitives.css", TOKENS / "semantic.css", TOKENS / "components.css", BRAND):
        for selectors, values in _rules(path):
            if "[data-density=\"compact\"]" in selectors or "[data-density]" in selectors:
                continue
            values = {name: " ".join(value.split()) for name, value in values.items()}
            if ":root" in selectors:
                light.update(values)
                dark.update(values) if ".dark" in selectors or "[data-theme=\"light\"]" not in selectors else None
            elif ".dark" in selectors:
                dark.update(values)
    return {"light": light, "dark": {**light, **dark}}


def resolve(value, values, depth=0):
    """Sustituir `var()` hasta llegar al valor final."""
    if depth > 12:
        raise ValueError(f"Referencia circular: {value}")
    match = re.search(r"var\((--[\w-]+)(?:,\s*((?:[^()]|\([^()]*\))*))?\)", value)
    if not match:
        return value
    inner = values.get(match[1], match[2])
    if inner is None:
        raise KeyError(match[1])
    return resolve(value[:match.start()] + inner + value[match.end():], values, depth + 1)


def _channels(value):
    if value.startswith("#"):
        return [int(value[index:index + 2], 16) for index in (1, 3, 5)], 1.0
    numbers = [float(item) for item in re.findall(r"[\d.]+", value)]
    return numbers[:3], numbers[3] if len(numbers) > 3 else 1.0


def contrast(foreground, background, base):
    def luminance(color):
        parts = [item / 255 for item in color]
        parts = [item / 12.92 if item <= 0.04045 else ((item + 0.055) / 1.055) ** 2.4 for item in parts]
        return 0.2126 * parts[0] + 0.7152 * parts[1] + 0.0722 * parts[2]

    def over(color, under):
        (channels, alpha) = _channels(color)
        return [item * alpha + below * (1 - alpha) for item, below in zip(channels, under)]

    under = over(background, _channels(base)[0])
    high, low = sorted((luminance(over(foreground, under)), luminance(under)), reverse=True)
    return (high + 0.05) / (low + 0.05)


def contrast_table():
    for theme, values in themes().items():
        color = {name: resolve(f"var(--kron-{name})", values) for pair in PAIRS for name in pair[:2]}
        base = resolve("var(--kron-surface)", values)
        for text, surface, minimum in PAIRS:
            yield theme, text, surface, minimum, contrast(color[text], color[surface], base)


def _stylesheets():
    return [path for folder in ("static/kds", "static/css") for path in sorted((ROOT / folder).rglob("*.css"))]


def _markup():
    return sorted((ROOT / "templates").rglob("*.html"))


def _scripts():
    return sorted((ROOT / "static" / "js").glob("*.js"))


def sprite_icons():
    return set(re.findall(r'<symbol id="i-([\w-]+)"', SPRITE.read_text(encoding="utf-8")))


def icon_references():
    found = {}
    for path in [*_markup(), *_scripts(), *sorted((ROOT / "apps").rglob("*.py"))]:
        if "tests" in path.name:
            continue
        text = path.read_text(encoding="utf-8")
        names = re.findall(r"#i-([\w-]+)", text) + re.findall(r"{%\s*icon\s+[\"']([\w-]+)[\"']", text)
        names += re.findall(r"\bicon=[\"']([\w-]+)[\"']", text) + re.findall(r"KronCode\.icon\('([\w-]+)'", text)
        for name in names:
            found.setdefault(name, path)
    return found


def check():
    problems = []

    def name(path):
        return path.relative_to(ROOT).as_posix()

    declared = {item for path in _stylesheets() for item, _ in _DECLARATION.findall(_css(path))}
    for path in _stylesheets():
        css = _css(path)
        if path not in COLOR_SOURCES:
            problems += [f"{name(path)}: color sin token {match[0]}" for match in _COLOR.finditer(css)]
        problems += [f"{name(path)}: variable inexistente {item}" for item in sorted(set(_USE.findall(css)) - declared)
                     if not item.startswith("--kron-product-")]
        for pattern, reason in ((r"backdrop-filter", "glassmorphism"), (r"(?:linear|radial|conic)-gradient", "degradado")):
            if re.search(pattern, css):
                problems.append(f"{name(path)}: {reason}")
    for path in (KDS.rglob("*.css")):
        if "kroncode" in _css(path).lower() or "terracotta" in _css(path):
            problems.append(f"{name(path)}: la base común no puede depender de un producto")
    for path in _markup():
        text = re.sub(r"{% comment %}.*?{% endcomment %}", "", path.read_text(encoding="utf-8"), flags=re.S)
        for match in re.finditer(r"\sstyle\s*=|<style\b|\son\w+\s*=\s*[\"']|(?:src|href)=[\"']https?://", text):
            problems.append(f"{name(path)}: {match[0].strip()} no permitido")
    references = icon_references()
    available = sprite_icons()
    problems += [f"{name(path)}: icono inexistente {icon}" for icon, path in references.items() if icon not in available]
    problems += [f"{name(SPRITE)}: icono sin uso {icon}" for icon in sorted(available - set(references))]
    for theme, text, surface, minimum, ratio in contrast_table():
        if ratio < minimum:
            problems.append(f"contraste {theme}: {text} sobre {surface} {ratio:.2f} < {minimum}")
    if not EXPORT.is_file() or EXPORT.read_text(encoding="utf-8") != export():
        problems.append(f"{name(EXPORT)}: desactualizado; ejecuta kds.py tokens")
    return problems


def export():
    """Tokens resueltos, para consumir el sistema desde Angular, React u otros."""
    result = {"$description": "Generado por kds.py tokens. No editar.", "name": "Kron Design System"}
    for theme, values in themes().items():
        result[theme] = {
            item.removeprefix("--"): resolve(value, values) for item, value in sorted(values.items())
        }
    return json.dumps(result, ensure_ascii=False, indent=2) + "\n"


def build_icons(package):
    version = json.loads((package / "package.json").read_text(encoding="utf-8"))["version"]
    symbols = []
    for icon in ICONS:
        source = (package / "icons" / f"{icon}.svg").read_text(encoding="utf-8")
        inner = re.sub(r"\s*\n\s*", "", re.search(r"<svg[^>]*>(.*)</svg>", source, re.S)[1])
        fill = ' fill="currentColor"' if icon in _FILLED else ""
        symbols.append(f'<symbol id="i-{icon}" viewBox="0 0 24 24"{fill}>{inner}</symbol>')
    sprite = f"<!-- lucide-static v{version} - ISC -->\n" + \
        '<svg xmlns="http://www.w3.org/2000/svg" width="0" height="0" aria-hidden="true" focusable="false" class="sprite">\n' + \
        "\n".join(symbols) + "\n</svg>\n"
    SPRITE.write_text(sprite, encoding="utf-8", newline="\n")
    manifest = json.loads(MANIFEST.read_text(encoding="utf-8"))
    for library in manifest["libraries"]:
        if library["name"] == "Lucide":
            library["version"] = version
            library["files"]["lucide/sprite.svg"] = sha256(SPRITE.read_bytes()).hexdigest()
    MANIFEST.write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n")


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("action", choices=("check", "contrast", "tokens", "icons"))
    parser.add_argument("--lucide", type=Path, help="Carpeta del paquete lucide-static.")
    options = parser.parse_args()
    if options.action == "icons":
        if options.lucide is None:
            parser.error("icons requiere --lucide")
        build_icons(options.lucide)
    elif options.action == "tokens":
        EXPORT.write_text(export(), encoding="utf-8", newline="\n")
    elif options.action == "contrast":
        for theme, text, surface, minimum, ratio in contrast_table():
            print(f"{theme:5} {text:16} {surface:16} {ratio:5.2f}  (mínimo {minimum})")
    else:
        problems = check()
        for problem in problems:
            print(f"- {problem}")
        print(f"{len(problems)} problemas." if problems else "Kron Design System verificado.")
        return bool(problems)
    return 0


if __name__ == "__main__":
    sys.exit(main())
