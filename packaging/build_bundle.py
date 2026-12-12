"""Compilar y verificar el bundle `PyInstaller --onedir` de KronCode Desktop.

    python packaging/build_bundle.py            # compila, verifica y prueba el arranque
    python packaging/build_bundle.py --verify   # sólo verifica dist/KronCode
"""

import argparse
import fnmatch
import json
import os
import secrets
import shutil
import subprocess
import sys
import zipfile
from pathlib import Path
from tempfile import TemporaryDirectory


ROOT = Path(__file__).resolve().parents[1]
SPEC = ROOT / "packaging" / "pyinstaller" / "kroncode.spec"
BUILD = ROOT / "build" / "pyinstaller"
DIST = ROOT / "dist"
BUNDLE = DIST / "KronCode"
REPORT = DIST / "KronCode-bundle-report.json"
EXECUTABLE = "KronCode.exe" if os.name == "nt" else "KronCode"
MAX_COMPRESSED = 180 * 1024 * 1024

CA_BUNDLE = "_internal/certifi/cacert.pem"
# Nombres que nunca deben entrar al bundle: datos del usuario, secretos y modelos.
FORBIDDEN_FILES = (
    ".env", ".env.*", "*.sqlite3", "*.sqlite3-*", "*.sqlite3.bak-*", "db.sqlite3*",
    "*.gguf", "*.gguf.part", "django-secret-key", "desktop.toml", "launcher.lock", "*.pem", "*.key",
)
FORBIDDEN_DIRECTORIES = ("models", ".git", ".venv", "venv", "__pycache__")
REQUIRED = (
    "staticfiles/css/kroncode.css",
    "staticfiles/kds/index.css",
    "staticfiles/vendor/lucide/sprite.svg",
    "staticfiles/js/app.js",
    "staticfiles/img/kroncode-icon.svg",
    "staticfiles/vendor",
    "templates/base/base.html",
    "templates/projects/list.html",
)


class BundleError(RuntimeError):
    """El bundle no cumple una condición de seguridad o de contenido."""


def _build_environment(data_dir):
    # Entorno mínimo y determinista: sin .env ni variables del desarrollador.
    env = {
        name: os.environ[name]
        for name in ("PATH", "SYSTEMROOT", "WINDIR", "TEMP", "TMP", "TMPDIR", "HOME", "USERPROFILE",
                     "LOCALAPPDATA", "APPDATA", "LANG", "LC_ALL")
        if name in os.environ
    }
    env.update({
        "PYTHONHASHSEED": "0",
        "PYTHONIOENCODING": "utf-8",
        "PYTHONDONTWRITEBYTECODE": "1",
        "KRONCODE_DATA_DIR": str(data_dir),
        "DJANGO_SECRET_KEY": secrets.token_urlsafe(48),
        "DJANGO_SETTINGS_MODULE": "config.settings",
    })
    return env


def _run(argv, env, **options):
    subprocess.run(argv, cwd=ROOT, env=env, check=True, shell=False, **options)


def build():
    for directory in (BUILD, BUNDLE):
        if directory.exists():
            if not directory.resolve().is_relative_to(ROOT):
                raise BundleError(f"Directorio de compilación fuera del repositorio: {directory}")
            shutil.rmtree(directory)
    BUILD.mkdir(parents=True)
    collect = BUILD / "collect"
    env = _build_environment(collect)
    _run([sys.executable, "manage.py", "collectstatic", "--noinput", "--verbosity", "0"], env)
    env["KRONCODE_BUNDLE_STATIC"] = str(collect / "static")
    _run([
        sys.executable, "-m", "PyInstaller", str(SPEC), "--noconfirm", "--clean",
        "--distpath", str(DIST), "--workpath", str(BUILD / "work"), "--log-level", "WARN",
    ], env)


def _matches(name, patterns):
    return any(fnmatch.fnmatchcase(name.lower(), pattern.lower()) for pattern in patterns)


def _is_public_ca_bundle(path, relative):
    """Reconocer los certificados raíz públicos que `httpx` necesita para HTTPS."""
    return relative.as_posix() == CA_BUNDLE and b"PRIVATE KEY" not in path.read_bytes()


