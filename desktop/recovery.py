"""Diagnóstico y recuperación cuando KronCode Desktop no logra arrancar su backend."""

import re
import sqlite3
import time
from dataclasses import dataclass, replace
from pathlib import Path

from django.core.exceptions import ImproperlyConfigured

from apps.audit.utils import redact_secrets
from apps.core.db import copy_legacy_database, verify_sqlite_backup
from desktop.config import DesktopState
from desktop.lock import InstanceActive, instance_lock


GENERIC_FAILURE = "KronCode no pudo iniciar su servidor local. Revisa el registro para ver el detalle."
_BACKUP_PREFIX = "kroncode.sqlite3.bak-"
_BACKUP_VERSION = re.compile(r"[0-9][A-Za-z0-9.-]{0,63}|pre-desktop")
_SIDECARS = ("", "-wal", "-shm", "-journal")
_LOG_BYTES = 64 * 1024
_LOG_LINES = 200


def failure_message(error):
    """Elegir un texto apto para la pantalla sin reenviar mensajes internos."""
    from desktop.launcher import BootstrapError

    if isinstance(error, (BootstrapError, InstanceActive)):
        return str(error)
    try:
        from apps.accounts.desktop_auth import DesktopProfileError
    except Exception:
        DesktopProfileError = ()
    if DesktopProfileError and isinstance(error, DesktopProfileError):
        return str(error)
    return GENERIC_FAILURE


def _plain_file(path):
    return not path.is_symlink() and not path.is_junction() and path.is_file()


@dataclass(frozen=True)
class Backup:
    identifier: str
    path: Path
    modified: float

    @property
    def version(self):
        return None if self.identifier == "pre-desktop" else self.identifier


class RecoveryActions:
    """Operaciones locales disponibles mientras el backend está detenido.

    Ninguna acepta rutas del WebView: los respaldos se eligen por su
    identificador dentro de la lista que este objeto enumeró.
    """

    def __init__(self, *, message, database, logs, config_dir, instance_running=False):
        self.message = message
        self._database = database
        self._logs = logs
        self._config_dir = config_dir
        self._instance_running = instance_running

    def backups(self):
        found = []
        directory = self._database.parent
        try:
            candidates = list(directory.glob(_BACKUP_PREFIX + "*"))
        except OSError:
            return []
        for path in candidates:
            identifier = path.name.removeprefix(_BACKUP_PREFIX)
            if not _BACKUP_VERSION.fullmatch(identifier) or not _plain_file(path):
                continue
            try:
                found.append(Backup(identifier, path, path.stat().st_mtime))
            except OSError:
                continue
        return sorted(found, key=lambda backup: backup.modified, reverse=True)

    def details(self):
        backups = [
            {"id": backup.identifier, "modified": time.strftime("%Y-%m-%d %H:%M", time.localtime(backup.modified))}
            for backup in self.backups()
        ]
        return {
            "message": self.message,
            "backups": [] if self._instance_running else backups,
            "can_restore": not self._instance_running and bool(backups),
        }

    def log_tail(self):
        path = self._logs / "launcher.log"
        if not _plain_file(path):
            return "Todavía no hay registros del launcher."
        try:
            with path.open("rb") as file:
                size = file.seek(0, 2)
                file.seek(max(0, size - _LOG_BYTES))
                content = file.read().decode("utf-8", errors="replace")
        except OSError:
            return "No se pudo leer el registro del launcher."
        lines = content.splitlines()
        if size > _LOG_BYTES:
            lines = lines[1:]
        return redact_secrets("\n".join(lines[-_LOG_LINES:]))

    def _quarantine(self):
        stamp = time.strftime("%Y%m%d-%H%M%S")
        moved = []
        for suffix in _SIDECARS:
            source = self._database.with_name(self._database.name + suffix)
            if not (source.exists() or source.is_symlink()):
                continue
            if source.is_symlink() or source.is_junction() or not source.is_file():
                raise OSError("La base actual no es un archivo regular.")
            target = self._database.with_name(f"{self._database.name}.damaged-{stamp}{suffix}")
            if target.exists():
                raise OSError("Ya existe una copia apartada con la misma marca de tiempo.")
            source.rename(target)
            moved.append((target, source))
        return moved

    def restore(self, identifier):
        if self._instance_running:
            return {"ok": False, "message": "Cierra la otra instancia de KronCode antes de restaurar."}
        backup = next((item for item in self.backups() if item.identifier == identifier), None)
        if backup is None:
            return {"ok": False, "message": "El respaldo seleccionado ya no está disponible."}
        try:
            with instance_lock(self._config_dir / "launcher.lock"):
                state = DesktopState.load(self._config_dir)
                verify_sqlite_backup(backup.path)
                moved = self._quarantine()
                try:
                    if not copy_legacy_database(backup.path, self._database, verify=True):
                        raise OSError("No se pudo publicar la base restaurada.")
                except Exception:
                    for target, source in reversed(moved):
                        if not source.exists():
                            target.rename(source)
                    raise
                # El próximo arranque vuelve a respaldar y migrar desde la versión restaurada.
                replace(state, version=backup.version).save(self._config_dir)
        except InstanceActive:
            return {"ok": False, "message": "Otra instancia de KronCode está usando la instalación."}
        except ImproperlyConfigured:
            return {"ok": False, "message": "La configuración de escritorio no es válida; no se restauró la base."}
        except (OSError, sqlite3.Error):
            return {"ok": False, "message": "No se pudo restaurar el respaldo. La base actual no se eliminó."}
        return {
            "ok": True,
            "message": "Respaldo restaurado. La base anterior quedó apartada junto a la original. Reintenta el inicio.",
        }


