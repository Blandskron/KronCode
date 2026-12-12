"""Construir los instaladores de KronCode para el sistema actual.

    python packaging/build_bundle.py
    python packaging/build_installer.py            # todos los formatos del sistema
    python packaging/build_installer.py --only deb

Verifica `dist/KronCode/`, deja los instaladores en `dist/installers/` y escribe un
archivo `.sha256` junto a cada uno.
"""

import argparse
import hashlib
import importlib.util
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path
from runpy import run_path


ROOT = Path(__file__).resolve().parents[1]
PACKAGING = ROOT / "packaging"
OUTPUT = ROOT / "dist" / "installers"
FORMATS = {"win32": ("inno",), "linux": ("deb", "appimage"), "darwin": ("dmg",)}
PATTERNS = {"inno": "*.exe", "deb": "*.deb", "appimage": "*.AppImage", "dmg": "*.dmg"}


class InstallerError(RuntimeError):
    """No se pudo construir un instalador."""


def app_version():
    return run_path(str(ROOT / "apps" / "core" / "__version__.py"))["__version__"]


def numeric_version(version):
    """Convertir SemVer a los cuatro números que exige Windows: 0.3.0-alpha.1 → 0.3.0.1."""
    match = re.fullmatch(r"(\d+)\.(\d+)\.(\d+)(?:-[A-Za-z]+\.(\d+))?", version)
    if match is None:
        raise InstallerError(f"Versión no admitida: {version}")
    return ".".join(part or "0" for part in match.groups())


def find_iscc():
    found = shutil.which("ISCC")
    candidates = [Path(found)] if found else []
    for variable in ("ProgramFiles(x86)", "ProgramFiles", "LOCALAPPDATA"):
        if base := os.environ.get(variable):
            folder = Path(base) / ("Programs" if variable == "LOCALAPPDATA" else "")
            candidates.append(folder / "Inno Setup 6" / "ISCC.exe")
    for candidate in candidates:
        if candidate.is_file():
            return candidate
    raise InstallerError("Falta Inno Setup 6 (ISCC.exe).")


def command(kind, version):
    bundle = ROOT / "dist" / "KronCode"
    if kind == "inno":
        return [
            str(find_iscc()), "/Qp", f"/DAppVersion={version}", f"/DNumericVersion={numeric_version(version)}",
            f"/DBundleDir={bundle}", f"/O{OUTPUT}", str(PACKAGING / "windows" / "kroncode.iss"),
        ]
    script = PACKAGING / {
        "deb": "linux/build_deb.sh", "appimage": "linux/build_appimage.sh", "dmg": "macos/build_dmg.sh",
    }[kind]
    source = ROOT / "dist" / "KronCode.app" if kind == "dmg" else bundle
    return ["bash", str(script), version, str(source), str(OUTPUT)]


def write_checksum(path):
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        while block := stream.read(1024 * 1024):
            digest.update(block)
    # Formato de `sha256sum --check`.
    target = path.with_name(path.name + ".sha256")
    target.write_text(f"{digest.hexdigest()}  {path.name}\n", encoding="utf-8", newline="\n")
    return target


def _verify_bundle():
    spec = importlib.util.spec_from_file_location("kroncode_build_bundle", PACKAGING / "build_bundle.py")
    builder = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(builder)
    try:
        builder.verify()
    except builder.BundleError as error:
        raise InstallerError(str(error)) from None


def build(kinds):
    _verify_bundle()
    version = app_version()
    OUTPUT.mkdir(parents=True, exist_ok=True)
    built = []
    for kind in kinds:
        for old in (*OUTPUT.glob(PATTERNS[kind]), *OUTPUT.glob(PATTERNS[kind] + ".sha256")):
            old.unlink()
        subprocess.run(command(kind, version), cwd=ROOT, check=True, shell=False)
        results = list(OUTPUT.glob(PATTERNS[kind]))
        if len(results) != 1:
            raise InstallerError(f"El formato {kind} debía producir un archivo y produjo {len(results)}.")
        write_checksum(results[0])
        built.append(results[0])
    return built


def main(argv=None):
    kinds = FORMATS.get(sys.platform, ())
    parser = argparse.ArgumentParser(description=__doc__.strip().splitlines()[0])
    parser.add_argument("--only", choices=kinds, help="Construye un solo formato.")
    options = parser.parse_args(argv)
    try:
        for path in build((options.only,) if options.only else kinds):
            print(f"{path.relative_to(ROOT).as_posix()} · {path.stat().st_size / 2**20:.1f} MiB")
    except (InstallerError, OSError, subprocess.CalledProcessError) as error:
        print(f"build_installer: FALLÓ · {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