def verify(bundle=BUNDLE):
    """Comprobar el contenido y devolver el reporte de tamaño y árbol."""
    if not (bundle / EXECUTABLE).is_file():
        raise BundleError(f"Falta el ejecutable {EXECUTABLE}.")
    internal = bundle / "_internal"
    if not internal.is_dir():
        raise BundleError("Falta la carpeta _internal del bundle --onedir.")
    problems = []
    files = []
    for path in sorted(bundle.rglob("*")):
        relative = path.relative_to(bundle)
        if path.is_symlink():
            problems.append(f"enlace simbólico: {relative.as_posix()}")
        elif path.is_dir():
            if path.name.lower() in FORBIDDEN_DIRECTORIES and any(path.iterdir()):
                problems.append(f"directorio prohibido: {relative.as_posix()}")
        elif _matches(path.name, FORBIDDEN_FILES) and not _is_public_ca_bundle(path, relative):
            problems.append(f"archivo prohibido: {relative.as_posix()}")
        else:
            files.append(path)
    for required in REQUIRED:
        if not (internal / required).exists():
            problems.append(f"falta {required}")
    if problems:
        raise BundleError("El bundle no es apto:\n  " + "\n  ".join(problems))

    size = sum(path.stat().st_size for path in files)
    with TemporaryDirectory() as directory:
        archive = Path(directory) / "KronCode.zip"
        with zipfile.ZipFile(archive, "w", zipfile.ZIP_DEFLATED, compresslevel=9) as output:
            for path in files:
                output.write(path, path.relative_to(bundle.parent).as_posix())
        compressed = archive.stat().st_size
    if compressed > MAX_COMPRESSED:
        raise BundleError(f"El bundle comprimido pesa {compressed / 2**20:.1f} MiB; el límite es 180 MiB.")

    top = {}
    for path in files:
        relative = path.relative_to(internal) if path.is_relative_to(internal) else path.relative_to(bundle)
        key = relative.parts[0] if len(relative.parts) > 1 else "(archivos sueltos)"
        top[key] = top.get(key, 0) + path.stat().st_size
    largest = sorted(top.items(), key=lambda item: item[1], reverse=True)[:15]
    return {
        "executable": f"dist/KronCode/{EXECUTABLE}",
        "platform": sys.platform,
        "python": sys.version.split()[0],
        "files": len(files),
        "size_bytes": size,
        "compressed_bytes": compressed,
        "largest_entries": [{"path": name, "bytes": total} for name, total in largest],
    }


def smoke(bundle=BUNDLE):
    """Ejecutar `--headless-check` del bundle con una instalación temporal."""
    with TemporaryDirectory() as directory:
        env = _build_environment(Path(directory))
        env.pop("DJANGO_SETTINGS_MODULE")
        env["PATH"] = os.pathsep.join(  # El bundle no debe depender de un Python del sistema.
            entry for entry in env.get("PATH", "").split(os.pathsep)
            if not (Path(entry) / ("python.exe" if os.name == "nt" else "python3")).exists()
        )
        try:
            result = subprocess.run(
                [str(bundle / EXECUTABLE), "--headless-check"], cwd=directory, env=env, shell=False,
                capture_output=True, timeout=180,
            )
        except OSError as error:
            # Por ejemplo, Smart App Control o WDAC rechazan un ejecutable sin firma.
            raise BundleError(f"El sistema no permitió ejecutar el bundle: {error.strerror or error}") from None
        log = Path(directory) / "logs" / "launcher.log"
        detail = log.read_text(encoding="utf-8", errors="replace") if log.is_file() else ""
        if result.returncode != 0:
            errors = result.stderr.decode("utf-8", errors="replace")
            raise BundleError(f"--headless-check terminó con {result.returncode}.\n{errors}{detail}")
        if "Servidor Desktop detenido." not in detail:
            raise BundleError(f"El registro no muestra el cierre del servidor.\n{detail}")
        return [line.split(" ", 3)[-1] for line in detail.splitlines()]


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.strip().splitlines()[0])
    parser.add_argument("--verify", action="store_true", help="No compila; verifica dist/KronCode existente.")
    parser.add_argument("--no-smoke", action="store_true", help="Omite el arranque --headless-check del bundle.")
    options = parser.parse_args(argv)
    try:
        if not options.verify:
            build()
        report = verify()
        if not options.no_smoke:
            report["headless_check"] = smoke()
    except (BundleError, subprocess.CalledProcessError, subprocess.TimeoutExpired) as error:
        print(f"build_bundle: FALLÓ · {error}", file=sys.stderr)
        return 1
    REPORT.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
