#!/usr/bin/env bash
# Construye KronCode-<versión>-linux-<arquitectura>.AppImage a partir del bundle.
# Uso: build_appimage.sh <versión> <carpeta del bundle> <carpeta de salida>
# Requiere APPIMAGETOOL y APPIMAGE_RUNTIME con archivos ya verificados: el script no descarga nada.
# La AppImage usa el WebKitGTK 4.1 del sistema.
set -euo pipefail

version="$1"
bundle="$2"
output="$3"
: "${APPIMAGETOOL:?Indica la ruta de appimagetool}"
: "${APPIMAGE_RUNTIME:?Indica la ruta del runtime de AppImage}"
here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
machine="$(uname -m)"
case "$machine" in
  x86_64) label=x64 ;;
  aarch64) label=arm64 ;;
  *) echo "Arquitectura no admitida: $machine" >&2; exit 1 ;;
esac
root="$(mktemp -d)"
trap 'rm -rf "$root"' EXIT

install -d "$root/usr/lib"
cp -a "$bundle" "$root/usr/lib/kroncode"
ln -s usr/lib/kroncode/KronCode "$root/AppRun"
install -m644 "$here/kroncode.desktop" "$root/kroncode.desktop"
install -m644 "$here/../../static/img/kroncode-icon.svg" "$root/kroncode.svg"
chmod -R u=rwX,go=rX "$root"

ARCH="$machine" APPIMAGE_EXTRACT_AND_RUN=1 "$APPIMAGETOOL" --no-appstream \
  --runtime-file "$APPIMAGE_RUNTIME" "$root" "$output/KronCode-$version-linux-$label.AppImage"
