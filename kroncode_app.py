"""Punto de entrada de KronCode Desktop: `python kroncode_app.py`."""

import argparse
import os
import sys
import traceback
from http.client import HTTPConnection
from urllib.parse import urlsplit


class HeadlessCheckError(RuntimeError):
    """Una comprobación del modo --headless-check no se cumplió."""


def headless_check(username=None, require_password=None):
    """Recorrer arranque, disponibilidad, sesión y cierre sin abrir una ventana."""
    import psutil
    import webview  # noqa: F401 - el bundle Desktop debe incluir pywebview.

    from desktop.server import desktop_server
    from desktop.shell import RECOVERY_METHODS, SHELL_METHODS, DesktopApi, bridge_methods

    if bridge_methods(DesktopApi(locations={})) != SHELL_METHODS | RECOVERY_METHODS:
        raise HeadlessCheckError("La interfaz js_api no coincide con la lista permitida.")
    with desktop_server(username, require_password=require_password) as (server, session):
        address = urlsplit(server.origin)
        checks = (
            "/api/core/ping/", session.bootstrap_path().split("#", 1)[0],
            "/static/css/base.css", "/static/js/app.js", "/static/img/kroncode-icon.svg",
        )
        for path in checks:
            connection = HTTPConnection(address.hostname, address.port, timeout=5)
            try:
                connection.request("GET", path)
                status = connection.getresponse().status
            finally:
                connection.close()
            if status != 200:
                raise HeadlessCheckError(f"El servidor Desktop respondió {status} en {path}.")
    if psutil.Process().children(recursive=True):
        raise HeadlessCheckError("Quedaron procesos hijos después del cierre.")


def _failure_origin(error):
    """Describir tipo y ubicación del error sin su mensaje, que puede contener datos locales."""
    lines = []
    while error is not None:
        lines.append(f"  {type(error).__name__}")
        lines.extend(
            f"    {os.path.basename(frame.filename)}:{frame.lineno} {frame.name}"
            for frame in traceback.extract_tb(error.__traceback__)[-6:]
        )
        error = error.__cause__ or error.__context__
    return "\n".join(lines)


def _ensure_standard_streams():
    # El ejecutable sin consola de PyInstaller no tiene stdout ni stderr; Uvicorn y
    # el logging de Django escriben en ellos.
    for name in ("stdout", "stderr"):
        if getattr(sys, name) is None:
            setattr(sys, name, open(os.devnull, "w", encoding="utf-8"))


def main(argv=None):
    _ensure_standard_streams()
    parser = argparse.ArgumentParser(description="Abre KronCode Desktop en una ventana nativa.")
    parser.add_argument("--desktop-user", help="Perfil local que abrirá la ventana.")
    lock = parser.add_mutually_exclusive_group()
    lock.add_argument("--require-password", dest="require_password", action="store_true", default=None,
                      help="Pide la contraseña del perfil en cada arranque.")
    lock.add_argument("--no-password", dest="require_password", action="store_false", default=None,
                      help="Abre el perfil sin contraseña (no admite administradores).")
    parser.add_argument("--headless-check", action="store_true",
                        help="Verifica el arranque y el cierre sin interfaz gráfica (CI).")
    options = parser.parse_args(argv)

    if options.headless_check:
        from desktop.recovery import failure_message

        try:
            headless_check(options.desktop_user, options.require_password)
        except Exception as error:
            message = str(error) if isinstance(error, HeadlessCheckError) else failure_message(error)
            print(f"headless-check: FALLÓ · {message}\n{_failure_origin(error)}", file=sys.stderr)
            return 1
        print("headless-check: OK · arranque, ping, sesión Desktop y cierre sin procesos residuales")
        return 0

    from desktop.shell import DesktopShell

    return DesktopShell(username=options.desktop_user, require_password=options.require_password).run()


if __name__ == "__main__":
    raise SystemExit(main())
