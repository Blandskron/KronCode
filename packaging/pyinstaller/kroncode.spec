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
if not (STATIC / "css" / "base.css").is_file():
    raise SystemExit("Ejecuta collectstatic antes de compilar: falta css/base.css en KRONCODE_BUNDLE_STATIC.")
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
    modules("keyring.backends"),
    modules("platformdirs"),
))

datas = [
    (str(ROOT / "templates"), "templates"),
    (str(STATIC), "staticfiles"),
    # Plantillas de django.contrib (admin, formularios) y traducciones al español.
    *collect_data_files("django", excludes=["**/locale/**", "**/static/**", "**/*.py", "**/*.pyc"]),
    *collect_data_files("django", includes=["**/locale/es/**/*.mo"]),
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
)

coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=False,
    name="KronCode",
)