# Estas pantallas se muestran sin servidor, así que no pueden cargar static/kds/.
# Copian los valores del KDS; tests/design_system comprueba que sigan coincidiendo.
SPLASH_HTML = """<!DOCTYPE html>
<html lang="es"><head><meta charset="utf-8"><title>KronCode</title>
<style>
:root{color-scheme:light dark;--bg:#ffffff;--fg:#171717;--muted:#525252}
@media (prefers-color-scheme:dark){:root{--bg:#0d0d0d;--fg:#f5f5f5;--muted:#a3a3a3}}
html,body{height:100%;margin:0;background:var(--bg);color:var(--fg);font:14px/1.5 Inter,system-ui,sans-serif}
main{height:100%;display:grid;place-content:center;text-align:center;gap:.25rem}
h1{font-size:20px;font-weight:600;letter-spacing:-.01em;margin:0}p{margin:0;color:var(--muted)}
</style></head>
<body><main role="status"><h1>KronCode</h1><p>Iniciando el entorno local…</p></main></body></html>
"""


RECOVERY_HTML = """<!DOCTYPE html>
<html lang="es"><head><meta charset="utf-8"><title>KronCode · Recuperación</title>
<style>
:root{color-scheme:light dark;--bg:#ffffff;--surface:#ffffff;--code:#fafafa;--fg:#171717;--muted:#525252;--border:#d4d4d4;
--control:#8a8a8a;--action:#171717;--on-action:#ffffff;--focus:#a9532c;--danger:#b91c1c;--ok:#15803d}
@media (prefers-color-scheme:dark){:root{--bg:#0d0d0d;--surface:#141414;--code:#141414;--fg:#f5f5f5;--muted:#a3a3a3;--border:#3d3d3d;
--control:#737373;--action:#f5f5f5;--on-action:#0d0d0d;--focus:#d98259;--danger:#f87171;--ok:#4ade80}}
*{box-sizing:border-box}
html,body{margin:0;background:var(--bg);color:var(--fg);font:14px/1.5 Inter,system-ui,sans-serif}
main{max-width:720px;margin:0 auto;padding:40px 24px}
h1{font-size:24px;font-weight:600;letter-spacing:-.02em;margin:0 0 8px}h2{font-size:16px;font-weight:600;margin:32px 0 8px}
.lead{color:var(--muted);margin:0 0 16px}
.error{border:1px solid var(--border);border-left:3px solid var(--danger);border-radius:8px;padding:12px 16px}
.actions{display:flex;flex-wrap:wrap;align-items:center;gap:8px;margin-top:16px}
button,select{font:inherit;font-weight:500;min-height:36px;border:1px solid var(--border);border-radius:8px;padding:0 12px;
background:var(--surface);color:var(--fg)}
select{border-color:var(--control);font-weight:400}
button{cursor:pointer}button.primary{background:var(--action);border-color:var(--action);color:var(--on-action)}
button:disabled{opacity:.55;cursor:default}
button:focus-visible,select:focus-visible,pre:focus-visible{outline:2px solid var(--focus);outline-offset:2px}
pre{max-height:352px;overflow:auto;padding:12px;border:1px solid var(--border);border-radius:8px;
background:var(--code);font:12px/1.5 "JetBrains Mono",ui-monospace,monospace;white-space:pre-wrap;word-break:break-word}
#status{min-height:21px;margin-top:12px}#status.ok{color:var(--ok)}#status.fail{color:var(--danger)}
</style></head>
<body><main>
<h1>KronCode no pudo iniciar</h1>
<p class="lead">El servidor local se detuvo antes de abrir el entorno. Tus archivos y modelos no se modificaron.</p>
<p class="error" id="message" role="alert">Cargando el diagnóstico…</p>
<div class="actions">
  <button type="button" class="primary" id="retry">Reintentar inicio</button>
  <button type="button" id="show-log" aria-controls="log" aria-expanded="false">Ver registro de errores</button>
  <button type="button" id="open-logs">Abrir carpeta de registros</button>
</div>
<section id="restore-section" hidden>
  <h2>Restaurar respaldo automático de la base de datos</h2>
  <p class="lead">La base actual se aparta con otro nombre; no se elimina.</p>
  <div class="actions">
    <label for="backup">Respaldo</label>
    <select id="backup"></select>
    <button type="button" id="restore">Restaurar respaldo</button>
  </div>
</section>
<p id="status" role="status"></p>
<pre id="log" hidden tabindex="0"></pre>
</main>
<script>
(function () {
  'use strict';
  var status = document.getElementById('status');
  function say(text, kind) { status.textContent = text; status.className = kind || ''; }
  function api() { return window.pywebview && window.pywebview.api; }
  function fail() { say('La acción no está disponible.', 'fail'); }
  function load() {
    api().recovery_details().then(function (details) {
      document.getElementById('message').textContent = details.message;
      var select = document.getElementById('backup');
      select.textContent = '';
      details.backups.forEach(function (backup) {
        var option = document.createElement('option');
        option.value = backup.id;
        option.textContent = 'Versión ' + backup.id + ' · ' + backup.modified;
        select.appendChild(option);
      });
      document.getElementById('restore-section').hidden = !details.can_restore;
    }).catch(fail);
  }
  function start() {
    document.getElementById('retry').addEventListener('click', function (event) {
      event.target.disabled = true;
      say('Reiniciando KronCode…');
      api().restart().then(function (ok) {
        if (!ok) { event.target.disabled = false; fail(); }
      }).catch(fail);
    });
    document.getElementById('show-log').addEventListener('click', function (event) {
      var log = document.getElementById('log');
      if (!log.hidden) { log.hidden = true; event.target.setAttribute('aria-expanded', 'false'); return; }
      api().read_log().then(function (text) {
        log.textContent = text;
        log.hidden = false;
        event.target.setAttribute('aria-expanded', 'true');
        log.scrollTop = log.scrollHeight;
      }).catch(fail);
    });
    document.getElementById('open-logs').addEventListener('click', function () {
      api().reveal_path('logs').then(function (ok) { if (!ok) fail(); }).catch(fail);
    });
    document.getElementById('restore').addEventListener('click', function (event) {
      var choice = document.getElementById('backup').value;
      if (!choice) return;
      event.target.disabled = true;
      api().restore_backup(choice).then(function (result) {
        say(result.message, result.ok ? 'ok' : 'fail');
        load();
      }).catch(fail).then(function () { event.target.disabled = false; });
    });
    load();
  }
  if (api()) start(); else window.addEventListener('pywebviewready', start, { once: true });
})();
</script>
</body></html>
"""
