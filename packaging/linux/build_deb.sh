#!/usr/bin/env bash
# Construye kroncode_<versión>_<arquitectura>.deb a partir del bundle.
# Uso: build_deb.sh <versión> <carpeta del bundle> <carpeta de salida>
set -euo pipefail

version="${1/-/\~}"  # 0.3.0-alpha.1 debe ordenar antes que 0.3.0.
bundle="$2"
output="$3"
here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
arch="$(dpkg --print-architecture)"
root="$(mktemp -d)"
trap 'rm -rf "$root"' EXIT

install -d "$root/DEBIAN" "$root/opt" "$root/usr/bin" "$root/usr/share/doc/kroncode"
cp -a "$bundle" "$root/opt/kroncode"
ln -s /opt/kroncode/KronCode "$root/usr/bin/kroncode"
install -Dm644 "$here/kroncode.desktop" "$root/usr/share/applications/kroncode.desktop"
install -Dm644 "$here/../../static/img/kroncode-icon.svg" "$root/usr/share/icons/hicolor/scalable/apps/kroncode.svg"
cat > "$root/usr/share/doc/kroncode/copyright" <<TEXT
KronCode - https://github.com/Blandskron/KronCode
La licencia del proyecto está pendiente de definición.
TEXT
# Sólo lectura para todos salvo root, que es el propietario final.
chmod -R u=rwX,go=rX "$root"

cat > "$root/DEBIAN/control" <<CONTROL
Package: kroncode
Version: $version
Architecture: $arch
Maintainer: Blandskron <Blandskron@users.noreply.github.com>
Installed-Size: $(du -sk --exclude=DEBIAN "$root" | cut -f1)
Depends: libc6 (>= 2.35), libstdc++6, zlib1g, libexpat1, libffi8, liblzma5, libuuid1, libsqlite3-0, libssl3 | libssl3t64, libcairo2, libcairo-gobject2, libgirepository-1.0-1, gir1.2-gtk-3.0, gir1.2-webkit2-4.1
Recommends: xdg-utils, libnotify-bin
Section: devel
Priority: optional
Homepage: https://github.com/Blandskron/KronCode
Description: Entorno de desarrollo con agentes y modelos locales
 KronCode abre una ventana nativa sobre un servidor local y guarda los
 datos y los modelos en la carpeta del usuario.
CONTROL

dpkg-deb --root-owner-group -Zxz --build "$root" "$output/kroncode_${version}_${arch}.deb"
