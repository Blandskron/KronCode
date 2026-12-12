"""Abrir la ventana nativa real con una instalación temporal y cerrarla como lo haría la X.

Recorre dos arranques: uno sano (sesión Desktop, puente `js_api` y selector de
carpeta) y otro con la base SQLite dañada (pantalla de recuperación y
restauración del respaldo). Requiere un escritorio gráfico (WebView2, WebKitGTK
o WKWebView); en CI Linux se ejecuta con `xvfb-run python tests/smoke/desktop_window.py`.
"""

import os
import secrets
import sqlite3
import subprocess
import sys
import time
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Thread


ROOT = Path(__file__).resolve().parents[2]
_TIMEOUT = 60


def _wait(predicate, message):
    deadline = time.monotonic() + _TIMEOUT
    while time.monotonic() < deadline:
        try:
            value = predicate()
        except Exception:
            value = None
        if value:
            return value
        time.sleep(0.2)
    raise AssertionError(message)


def _healthy(window, report):
    _wait(lambda: (window.get_current_url() or "").endswith("/accounts/profile/"),
          "La ventana no completó la sesión Desktop.")
    report["authenticated"] = True
    bridge = _wait(lambda: window.evaluate_js(
        "window.pywebview && window.pywebview.api ? Object.keys(window.pywebview.api).sort().join(',') : ''"
    ), "La ventana no recibió el puente js_api.")
    report["bridge"] = set(bridge.split(","))
    origin = window.get_current_url().rsplit("/accounts/", 1)[0]
    window.load_url(origin + "/projects/")
    report["picker_visible"] = _wait(lambda: window.evaluate_js(
        "(function(){var b=document.querySelector('[data-native-folder]');"
        "return b && !b.hidden && getComputedStyle(b).display !== 'none' ? 'visible' : '';})()"
    ), "El botón «Examinar carpeta…» no apareció.") == "visible"
    # El motor embebido debe entender las capas CSS, resolver los tokens y cargar Inter.
    report["design_system"] = _wait(lambda: window.evaluate_js(
        "(function(){var s=getComputedStyle(document.body);"
        "var font=Array.from(document.fonts).some(function(f){"
        "return f.family.indexOf('Inter Variable')>=0&&f.status==='loaded';});"
        "var side=getComputedStyle(document.getElementById('app')).display==='grid';"
        "return font&&side&&s.backgroundColor===(document.documentElement.dataset.theme==='dark'"
        "?'rgb(13, 13, 13)':'rgb(255, 255, 255)')?'ok':'';})()"
    ), "La interfaz no aplicó el Kron Design System.")
    window.evaluate_js(
        "window.__kronProbe = '';"
        "window.pywebview.api.reveal_path('../etc').then(function (r) { window.__kronProbe = String(r); });"
    )
    report["path_argument"] = _wait(lambda: window.evaluate_js("window.__kronProbe"), "reveal_path no respondió.")


def _recovery(window, report):
    report["message"] = _wait(lambda: window.evaluate_js(
        "document.title.indexOf('Recuperación') >= 0 && document.getElementById('message').textContent"
        " !== 'Cargando el diagnóstico…' ? document.getElementById('message').textContent : ''"
    ), "La pantalla de recuperación no apareció.")
    _wait(lambda: window.evaluate_js("!document.getElementById('restore-section').hidden"),
          "La restauración no se ofreció.")
    window.evaluate_js("document.getElementById('restore').click()")
    outcome = _wait(lambda: window.evaluate_js(
        "(function(){var s=document.getElementById('status');"
        "return s.className ? s.className + ':' + s.textContent : '';})()"
    ), "La restauración no respondió.")
    report["restore"] = outcome


def _launch(scenario):
    from desktop.shell import DesktopShell

    shell = DesktopShell()
    report = {}
    original = shell._serve

    def drive():
        try:
            scenario(shell.window, report)
        except Exception as error:
            report["error"] = str(error)
        finally:
            shell.window.destroy()

    def serve_and_drive():
        Thread(target=drive, daemon=True).start()
        original()

    shell._boot = Thread(target=serve_and_drive, name="kroncode-desktop-boot", daemon=True)
    started = time.monotonic()
    code = shell.run()
    report["elapsed"] = round(time.monotonic() - started, 1)
    print(f"{scenario.__name__.strip('_')}: exit={code} {report}")
    assert "error" not in report, report
    return code, report


def main():
    with TemporaryDirectory(ignore_cleanup_errors=True) as directory:
        root = Path(directory)
        os.environ["KRONCODE_DATA_DIR"] = directory
        os.environ["DJANGO_SECRET_KEY"] = secrets.token_urlsafe(48)
        os.environ.pop("DJANGO_SETTINGS_MODULE", None)
        sys.path.insert(0, str(ROOT))

        from apps.core.paths import local_config_path
        from desktop import APP_VERSION
        from desktop.config import DesktopState

        # Escenario de recuperación: base dañada con un respaldo automático válido.
        config = local_config_path()
        config.mkdir(parents=True)
        DesktopState(APP_VERSION, "configured").save(config)
        with closing(sqlite3.connect(root / "kroncode.sqlite3.bak-0.2.0")) as backup:
            backup.execute("CREATE TABLE notas (texto TEXT)")
            backup.commit()
        (root / "kroncode.sqlite3").write_bytes(b"no es una base SQLite" * 64)
        code, report = _launch(_recovery)
        assert code == 1 and "migración de SQLite falló" in report["message"], report
        assert report["restore"].startswith("ok:Respaldo restaurado"), report
        assert list(root.glob("kroncode.sqlite3.damaged-*")), "La base dañada no se conservó."

    # pywebview inicia su bucle una sola vez por proceso: el arranque sano va en otro.
    completed = subprocess.run([sys.executable, __file__, "--healthy"], shell=False, timeout=180)
    return completed.returncode


def healthy():
    with TemporaryDirectory(ignore_cleanup_errors=True) as directory:
        os.environ["KRONCODE_DATA_DIR"] = directory
        os.environ["DJANGO_SECRET_KEY"] = secrets.token_urlsafe(48)
        os.environ.pop("DJANGO_SETTINGS_MODULE", None)
        sys.path.insert(0, str(ROOT))

        import psutil

        from apps.core.paths import local_config_path
        from desktop.lock import instance_lock
        from desktop.shell import RECOVERY_METHODS, SHELL_METHODS

        code, report = _launch(_healthy)
        assert code == 0 and report["authenticated"] and report["picker_visible"], report
        assert report["bridge"] == SHELL_METHODS | RECOVERY_METHODS, report
        assert report["path_argument"] == "false", report
        log = (Path(directory) / "logs" / "launcher.log").read_text(encoding="utf-8")
        assert "Servidor Desktop detenido." in log and "liberó la instalación" in log, log
        with instance_lock(local_config_path() / "launcher.lock"):
            pass
        # Sólo permanecen los procesos del runtime WebView, que terminan con este proceso.
        leftovers = [
            child for child in psutil.Process().children(recursive=True)
            if child.is_running() and not any(
                engine in child.name().lower() for engine in ("webview", "webkit")
            )
        ]
        assert not leftovers, leftovers
        print(log)
    return 0


if __name__ == "__main__":
    raise SystemExit(healthy() if "--healthy" in sys.argv else main())
