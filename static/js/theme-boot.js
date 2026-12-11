(function () {
  'use strict';
  var root = document.documentElement;
  try {
    var preference = localStorage.getItem('blandskron.theme');
    if (preference !== 'light' && preference !== 'dark') preference = 'system';
    var dark = preference === 'dark' ||
      (preference === 'system' && window.matchMedia('(prefers-color-scheme: dark)').matches);
    root.setAttribute('data-theme', dark ? 'dark' : 'light');
    root.setAttribute('data-theme-pref', preference);
  } catch (e) {
    root.setAttribute('data-theme', 'dark');
  }
})();
