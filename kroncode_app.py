"""Punto de entrada de KronCode Desktop: `python kroncode_app.py`."""

import argparse
import os
import shutil
import subprocess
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

    from apps.core.paths import is_frozen
    from desktop.server import desktop_server
    from desktop.shell import RECOVERY_METHODS, SHELL_METHODS, DesktopApi, bridge_methods

    if is_frozen() and sys.platform.startswith("linux"):
        import webview.platforms.gtk  # noqa: F401 - confirma que el sistema aporta WebKitGTK.

    if bridge_methods(DesktopApi(locations={})) != SHELL_METHODS | RECOVERY_METHODS:
        raise HeadlessCheckError("La interfaz js_api no coincide con la lista permitida.")
    with desktop_server(username, require_password=require_password) as (server, session):
        address = urlsplit(server.origin)
        checks = (
            "/api/core/ping/", session.bootstrap_path().split("#", 1)[0],
            "/static/css/kroncode.css", "/static/kds/index.css", "/static/js/app.js", "/static/img/kroncode-icon.svg",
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


def _announce_to_installer():
    """Crear el mutex con el que Inno Setup detecta que KronCode está abierto."""
    if os.name != "nt":
        return None
    import ctypes

    create = ctypes.WinDLL("kernel32", use_last_error=True).CreateMutexW
    create.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_wchar_p]
    create.restype = ctypes.c_void_p
    return create(None, False, "KronCodeDesktop")  # Windows lo libera al terminar el proceso.


def _report_missing_webview():
    """Explicar el requisito gráfico: sin motor web no hay ventana donde mostrarlo."""
    message = (
        "KronCode necesita WebKitGTK 4.1. Instala gir1.2-webkit2-4.1 (Debian, Ubuntu) o webkit2gtk4.1 (Fedora)."
        if sys.platform.startswith("linux") else "KronCode no encontró el motor web del sistema."
    )
    print(message, file=sys.stderr)
    notifier = shutil.which("notify-send")
    if notifier:
        subprocess.run([notifier, "KronCode", message], shell=False, check=False, timeout=10)


def _ensure_standard_streams():
    # El ejecutable sin consola de PyInstaller no tiene stdout ni stderr; Uvicorn y
    # el logging de Django escriben en ellos.
    for name in ("stdout", "stderr"):
        if getattr(sys, name) is None:
            setattr(sys, name, open(os.devnull, "w", encoding="utf-8"))


def main(argv=None):
    _ensure_standard_streams()
    arguments = sys.argv[1:] if argv is None else argv
    if arguments[:1] == ["--sandbox-probe"]:
        # El bundle no incluye `python`: el autotest del sandbox vuelve a lanzar este ejecutable.
        from apps.runtime.sandbox_probe import main as sandbox_probe

        sandbox_probe(arguments[1:])
        return 0
    if arguments[:1] == ["--process-guard"]:
        # Por lo mismo, el guardián que custodia cada árbol de procesos en Linux y macOS.
        from apps.runtime.posix_group import main as process_guard

        return process_guard(arguments[1:])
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

    from webview.errors import WebViewException

    from desktop.shell import DesktopShell

    _announce_to_installer()
    try:
        return DesktopShell(username=options.desktop_user, require_password=options.require_password).run()
    except WebViewException:
        _report_missing_webview()
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
