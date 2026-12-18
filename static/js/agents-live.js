/*
 * KronCode — página de una sesión del agente en curso. Escucha sus eventos SSE
 * y recarga la página cuando cambia algo visible: un paso, la fase o el estado.
 * Sin JavaScript, el botón «Actualizar» hace lo mismo.
 */
(function () {
  'use strict';

  var box = document.querySelector('[data-session-live]');
  if (!box || !window.EventSource) return;

  var KINDS = ['phase_changed', 'plan_updated', 'tool_proposed', 'tool_executed', 'validation_result',
    'session_status', 'session_completed', 'budget_exceeded', 'idle'];
  var source = new EventSource(box.dataset.sessionLive);
  var timer = null;

  function reload() {
    source.close();
    clearTimeout(timer);
    // Si la persona está escribiendo un comentario, no se pierde: se avisa en su lugar.
    var typing = document.activeElement && document.activeElement.matches('textarea, input');
    if (typing) window.KronCode.toast('La sesión cambió. Actualiza la página para verlo.', 'info');
    else timer = setTimeout(function () { location.reload(); }, 300);
  }

  KINDS.forEach(function (kind) { source.addEventListener(kind, reload); });
  window.addEventListener('pagehide', function () { source.close(); });
  box.querySelector('[data-session-live-note]').hidden = false;
})();
