/*
 * KronCode — comportamiento compartido: barra lateral, diálogos, avisos,
 * formularios, atajos, copiado, filtros, diferencias y estado del sistema.
 * Es progresivo: sin JavaScript la navegación y los formularios funcionan.
 */
(function () {
  'use strict';

  var SIDEBAR_KEY = 'kroncode.sidebar';

  /* ---------------------------------------------------------------- Iconos */
  /* Único punto que crea iconos desde JavaScript; el sprite ya está en la página. */
  function icon(name, size) {
    var svg = document.createElementNS('http://www.w3.org/2000/svg', 'svg');
    var use = document.createElementNS('http://www.w3.org/2000/svg', 'use');
    svg.setAttribute('class', 'icon' + (size ? ' icon--' + size : ''));
    svg.setAttribute('aria-hidden', 'true');
    use.setAttribute('href', '#i-' + name);
    svg.appendChild(use);
    return svg;
  }

  /* Anuncio breve para lectores de pantalla. */
  function announce(message) {
    var live = document.getElementById('live');
    if (!live) return;
    live.textContent = '';
    setTimeout(function () { live.textContent = message; }, 50);
  }

  /* --------------------------------------------------------- Barra lateral */
  var app = document.getElementById('app');
  var main = document.getElementById('main');

  function isCompact() {
    return window.matchMedia('(max-width: 960px)').matches;
  }

  function setSidebar(state) {
    if (!app) return;
    app.dataset.sidebar = state;
    document.querySelectorAll('[data-sidebar-toggle][aria-expanded]').forEach(function (button) {
      button.setAttribute('aria-expanded', String(state === 'expanded' || state === 'open'));
    });
    // Con el cajón abierto, el resto de la página queda fuera del foco.
    if (main) main.inert = state === 'open';
  }

  function focusToggle() {
    var button = main && main.querySelector('[data-sidebar-toggle]');
    if (button) button.focus();
  }

  function closeDrawer() {
    setSidebar('closed');
    focusToggle();
  }

  function toggleSidebar() {
    if (!app) return;
    if (isCompact()) {
      if (app.dataset.sidebar === 'open') {
        closeDrawer();
      } else {
        setSidebar('open');
        document.querySelector('#sidebar [data-sidebar-toggle]').focus();
      }
      return;
    }
    var state = app.dataset.sidebar === 'collapsed' ? 'expanded' : 'collapsed';
    var focusInside = document.getElementById('sidebar').contains(document.activeElement);
    setSidebar(state);
    if (state === 'collapsed' && focusInside) focusToggle();
    if ('sidebarTransient' in app.dataset) return;
    try {
      localStorage.setItem(SIDEBAR_KEY, state);
    } catch (e) { /* sin persistencia */ }
  }

  /* Las pantallas con `data-sidebar-transient` empiezan contraídas y no cambian lo guardado. */
  function savedSidebar() {
    if ('sidebarTransient' in app.dataset) return 'collapsed';
    var saved = null;
    try {
      var current = localStorage.getItem(SIDEBAR_KEY);
      saved = current === 'expanded' || current === 'collapsed'
        ? current : localStorage.getItem('blandskron.sidebar');
    } catch (e) { /* sin persistencia */ }
    return saved === 'collapsed' ? 'collapsed' : 'expanded';
  }

  if (app) setSidebar(isCompact() ? 'closed' : savedSidebar());

  /* ---------------------------------------------------------------- Diálogos */
  function openDialog(id) {
    var dlg = document.getElementById(id);
    if (!dlg || dlg.open) return null;
    dlg.showModal();
    var target = dlg.querySelector('[data-autofocus]');
    if (target) target.focus();
    return dlg;
  }

  function closeDialog(dlg) {
    if (dlg) dlg.close();
  }

  /* ------------------------------------------------------------- Formularios */
  /* `data-confirm` pide confirmación; `data-busy` muestra el envío en curso.
     Todo formulario POST queda protegido contra el doble envío. */
  var labels = new Map();

  function markBusy(form) {
    form.dataset.submitting = '1';
    form.setAttribute('aria-busy', 'true');
    var button = form.querySelector('button[type="submit"]');
    if (!button || form.dataset.busy === undefined) return;
    labels.set(button, Array.from(button.childNodes));
    button.setAttribute('aria-busy', 'true');
    if (form.dataset.busy) {
      button.textContent = form.dataset.busy;
      announce(form.dataset.busy);
    }
  }

  function clearBusy() {
    document.querySelectorAll('form[data-submitting]').forEach(function (form) {
      delete form.dataset.submitting;
      form.removeAttribute('aria-busy');
      var button = form.querySelector('button[type="submit"][aria-busy]');
      if (!button) return;
      button.removeAttribute('aria-busy');
      button.replaceChildren.apply(button, labels.get(button) || []);
      labels.delete(button);
    });
  }

  function wireForms() {
    var dlg = document.getElementById('confirm-dialog');
    var pending = null;

    document.addEventListener('submit', function (e) {
      var form = e.target;
      if (e.defaultPrevented || form.method !== 'post') return;
      if (form.dataset.submitting) {
        e.preventDefault();
        return;
      }
      if (dlg && form.dataset.confirm && form.dataset.confirmed !== '1') {
        e.preventDefault();
        pending = form;
        dlg.querySelector('#confirm-dialog-title').textContent = form.dataset.confirmTitle || 'Confirmar acción';
        dlg.querySelector('[data-confirm-body]').textContent = form.dataset.confirm;
        var ok = dlg.querySelector('[data-confirm-ok]');
        ok.textContent = form.dataset.confirmOk || 'Confirmar';
        ok.className = 'btn btn--' + (form.dataset.confirmTone === 'primary' ? 'primary' : 'danger');
        openDialog('confirm-dialog');
        return;
      }
      delete form.dataset.confirmed;
      markBusy(form);
    });

    if (!dlg) return;
    dlg.querySelector('[data-confirm-ok]').addEventListener('click', function () {
      var form = pending;
      closeDialog(dlg);
      if (!form) return;
      form.dataset.confirmed = '1';
      form.requestSubmit();
    });
  }

  // Al volver con el botón Atrás el navegador restaura la página tal como quedó.
  window.addEventListener('pageshow', function (e) { if (e.persisted) clearBusy(); });

  /* ----------------------------------------------------------------- Avisos */
  var TOAST_ICONS = { success: 'circle-check', error: 'circle-alert', warning: 'triangle-alert', info: 'info' };

  function dismiss(el) {
    el.classList.add('is-leaving');
    setTimeout(function () { el.remove(); }, 220);
  }

  /* Los errores y las advertencias esperan a que la persona los cierre. El resto
     se va solo, salvo que tenga el puntero o el foco encima. */
  function scheduleToast(el) {
    if (el.dataset.toast === 'error' || el.dataset.toast === 'warning') return;
    var timer = null;
    var start = function () {
      clearTimeout(timer);
      timer = setTimeout(function () { dismiss(el); }, 6000);
    };
    var hold = function () { clearTimeout(timer); };
    el.addEventListener('mouseenter', hold);
    el.addEventListener('focusin', hold);
    el.addEventListener('mouseleave', start);
    el.addEventListener('focusout', start);
    start();
  }

  function toast(message, kind) {
    var host = document.getElementById('toasts');
    var template = document.getElementById('toast-template');
    if (!host || !template) return;
    var tone = TOAST_ICONS[kind] ? kind : 'info';
    var el = template.content.firstElementChild.cloneNode(true);
    el.className = 'toast toast--' + tone;
    el.dataset.toast = tone;
    el.setAttribute('role', tone === 'error' ? 'alert' : 'status');
    el.querySelector('.icon').replaceWith(icon(TOAST_ICONS[tone]));
    el.querySelector('.toast__text').textContent = message;
    host.appendChild(el);
    scheduleToast(el);
  }

  /* ---------------------------------------------------------------- Copiado */
  function copyText(text, btn) {
    var done = function () {
      announce('Copiado');
      var use = btn && btn.querySelector('use');
      if (!use || btn.dataset.copied) return;
      var previous = use.getAttribute('href');
      use.setAttribute('href', '#i-check');
      btn.dataset.copied = '1';
      setTimeout(function () {
        use.setAttribute('href', previous);
        delete btn.dataset.copied;
      }, 1400);
    };
    var failed = function () { toast('No se pudo copiar al portapapeles.', 'error'); };

    if (navigator.clipboard && window.isSecureContext) {
      navigator.clipboard.writeText(text).then(done, failed);
      return;
    }
    // Contexto no seguro (http://): respaldo con textarea temporal.
    var ta = document.createElement('textarea');
    ta.value = text;
    ta.className = 'sr-only';
    ta.setAttribute('readonly', '');
    document.body.appendChild(ta);
    ta.select();
    var copied = false;
    try {
      copied = document.execCommand('copy');
    } catch (e) { /* se informa abajo */ }
    ta.remove();
    if (btn) btn.focus();
    (copied ? done : failed)();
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
      var label = relativeTime(el.getAttribute('datetime'));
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

      var set = function (key, value) {
        var el = panel.querySelector('[data-health="' + key + '"]');
        // Sólo si cambia: el estado es una región viva y no debe repetirse.
        if (el && el.textContent !== value) el.textContent = value;
      };

      var meter = function (key, percent) {
        var known = typeof percent === 'number';
        set(key, known ? percent.toFixed(0) + ' %' : '—');
        var el = panel.querySelector('[data-health-meter="' + key + '"]');
        if (!el) return;
        el.value = known ? percent : 0;
        el.className = 'meter' + (percent >= 90 ? ' meter--danger' : percent >= 70 ? ' meter--warning' : '');
      };

      /* Sin datos, los valores anteriores se borran: mostrarlos engañaría. */
      var render = function (data) {
        var ok = Boolean(data) && data.status === 'ok';
        var badge = panel.querySelector('[data-health-badge]');
        if (badge) badge.className = 'badge badge--' + (ok ? 'success' : 'danger');
        set('status', !data ? 'Sin respuesta' : ok ? 'Operativo' : String(data.status));
        var engine = (data && data.inference) || {};
        set('model', engine.model || '—');
        set('model-status', !engine.status ? '—' : engine.status !== 'ok'
          ? engine.detail || 'No disponible'
          : engine.is_local ? 'Disponible en ' + engine.provider : 'Configurado en ' + engine.provider + ' (remoto)');
        set('model-memory', engine.memory_mb ? engine.memory_mb + ' MB' : '—');
        var metrics = (data && data.metrics) || {};
        meter('cpu', metrics.cpu_percent);
        meter('ram', metrics.ram_percent);
      };

      var load = function () {
        fetch(url, { headers: { Accept: 'application/json' } })
          .then(function (r) {
            if (!r.ok) throw new Error(r.status);
            return r.json();
          })
          .then(render)
          .catch(function () { render(null); });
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
      closeDrawer();
      return;
    }

    var toastClose = t.closest('[data-toast-close]');
    if (toastClose) {
      dismiss(toastClose.closest('.toast'));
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
        var pre = copyBtn.closest('.code-block');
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
    var state = app.dataset.sidebar;
    if (isCompact() && (state === 'expanded' || state === 'collapsed')) setSidebar('closed');
    if (!isCompact() && (state === 'closed' || state === 'open')) setSidebar(savedSidebar());
  });

  /* ------------------------------------------------------- Atajos de teclado */
  /* Siempre con modificador, para no interferir con la escritura (WCAG 2.1.4).
     La lista visible está en templates/base/_shortcuts.html. */
  document.addEventListener('keydown', function (e) {
    if (e.defaultPrevented) return;
    if (e.key === 'Escape' && app && app.dataset.sidebar === 'open' && !document.querySelector('dialog[open]')) {
      closeDrawer();
      return;
    }
    if (!app || !(e.ctrlKey || e.metaKey) || e.altKey || document.querySelector('dialog[open]')) return;
    var key = e.key.toLowerCase();
    if (key === 'b' && !e.shiftKey) {
      e.preventDefault();
      toggleSidebar();
    } else if (key === 'l' && !e.shiftKey) {
      var target = document.querySelector('[data-page-focus]');
      if (!target) return;
      e.preventDefault();
      target.focus();
    } else if (key === '/' || (e.shiftKey && key === '7')) {
      // En los teclados en español, «/» es Mayús+7.
      e.preventDefault();
      openDialog('shortcuts-dialog');
    }
  });

  /* ---------------------------------------------------- Puente de escritorio */
  /* Dentro de KronCode Desktop, pywebview publica window.pywebview.api. En el
     navegador el botón sigue oculto y la ruta se escribe a mano. */
  function folderName(path) {
    var parts = path.replace(/[\\/]+$/, '').split(/[\\/]/);
    return parts[parts.length - 1] || '';
  }

  function wireNativePickers() {
    var buttons = document.querySelectorAll('[data-native-folder], [data-native-file]');
    if (!buttons.length) return;
    var wired = false;

    function enable() {
      var api = window.pywebview && window.pywebview.api;
      if (wired || !api || typeof api.select_workspace_folder !== 'function') return;
      wired = true;
      buttons.forEach(function (button) {
        button.hidden = false;
        button.addEventListener('click', function () {
          var isFile = Boolean(button.dataset.nativeFile);
          var target = document.getElementById(button.dataset.nativeFile || button.dataset.nativeFolder);
          var nameField = document.getElementById(button.dataset.nativeFolderName);
          button.disabled = true;
          (isFile ? api.select_gguf_file() : api.select_workspace_folder()).then(function (path) {
            if (!path || !target) return;
            target.value = path;
            if (nameField && !nameField.value.trim()) {
              var name = folderName(path);
              nameField.value = nameField.maxLength > 0 ? name.slice(0, nameField.maxLength) : name;
            }
            target.focus();
          }).catch(function () {
            toast('No se pudo abrir el selector del sistema.', 'error');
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
      dialog.close();
      openDialog(dialog.id);
    });
    wireForms();
    document.querySelectorAll('#toasts .toast').forEach(scheduleToast);
    wireFilters();
    wireRelativeTimes();
    wireHealthPanels();
    wireNativePickers();
    paintDiffs();
  });

  window.KronCode = Object.assign(window.KronCode || {}, {
    announce: announce,
    icon: icon,
    toast: toast,
    copyText: copyText,
    openDialog: openDialog,
    closeDialog: closeDialog,
    paintDiffs: paintDiffs,
    relativeTime: relativeTime
  });
  window.Blandskron = window.KronCode;
})();
