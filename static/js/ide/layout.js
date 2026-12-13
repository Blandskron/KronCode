/*
 * KronCode IDE — paneles: tamaño, apertura, vista activa y guardado por workspace.
 * Publica `KronCode.ide` y emite `kroncode:layout` cuando cambia el espacio, para
 * que el editor y la terminal se ajusten sin medir durante el arrastre.
 */
(function () {
  'use strict';

  var body = document.getElementById('ide-body');
  if (!body) return;

  var STEP = 16;
  var CENTER_WIDTH = 240;
  var CENTER_HEIGHT = 120;
  var DIVIDERS = 2; // Cada divisor ocupa 1 px.
  var SAVE_DELAY = 250;

  var ide = document.getElementById('content');
  var bar = body.querySelector('.ide__bar');
  var center = document.getElementById('ide-center');
  var form = document.getElementById('ide-layout');
  var narrow = window.matchMedia('(max-width: 960px)');
  var state = JSON.parse(document.getElementById('ide-layout-state').textContent);

  // `grow` es el signo del movimiento que agranda el panel.
  var regions = {
    side: { name: 'Panel lateral', axis: 'clientX', grow: 1, less: 'ArrowLeft', more: 'ArrowRight' },
    aside: { name: 'Panel del asistente', axis: 'clientX', grow: -1, less: 'ArrowRight', more: 'ArrowLeft' },
    panel: { name: 'Panel inferior', axis: 'clientY', grow: -1, less: 'ArrowDown', more: 'ArrowUp' }
  };

  Object.keys(regions).forEach(function (key) {
    var region = regions[key];
    region.element = document.getElementById('ide-' + key);
    region.splitter = body.querySelector('[data-ide-splitter="' + key + '"]');
    region.min = Number(region.splitter.getAttribute('aria-valuemin'));
    region.max = Number(region.splitter.getAttribute('aria-valuemax'));
    region.initial = region.size = state[key + '_size'];
    region.open = state[key + '_open'];
  });

  /* ---------------------------------------------------------------- Guardado */
  var timer = null;

  function flush() {
    if (timer === null) return;
    clearTimeout(timer);
    timer = null;
    var data = new FormData(form);
    Object.keys(state).forEach(function (key) { data.set(key, String(state[key])); });
    fetch(form.action, { method: 'POST', body: data, keepalive: true }).then(function (response) {
      if (!response.ok || response.redirected) throw new Error(response.status);
    }).catch(function () {
      window.KronCode.toast('No se pudo guardar la disposición de los paneles.', 'error');
    });
  }

  function save() {
    clearTimeout(timer);
    timer = setTimeout(flush, SAVE_DELAY);
  }

  window.addEventListener('pagehide', flush);

  /* ----------------------------------------------------------------- Tamaños */
  function clamp(value, min, max) {
    return Math.min(Math.max(value, min), Math.max(min, max));
  }

  /* Lo que puede medir un panel sin dejar al editor sin sitio. */
  function room(key, other) {
    if (key === 'panel') return Math.min(regions.panel.max, center.clientHeight - CENTER_HEIGHT);
    return Math.min(regions[key].max, body.clientWidth - bar.offsetWidth - DIVIDERS - CENTER_WIDTH - other);
  }

  function resize(key, max) {
    var region = regions[key];
    region.size = clamp(state[key + '_size'], region.min, max);
    ide.style.setProperty('--ide-' + key, region.size + 'px');
    region.splitter.setAttribute('aria-valuenow', region.size);
    region.splitter.setAttribute('aria-valuemax', Math.max(region.min, max));
    region.splitter.setAttribute('aria-valuetext', region.size + ' píxeles');
  }

  /* Ajusta los tamaños al espacio real sin tocar los elegidos por la persona. */
  function fit() {
    if (!narrow.matches) {
      var aside = regions.aside;
      var side = regions.side;
      resize('aside', room('aside', side.open ? side.min : 0));
      resize('side', room('side', aside.open ? aside.size : 0));
    }
    if (regions.panel.open && center.clientHeight) resize('panel', room('panel'));
    document.dispatchEvent(new CustomEvent('kroncode:layout'));
  }

  function setSize(key, size) {
    var region = regions[key];
    var other = key === 'side' ? regions.aside : regions.side;
    state[key + '_size'] = Math.round(clamp(size, region.min, room(key, other.open ? other.size : 0)));
    fit();
    save();
  }

  function wireSplitter(key) {
    var region = regions[key];
    var splitter = region.splitter;
    var drag = null;
    var frame = 0;

    function move() {
      frame = 0;
      setSize(key, drag.size + region.grow * (drag.now - drag.from));
    }

    function end() {
      if (!drag) return;
      if (frame) {
        cancelAnimationFrame(frame);
        move();
      }
      drag = null;
      splitter.classList.remove('is-dragging');
      ide.classList.remove('is-resizing');
    }

    splitter.addEventListener('pointerdown', function (e) {
      if (e.button !== 0) return;
      drag = { size: region.size, from: e[region.axis], now: e[region.axis] };
      splitter.setPointerCapture(e.pointerId);
      splitter.classList.add('is-dragging');
      ide.classList.add('is-resizing');
    });
    splitter.addEventListener('pointermove', function (e) {
      if (!drag) return;
      drag.now = e[region.axis];
      if (!frame) frame = requestAnimationFrame(move);
    });
    splitter.addEventListener('lostpointercapture', end);
    splitter.addEventListener('dblclick', function () { setSize(key, region.initial); });
    splitter.addEventListener('keydown', function (e) {
      if (e.ctrlKey || e.metaKey || e.altKey) return;
      var size = { Home: region.min, End: region.max }[e.key];
      if (e.key === region.less) size = region.size - STEP;
      if (e.key === region.more) size = region.size + STEP;
      if (size === undefined) return;
      e.preventDefault();
      setSize(key, size);
    });
  }

  /* ---------------------------------------------------------------- Apertura */
  function show(key, open) {
    var region = regions[key];
    var active = document.activeElement;
    var focusInside = !open && (region.element.contains(active) || region.splitter === active);
    region.open = open;
    region.element.hidden = region.splitter.hidden = !open;
    document.querySelectorAll('[data-ide-toggle="' + key + '"][aria-expanded]').forEach(function (button) {
      button.setAttribute('aria-expanded', String(open));
      if (focusInside) button.focus();
    });
    if (key === 'side') paintViews();
  }

  function setOpen(key, open) {
    if (narrow.matches) {
      // Los paneles laterales tapan el editor: el que se abre sustituye al otro. No se guarda.
      if (open) ['side', 'aside'].forEach(function (other) { if (other !== key) show(other, false); });
    } else {
      state[key + '_open'] = open;
      save();
    }
    show(key, open);
    fit();
  }

  /* Devuelve el resultado en palabras, para anunciarlo si se pidió con un atajo. */
  function toggle(key) {
    var region = regions[key];
    // En una ventana estrecha, otro panel puede estar tapando el inferior.
    var open = !region.open || !region.element.getClientRects().length;
    setOpen(key, open);
    return region.name + (open ? ' abierto' : ' cerrado');
  }

  /* En una ventana estrecha, los paneles laterales tapan el editor. */
  function showEditor() {
    if (!narrow.matches || !(regions.side.open || regions.aside.open)) return;
    show('side', false);
    show('aside', false);
    fit();
  }

  function adapt() {
    Object.keys(regions).forEach(function (key) { show(key, state[key + '_open']); });
    if (narrow.matches && regions.side.open) show('aside', false);
    fit();
  }

  /* ------------------------------------------------------------------ Vistas */
  var views = Array.from(body.querySelectorAll('[data-ide-view]'));
  var panelViews = Array.from(body.querySelectorAll('[data-ide-panel-view]'));

  function select(tabs, attribute, name, visible) {
    tabs.forEach(function (tab) {
      var current = tab.dataset[attribute] === name;
      tab.setAttribute('aria-selected', String(current && visible));
      tab.tabIndex = current ? 0 : -1;
      document.getElementById(tab.getAttribute('aria-controls')).hidden = !current;
    });
  }

  function paintViews() {
    select(views, 'ideView', state.view, regions.side.open);
  }

  function openView(name) {
    state.view = name;
    setOpen('side', true);
    save();
  }

  function openPanelView(name) {
    state.panel_view = name;
    select(panelViews, 'idePanelView', name, true);
    setOpen('panel', true);
    save();
  }

  body.querySelectorAll('[role="tablist"]').forEach(function (list) {
    var vertical = list.getAttribute('aria-orientation') === 'vertical';
    list.addEventListener('keydown', function (e) {
      var tabs = Array.from(list.querySelectorAll('[role="tab"]'));
      var index = tabs.indexOf(document.activeElement);
      if (index === -1 || e.ctrlKey || e.metaKey || e.altKey) return;
      if (e.key === ' ' && tabs[index].href) tabs[index].click();
      else if (e.key === 'Home') tabs[0].focus();
      else if (e.key === 'End') tabs[tabs.length - 1].focus();
      else if (e.key === (vertical ? 'ArrowDown' : 'ArrowRight')) tabs[(index + 1) % tabs.length].focus();
      else if (e.key === (vertical ? 'ArrowUp' : 'ArrowLeft')) tabs[(index - 1 + tabs.length) % tabs.length].focus();
      else return;
      e.preventDefault();
    });
  });

  document.addEventListener('click', function (e) {
    var button = e.target.closest('[data-ide-toggle]');
    if (button) toggle(button.dataset.ideToggle);

    var view = e.target.closest('[data-ide-view]');
    if (view && !(e.ctrlKey || e.metaKey || e.shiftKey)) {
      e.preventDefault();
      if (regions.side.open && state.view === view.dataset.ideView) toggle('side');
      else openView(view.dataset.ideView);
    }

    var panelView = e.target.closest('[data-ide-panel-view]');
    if (panelView) openPanelView(panelView.dataset.idePanelView);
  });

  /* ------------------------------------------------------------------ Inicio */
  select(panelViews, 'idePanelView', state.panel_view, true);
  Object.keys(regions).forEach(wireSplitter);
  adapt();
  narrow.addEventListener('change', adapt);
  new ResizeObserver(fit).observe(body);

  // `?view=` sólo vale para esta visita: se guarda y se quita para que recargar
  // respete lo que se elija después.
  var url = new URL(location.href);
  if (url.searchParams.has('view')) {
    url.searchParams.delete('view');
    history.replaceState(history.state, '', url);
    save();
  }

  window.KronCode.ide = { openView: openView, openPanelView: openPanelView, toggle: toggle, showEditor: showEditor };
})();
