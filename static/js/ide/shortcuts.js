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
    'shift+g': view('git'),
    's': ide.tabs.saveActive,
    'p': ide.quickOpen.files,
    'g': ide.quickOpen.line
  };

  // Con el foco en la terminal, estas teclas son de la shell (Ctrl+S, Ctrl+G y Alt+W de readline).
  var shell = { 's': true, 'g': true };

  document.addEventListener('keydown', function (e) {
    if (document.querySelector('dialog[open]')) return;
    // Ctrl+W es del navegador.
    var inTerminal = ide.terminal && ide.terminal.focused();
    if (e.altKey && !e.ctrlKey && !e.metaKey && !e.shiftKey && e.code === 'KeyW') {
      if (inTerminal) return;
      e.preventDefault();
      if (!e.repeat) ide.tabs.closeActive();
      return;
    }
    if (!(e.ctrlKey || e.metaKey) || e.altKey) return;
    // Ctrl+`: la tecla física a la izquierda del 1, sea cual sea la distribución.
    if (e.code === 'Backquote' && !e.shiftKey && ide.terminal) {
      e.preventDefault();
      if (!e.repeat) ide.terminal.toggle();
      return;
    }
    var key = (e.shiftKey ? 'shift+' : '') + e.key.toLowerCase();
    if (inTerminal && shell[key]) return;
    var action = actions[key];
    if (!action) return;
    e.preventDefault();
    if (!e.repeat) action();
  }, true);
})();
