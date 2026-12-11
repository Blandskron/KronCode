/* ==========================================================================
   Blandskron AI — Control de tema
   La cuenta guarda el tema autenticado. El navegador conserva el tema
   para la pantalla de acceso y las cuentas sin preferencia guardada.
   ========================================================================== */
(function () {
  'use strict';

  var KEY = 'blandskron.theme';
  var media = window.matchMedia('(prefers-color-scheme: dark)');

  function stored() {
    return document.documentElement.dataset.themePref || 'system';
  }

  function apply(pref) {
    var root = document.documentElement;
    var effective = pref === 'system' ? (media.matches ? 'dark' : 'light') : pref;

    // Las transiciones deben quedar fuera del cambio de tema: además de evitar
    // un fundido de toda la interfaz, sin esto los colores que se resuelven a
    // través de var() se quedan con el valor anterior en motores WebKit/Blink.
    root.setAttribute('data-theme-switching', '');
    root.setAttribute('data-theme', effective);
    root.setAttribute('data-theme-pref', pref);
    requestAnimationFrame(function () {
      requestAnimationFrame(function () {
        root.removeAttribute('data-theme-switching');
      });
    });

    sync(pref);
  }

  function sync(pref) {
    document.querySelectorAll('[data-theme-set]').forEach(function (btn) {
      btn.setAttribute('aria-pressed', String(btn.dataset.themeSet === pref));
    });
    var select = document.getElementById('id_theme');
    if (select) select.value = pref;
  }

  function remember(pref) {
    try {
      localStorage.setItem(KEY, pref);
    } catch (e) {
      /* almacenamiento no disponible: el tema aplica solo a esta vista */
    }
    apply(pref);
  }

  async function set(pref) {
    var form = document.getElementById('theme-save');
    if (!form) {
      remember(pref);
      return;
    }
    var buttons = document.querySelectorAll('[data-theme-set]');
    if (Array.from(buttons).some(function (button) { return button.disabled; })) return;
    buttons.forEach(function (button) { button.disabled = true; });
    var data = new FormData(form);
    data.set('theme', pref);
    try {
      var response = await fetch(form.action, {
        method: 'POST',
        headers: { Accept: 'application/json' },
        body: data
      });
      if (!response.ok || response.redirected) throw new Error();
      var saved = await response.json();
      document.documentElement.dataset.accountTheme = saved.theme;
      remember(saved.theme);
    } catch (e) {
      window.Blandskron.toast('No se pudo guardar el tema de la cuenta.', 'error');
    } finally {
      buttons.forEach(function (button) { button.disabled = false; });
    }
  }

  media.addEventListener('change', function () {
    if (stored() === 'system') apply('system');
  });

  document.addEventListener('click', function (e) {
    var btn = e.target.closest('[data-theme-set]');
    if (btn) set(btn.dataset.themeSet);
  });

  document.addEventListener('DOMContentLoaded', function () {
    apply(stored());
  });

  window.BlandskronTheme = { get: stored, set: set };
})();
