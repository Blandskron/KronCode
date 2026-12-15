# -*- mode: python ; coding: utf-8 -*-
"""Bundle `PyInstaller --onedir` de KronCode Desktop.

Úsalo mediante `python packaging/build_bundle.py`, que recopila los estáticos,
fija el entorno de compilación y verifica el resultado. La variable
`KRONCODE_BUNDLE_STATIC` indica la carpeta de `collectstatic`.
"""

import importlib.util
import os
import sys
from pathlib import Path

from PyInstaller.utils.hooks import collect_data_files


ROOT = Path(SPECPATH).resolve().parents[1]
STATIC = Path(os.environ["KRONCODE_BUNDLE_STATIC"]).resolve()
if not (STATIC / "css" / "kroncode.css").is_file():
    raise SystemExit("Ejecuta collectstatic antes de compilar: falta css/kroncode.css en KRONCODE_BUNDLE_STATIC.")
sys.path.insert(0, str(ROOT))


def _is_test(parts):
    return any(part in {"tests", "test"} or part.startswith("test_") for part in parts)


def modules(package):
    """Enumerar submódulos sin importarlos: los modelos exigen Django configurado."""
    spec = importlib.util.find_spec(package)
    found = {package}
    for location in spec.submodule_search_locations or ():
        base = Path(location)
        for path in base.rglob("*.py"):
            relative = path.relative_to(base).with_suffix("").parts
            if "__pycache__" in relative or _is_test(relative):
                continue
            if relative[-1] == "__init__":
                relative = relative[:-1]
            found.add(".".join((package, *relative)).rstrip("."))
    return found


DJANGO_APPS = ("admin", "auth", "contenttypes", "sessions", "messages", "staticfiles")

# Gramáticas precompiladas de Tree-sitter incluidas en el bundle offline (evita arrastrar ~130 MB
# de lenguajes exóticos no usados; `scss` cubre también CSS estándar cuando `css.pyd` no está).
TREESITTER_BINDINGS = (
    "astro", "bash", "c", "cmake", "cpp", "dockerfile", "elixir", "go", "graphql",
    "html", "ini", "java", "javascript", "json", "kotlin", "lua", "make", "markdown",
    "php", "proto", "python", "r", "ruby", "rust", "scala", "scss", "sql", "svelte",
    "swift", "toml", "tsx", "typescript", "vue",
    *(("css",) if sys.platform != "win32" else ()),
)


def _treesitter_hiddenimports():
    spec = importlib.util.find_spec("tree_sitter_language_pack")
    if spec is None or not spec.submodule_search_locations:
        return set()
    bindings_dir = Path(next(iter(spec.submodule_search_locations))) / "bindings"
    available = {
        p.name.split(".", 1)[0]
        for p in bindings_dir.iterdir()
        if p.is_file() and p.suffix.lower() in {".pyd", ".so"}
    } if bindings_dir.is_dir() else set()
    return {
        "tree_sitter",
        "tree_sitter_language_pack",
        "tree_sitter_language_pack.bindings",
        "tree_sitter_c_sharp",
        "tree_sitter_embedded_template",
        "tree_sitter_yaml",
        *(f"tree_sitter_language_pack.bindings.{name}" for name in TREESITTER_BINDINGS if name in available),
    }


# Django carga por nombre aplicaciones, migraciones, comandos, backends, middleware,
# procesadores de contexto, etiquetas de plantilla y formatos regionales.
hiddenimports = sorted(set().union(
    modules("apps"), modules("config"), modules("desktop"),
    *(modules(f"django.contrib.{app}") for app in DJANGO_APPS),
    modules("django.core.management.commands"),
    modules("django.db.backends.sqlite3"),
    modules("django.conf.locale.en"),
    modules("django.conf.locale.es"),
    modules("django.core.cache.backends"),
    modules("django.core.files.storage"),
    modules("django.middleware"),
    modules("django.template"),
    modules("django.templatetags"),
    modules("django.views"),
    modules("uvicorn"),
    modules("wsproto"),
    modules("winpty" if sys.platform == "win32" else "ptyprocess"),
    modules("keyring.backends"),
    modules("platformdirs"),
    modules("watchdog"),
    modules("sqlite_vec"),
    _treesitter_hiddenimports(),
))

if sys.platform.startswith("linux"):
    # pywebview elige GTK en tiempo de ejecución y gi carga sus adaptadores por nombre.
    hiddenimports += sorted({"webview.platforms.gtk", "cairo", "gi._gi_cairo"} | modules("gi"))

datas = [
    (str(ROOT / "templates"), "templates"),
    (str(STATIC), "staticfiles"),
    # Plantillas de django.contrib (admin, formularios) y traducciones al español.
    *collect_data_files("django", excludes=["**/locale/**", "**/static/**", "**/*.py", "**/*.pyc"]),
    *collect_data_files("django", includes=["**/locale/es/**/*.mo"]),
    *collect_data_files("sqlite_vec", includes=["*.dll", "*.so", "*.dylib"]),
]

excludes = [
    "llama_cpp",  # Etapa 3 lo reemplaza por llama-server fuera del bundle.
    "tkinter",
    "pytest",
    "IPython",
    "pip",
    "PyInstaller",
    "setuptools",
    "pkg_resources",
    "tests",
]

a = Analysis(
    [str(ROOT / "kroncode_app.py")],
    pathex=[str(ROOT)],
    binaries=[],
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[str(Path(SPECPATH) / "hooks")],
    runtime_hooks=[],
    excludes=excludes,
    noarchive=False,
    optimize=0,
)

# En Linux, GTK, WebKitGTK y las bibliotecas base vienen del sistema: mezclarlas con
# copias del equipo de compilación rompe los controladores gráficos y los procesos de WebKit.
SYSTEM_ROOTS = ("/lib/", "/lib64/", "/usr/")
BUNDLED_LIBRARIES = ("libpython", "libbz2")  # libbz2 cambia de nombre entre distribuciones.
GTK_DATA = ("gi_typelibs/", "lib/gdk-pixbuf/", "share/")
GTK_RUNTIME_HOOKS = {"pyi_rth_gi", "pyi_rth_gio", "pyi_rth_glib", "pyi_rth_gdkpixbuf", "pyi_rth_gtk"}


def _from_system(entry):
    destination, source, kind = entry
    if destination.startswith(GTK_DATA):
        return True
    return (
        kind in {"BINARY", "DATA"} and str(source).startswith(SYSTEM_ROOTS)
        and not Path(destination).name.startswith(BUNDLED_LIBRARIES)
    )


if sys.platform.startswith("linux"):
    a.binaries = [entry for entry in a.binaries if not _from_system(entry)]
    a.datas = [entry for entry in a.datas if not _from_system(entry)]
    a.scripts = [entry for entry in a.scripts if entry[0] not in GTK_RUNTIME_HOOKS]

pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="KronCode",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=False,
    disable_windowed_traceback=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    icon=str(ROOT / "packaging" / "windows" / "kroncode.ico") if sys.platform == "win32" else None,
)

coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=False,
    name="KronCode",
)

if sys.platform == "darwin":
    from runpy import run_path

    version = run_path(str(ROOT / "apps" / "core" / "__version__.py"))["__version__"]
    app = BUNDLE(
        coll,
        name="KronCode.app",
        bundle_identifier="com.blandskron.kroncode",
        version=version.partition("-")[0],
        info_plist={"NSHighResolutionCapable": True, "LSMinimumSystemVersion": "13.0"},
    )
