(function () {
  'use strict';
  var root = document.documentElement;
  var key = 'kroncode.theme';
  var media = window.matchMedia('(prefers-color-scheme: dark)');
  var themeColors = document.querySelectorAll('[data-theme-color]');
  var palette = {};

  themeColors.forEach(function (meta) {
    palette[meta.dataset.themeColor] = meta.content;
  });

  function isTheme(value) {
    return value === 'system' || value === 'light' || value === 'dark';
  }

  function browserTheme() {
    try {
      var current = localStorage.getItem(key);
      return isTheme(current) ? current : localStorage.getItem('blandskron.theme');
    } catch (e) {
      return null;
    }
  }

  function apply(preference) {
    var effective = preference === 'system' ? (media.matches ? 'dark' : 'light') : preference;
    root.dataset.theme = effective;
    root.dataset.themePref = preference;
    themeColors.forEach(function (meta) {
      meta.content = palette[effective];
    });
  }

  var account = root.dataset.accountTheme;
  var preference = isTheme(account) ? account : browserTheme();
  apply(isTheme(preference) ? preference : 'system');
  window.KronCode = { theme: { apply: apply, storageKey: key, media: media } };
})();
