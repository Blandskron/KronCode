(function () {
  'use strict';
  var root = document.documentElement;
  var preference = root.dataset.accountTheme;
  if (!preference) {
    try {
      preference = localStorage.getItem('blandskron.theme');
    } catch (e) {
      /* almacenamiento no disponible */
    }
  }
  if (preference !== 'light' && preference !== 'dark') preference = 'system';
  var dark = preference === 'dark' ||
    (preference === 'system' && window.matchMedia('(prefers-color-scheme: dark)').matches);
  root.setAttribute('data-theme', dark ? 'dark' : 'light');
  root.setAttribute('data-theme-pref', preference);
})();
