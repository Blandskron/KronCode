#!/usr/bin/env bash
# Esqueleto: construye KronCode-<versión>-macos-<arquitectura>.dmg a partir de dist/KronCode.app.
# Uso: build_dmg.sh <versión> <KronCode.app> <carpeta de salida>
# Sin firma ni notarización, Gatekeeper bloquea la aplicación en otros equipos (KC-12-T04).
set -euo pipefail

version="$1"
app="$2"
output="$3"
case "$(uname -m)" in
  arm64) label=arm64 ;;
  *) label=x64 ;;
esac
root="$(mktemp -d)"
trap 'rm -rf "$root"' EXIT

cp -R "$app" "$root/KronCode.app"
ln -s /Applications "$root/Applications"
hdiutil create -volname KronCode -srcfolder "$root" -format UDZO -ov "$output/KronCode-$version-macos-$label.dmg"
