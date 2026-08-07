/* ==========================================================================
   Blandskron AI — Control de tema
   Tres estados: system | light | dark. La preferencia se guarda en
   localStorage; "system" sigue en vivo a prefers-color-scheme.
   El valor efectivo se aplica en <head> (ver base.html) para evitar destellos.
   ========================================================================== */
(function () {
  'use strict';

  var KEY = 'blandskron.theme';
  var media = window.matchMedia('(prefers-color-scheme: dark)');

  function stored() {
    try {
      var v = localStorage.getItem(KEY);
      return v === 'light' || v === 'dark' || v === 'system' ? v : 'system';
    } catch (e) {
      return 'system';
    }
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
  }

  function set(pref) {
    try {
      localStorage.setItem(KEY, pref);
    } catch (e) {
      /* almacenamiento no disponible: el tema aplica solo a esta vista */
    }
    apply(pref);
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
