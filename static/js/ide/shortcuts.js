/*
 * KronCode IDE — atajos. Se atienden en la fase de captura para que tengan
 * prioridad sobre los generales (`app.js`) y sobre el editor.
 * La lista visible está en templates/base/_shortcuts.html.
 */
(function () {
  'use strict';

  var ide = window.KronCode.ide;
  if (!ide) return;

  function toggle(region) {
    return function () { window.KronCode.announce(ide.toggle(region)); };
  }

  function view(name) {
    return function () {
      ide.openView(name);
      var panel = document.getElementById('ide-view-' + name);
      (panel.querySelector('[data-page-focus]') || panel).focus();
    };
  }

  var actions = {
    'b': toggle('side'),
    'j': toggle('panel'),
    'shift+e': view('explorer'),
    'shift+f': view('search'),
    'shift+g': view('git')
  };

  document.addEventListener('keydown', function (e) {
    if (!(e.ctrlKey || e.metaKey) || e.altKey || document.querySelector('dialog[open]')) return;
    var action = actions[(e.shiftKey ? 'shift+' : '') + e.key.toLowerCase()];
    if (!action) return;
    e.preventDefault();
    if (!e.repeat) action();
  }, true);
})();
