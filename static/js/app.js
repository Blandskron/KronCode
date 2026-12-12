/* ==========================================================================
   KronCode — Comportamiento compartido del shell
   Sidebar, diálogos, toasts, copiado, filtros y coloreado de diffs.
   Todo es progresivo: sin JS la app sigue navegable.
   ========================================================================== */
(function () {
  'use strict';

  var SIDEBAR_KEY = 'kroncode.sidebar';

  /* ---------------------------------------------------------------- Sidebar */
  var app = document.getElementById('app');

  function isCompact() {
    return window.matchMedia('(max-width: 60rem)').matches;
  }

  function setSidebar(state) {
    if (!app) return;
    app.dataset.sidebar = state;
    document.querySelectorAll('[data-sidebar-toggle]').forEach(function (b) {
      b.setAttribute('aria-expanded', String(state !== 'collapsed'));
    });
    if (!isCompact()) {
      try {
        localStorage.setItem(SIDEBAR_KEY, state);
      } catch (e) { /* sin persistencia */ }
    }
  }

  function toggleSidebar() {
    if (!app) return;
    if (isCompact()) {
      setSidebar(app.dataset.sidebar === 'open' ? 'closed' : 'open');
    } else {
      setSidebar(app.dataset.sidebar === 'collapsed' ? 'expanded' : 'collapsed');
    }
  }

  if (app) {
    var saved = 'expanded';
    try {
      var current = localStorage.getItem(SIDEBAR_KEY);
      saved = current === 'expanded' || current === 'collapsed'
        ? current : localStorage.getItem('blandskron.sidebar');
    } catch (e) { /* sin persistencia */ }
    app.dataset.sidebar = isCompact() ? 'closed' : (saved === 'collapsed' ? 'collapsed' : 'expanded');
  }

  /* ---------------------------------------------------------------- Diálogos */
  function openDialog(id, fill) {
    var dlg = document.getElementById(id);
    if (!dlg) return null;
    if (fill) fill(dlg);
    if (typeof dlg.showModal === 'function') {
      dlg.showModal();
    } else {
      dlg.setAttribute('open', '');
    }
    var focusable = dlg.querySelector('[data-autofocus]');
    if (focusable) setTimeout(function () { focusable.focus(); }, 30);
    return dlg;
  }

  function closeDialog(dlg) {
    if (!dlg) return;
    if (typeof dlg.close === 'function') dlg.close();
    else dlg.removeAttribute('open');
  }

  /* Confirmación genérica: cualquier form con data-confirm-* usa el diálogo. */
  function wireConfirm() {
    var dlg = document.getElementById('confirm-dialog');
    if (!dlg) return;
    var pending = null;

    document.addEventListener('submit', function (e) {
      var form = e.target;
      if (!form.matches('[data-confirm]') || form.dataset.confirmed === '1') return;
      e.preventDefault();
      pending = form;
      dlg.querySelector('[data-confirm-title]').textContent =
        form.dataset.confirmTitle || 'Confirmar acción';
      dlg.querySelector('[data-confirm-body]').textContent = form.dataset.confirm;
      var ok = dlg.querySelector('[data-confirm-ok]');
      ok.textContent = form.dataset.confirmOk || 'Confirmar';
      openDialog('confirm-dialog');
    });

    dlg.querySelector('[data-confirm-ok]').addEventListener('click', function () {
      closeDialog(dlg);
      if (pending) {
        pending.dataset.confirmed = '1';
        pending.submit();
        pending = null;
      }
    });
  }

  /* ----------------------------------------------------------------- Toasts */
  function toast(message, kind) {
    var host = document.getElementById('toasts');
    if (!host) return;
    var icons = {
      success: 'i-check-circle',
      error: 'i-alert',
      warning: 'i-alert',
      info: 'i-info'
    };
    var el = document.createElement('div');
    el.className = 'toast toast--' + (kind || 'info');
    el.setAttribute('role', 'status');
    el.innerHTML =
      '<svg class="icon" aria-hidden="true"><use href="#' +
      (icons[kind] || 'i-info') +
      '"></use></svg><div class="toast__text"></div>';
    el.querySelector('.toast__text').textContent = message;
    host.appendChild(el);
    setTimeout(function () {
      el.classList.add('is-leaving');
      setTimeout(function () { el.remove(); }, 220);
    }, 4200);
  }

  /* Los mensajes del framework de Django se auto-descartan igual. */
  function wireServerMessages() {
    document.querySelectorAll('#toasts .toast').forEach(function (el, i) {
      setTimeout(function () {
        el.classList.add('is-leaving');
        setTimeout(function () { el.remove(); }, 220);
      }, 5000 + i * 400);
    });
  }

  /* ---------------------------------------------------------------- Copiado */
  function copyText(text, btn) {
    var done = function () {
      if (!btn) return;
      var use = btn.querySelector('use');
      if (!use) return;
      var prev = use.getAttribute('href');
      use.setAttribute('href', '#i-check');
      btn.classList.add('is-copied');
      setTimeout(function () {
        use.setAttribute('href', prev);
        btn.classList.remove('is-copied');
      }, 1400);
    };

    if (navigator.clipboard && window.isSecureContext) {
      navigator.clipboard.writeText(text).then(done, function () {
        toast('No se pudo copiar al portapapeles.', 'error');
      });
      return;
    }
    // Contexto no seguro (http://): respaldo con textarea temporal.
    var ta = document.createElement('textarea');
    ta.value = text;
    ta.setAttribute('readonly', '');
    ta.style.position = 'fixed';
    ta.style.opacity = '0';
    document.body.appendChild(ta);
    ta.select();
    try {
      document.execCommand('copy');
      done();
    } catch (e) {
      toast('No se pudo copiar al portapapeles.', 'error');
    }
    ta.remove();
  }

  /* -------------------------------------------------------- Filtro de listas */
  function wireFilters() {
    document.querySelectorAll('[data-filter-target]').forEach(function (input) {
      var scope = document.querySelector(input.dataset.filterTarget);
      if (!scope) return;
      var emptyEl = input.dataset.filterEmpty
        ? document.querySelector(input.dataset.filterEmpty)
        : null;

      input.addEventListener('input', function () {
        var q = input.value.trim().toLowerCase();
        var shown = 0;
        scope.querySelectorAll('[data-filter-key]').forEach(function (row) {
          var hit = !q || row.dataset.filterKey.toLowerCase().indexOf(q) !== -1;
          row.hidden = !hit;
          if (hit) shown++;
        });
        if (emptyEl) emptyEl.hidden = shown !== 0;
      });
    });
  }

  /* ------------------------------------------------------ Coloreado de diffs */
  /* Los resultados de herramientas son texto libre: solo se colorea lo que de
     verdad es un diff unificado, para no romper el ajuste de línea del resto. */
  function looksLikeDiff(text) {
    return /^@@ .*@@/m.test(text) && /^--- /m.test(text) && /^\+\+\+ /m.test(text);
  }

  function paintDiffs(root) {
    (root || document).querySelectorAll('[data-diff]').forEach(function (el) {
      if (el.dataset.diffPainted === '1') return;
      el.dataset.diffPainted = '1';
      if (!looksLikeDiff(el.textContent)) return;
      var frag = document.createDocumentFragment();
      el.textContent.split('\n').forEach(function (line, i, all) {
        var span = document.createElement('span');
        if (line.startsWith('+++') || line.startsWith('---')) span.className = 'diff__meta';
        else if (line.startsWith('@@')) span.className = 'diff__hunk';
        else if (line.startsWith('+')) span.className = 'diff__add';
        else if (line.startsWith('-')) span.className = 'diff__del';
        else span.className = 'diff__ctx';
        span.textContent = line + (i < all.length - 1 ? '\n' : '');
        frag.appendChild(span);
      });
      el.textContent = '';
      el.appendChild(frag);
      el.classList.add('diff');
    });
  }

  /* ------------------------------------------------- Fechas relativas reales */
  function relativeTime(iso) {
    var then = new Date(iso).getTime();
    if (isNaN(then)) return null;
    var diff = Math.round((then - Date.now()) / 1000);
    var abs = Math.abs(diff);
    var units = [
      ['second', 60],
      ['minute', 60],
      ['hour', 24],
      ['day', 7],
      ['week', 4.35],
      ['month', 12],
      ['year', Infinity]
    ];
    var value = diff;
    for (var i = 0; i < units.length; i++) {
      if (Math.abs(value) < units[i][1] || units[i][1] === Infinity) {
        try {
          return new Intl.RelativeTimeFormat('es', { numeric: 'auto' }).format(
            Math.round(value),
            units[i][0]
          );
        } catch (e) {
          return null;
        }
      }
      value = value / units[i][1];
    }
    return null;
  }

  function wireRelativeTimes() {
    document.querySelectorAll('[data-relative]').forEach(function (el) {
      var label = relativeTime(el.dataset.relative);
      if (label) {
        el.title = el.textContent.trim();
        el.textContent = label;
      }
    });
  }

  /* -------------------------------------------------- Salud del sistema real */
  function wireHealthPanels() {
    document.querySelectorAll('[data-health-url]').forEach(function (panel) {
      var url = panel.dataset.healthUrl;

      var render = function (data, error) {
        var set = function (key, value, cls) {
          var el = panel.querySelector('[data-health="' + key + '"]');
          if (!el) return;
          el.textContent = value;
          if (cls) el.className = cls;
        };
        if (error) {
          set('status', 'Sin respuesta');
          var dot = panel.querySelector('[data-health-dot]');
          if (dot) dot.style.color = 'var(--danger)';
          return;
        }
        var dotEl = panel.querySelector('[data-health-dot]');
        if (dotEl) {
          dotEl.style.color =
            data.status === 'ok' ? 'var(--success)' : 'var(--danger)';
        }
        set('status', data.status === 'ok' ? 'Operativo' : String(data.status));
        set('service', data.service || '—');
        if (data.inference) {
          var engine = data.inference;
          set('model', engine.model || '—');
          set('model-status', engine.status !== 'ok'
            ? engine.detail || 'No disponible'
            : engine.is_local ? 'Disponible en ' + engine.provider : 'Configurado en ' + engine.provider + ' (remoto)');
          set('model-memory', engine.memory_mb ? engine.memory_mb + ' MB' : '—');
        }
        if (data.metrics) {
          var cpu = data.metrics.cpu_percent;
          var ram = data.metrics.ram_percent;
          set('cpu', cpu != null ? cpu.toFixed(0) + '%' : '—');
          set('ram', ram != null ? ram.toFixed(0) + '%' : '—');
          panel.querySelectorAll('[data-health-meter]').forEach(function (m) {
            var v = m.dataset.healthMeter === 'cpu' ? cpu : ram;
            if (v == null) return;
            m.style.width = Math.min(100, Math.max(0, v)) + '%';
            m.className =
              'meter__fill' +
              (v >= 90 ? ' meter__fill--danger' : v >= 70 ? ' meter__fill--warning' : '');
          });
        }
      };

      var load = function () {
        fetch(url, { headers: { Accept: 'application/json' } })
          .then(function (r) {
            if (!r.ok) throw new Error(r.status);
            return r.json();
          })
          .then(function (d) { render(d, null); })
          .catch(function () { render(null, true); });
      };

      load();
      var timer = setInterval(load, 15000);
      window.addEventListener('beforeunload', function () { clearInterval(timer); });
    });
  }

  /* ------------------------------------------------------------- Delegación */
  document.addEventListener('click', function (e) {
    var t = e.target;

    var toggle = t.closest('[data-sidebar-toggle]');
    if (toggle) {
      e.preventDefault();
      toggleSidebar();
      return;
    }

    if (t.closest('[data-sidebar-scrim]')) {
      setSidebar('closed');
      return;
    }

    var opener = t.closest('[data-dialog-open]');
    if (opener) {
      e.preventDefault();
      openDialog(opener.dataset.dialogOpen);
      return;
    }

    var closer = t.closest('[data-dialog-close]');
    if (closer) {
      e.preventDefault();
      closeDialog(closer.closest('dialog'));
      return;
    }

    var copyBtn = t.closest('[data-copy]');
    if (copyBtn) {
      e.preventDefault();
      var src = copyBtn.dataset.copy;
      var text = '';
      if (src === 'closest-pre') {
        var pre = copyBtn.closest('.code-block, .output-wrap');
        var code = pre ? pre.querySelector('pre, code') : null;
        text = code ? code.textContent : '';
      } else if (src.charAt(0) === '#') {
        var el = document.querySelector(src);
        text = el ? el.textContent : '';
      } else {
        text = src;
      }
      if (text) copyText(text, copyBtn);
    }
  });

  // Clic sobre el backdrop de un <dialog> lo cierra.
  document.addEventListener('mousedown', function (e) {
    if (e.target.tagName === 'DIALOG') closeDialog(e.target);
  });

  window.addEventListener('resize', function () {
    if (!app) return;
    if (isCompact() && app.dataset.sidebar === 'expanded') app.dataset.sidebar = 'closed';
    if (!isCompact() && app.dataset.sidebar === 'closed') app.dataset.sidebar = 'expanded';
  });

  /* ---------------------------------------------------- Puente de escritorio */
  /* Dentro de KronCode Desktop, pywebview publica window.pywebview.api. En el
     navegador el botón sigue oculto y la ruta se escribe a mano. */
  function folderName(path) {
    var parts = path.replace(/[\\/]+$/, '').split(/[\\/]/);
    return parts[parts.length - 1] || '';
  }

  function wireNativeFolderPicker() {
    var buttons = document.querySelectorAll('[data-native-folder]');
    if (!buttons.length) return;
    var wired = false;

    function enable() {
      var api = window.pywebview && window.pywebview.api;
      if (wired || !api || typeof api.select_workspace_folder !== 'function') return;
      wired = true;
      buttons.forEach(function (button) {
        button.hidden = false;
        button.addEventListener('click', function () {
          var target = document.getElementById(button.dataset.nativeFolder);
          var nameField = document.getElementById(button.dataset.nativeFolderName);
          button.disabled = true;
          api.select_workspace_folder().then(function (path) {
            if (!path || !target) return;
            target.value = path;
            if (nameField && !nameField.value.trim()) {
              var name = folderName(path);
              nameField.value = nameField.maxLength > 0 ? name.slice(0, nameField.maxLength) : name;
            }
            target.focus();
          }).catch(function () {
            toast('No se pudo abrir el selector de carpetas.', 'error');
          }).then(function () {
            button.disabled = false;
          });
        });
      });
    }

    enable();
    window.addEventListener('pywebviewready', enable);
  }

  document.addEventListener('DOMContentLoaded', function () {
    document.querySelectorAll('[data-reopen-dialog]').forEach(function (dialog) {
      if (typeof dialog.showModal !== 'function') return;
      dialog.close();
      openDialog(dialog.id);
    });
    wireConfirm();
    wireServerMessages();
    wireFilters();
    wireRelativeTimes();
    wireHealthPanels();
    wireNativeFolderPicker();
    paintDiffs();
  });

  window.KronCode = Object.assign(window.KronCode || {}, {
    toast: toast,
    copyText: copyText,
    openDialog: openDialog,
    closeDialog: closeDialog,
    paintDiffs: paintDiffs,
    relativeTime: relativeTime
  });
  window.Blandskron = window.KronCode;
})();
