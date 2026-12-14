/*
 * KronCode IDE — terminal integrada (xterm.js) y consola de ejecución.
 * Cada pestaña es una shell del sistema en la carpeta del workspace, conectada
 * por WebSocket a `apps/runtime/terminal.py`. xterm.js se carga al mostrar la
 * terminal por primera vez. Publica `KronCode.ide.terminal` y `KronCode.ide.console`.
 */
(function () {
  'use strict';

  var ide = window.KronCode.ide;
  var view = document.getElementById('ide-view-terminal');
  if (!ide || !view) return;

  var MAX_SESSIONS = 8;
  var box = view.querySelector('[data-terminal="box"]');
  var hosts = view.querySelector('[data-terminal="hosts"]');
  var tablist = view.querySelector('[data-terminal="tabs"]');
  var empty = view.querySelector('[data-terminal="empty"]');
  var addButton = view.querySelector('[data-terminal="new"]');
  var closeButton = view.querySelector('[data-terminal="close"]');
  var findButton = view.querySelector('[data-terminal="find"]');
  var finder = view.querySelector('[data-terminal="search"]');
  var findInput = finder.querySelector('input');
  var findStatus = finder.querySelector('[data-terminal="search-status"]');
  var root = view.dataset.root.replace(/\\/g, '/').replace(/\/+$/, '');
  var windowsRoot = /^[A-Za-z]:\//.test(root);

  var sessions = [];
  var active = null;
  var counter = 0;
  var loading = null;

  /* ------------------------------------------------------------------ Carga */
  function script(url) {
    return new Promise(function (resolve, reject) {
      var element = document.createElement('script');
      element.src = url;
      element.onload = resolve;
      element.onerror = function () {
        element.remove();
        reject(new Error());
      };
      document.head.appendChild(element);
    });
  }

  async function start() {
    var base = view.dataset.vendor;
    // xterm.js es UMD: con el cargador AMD de Monaco presente se registraría como módulo
    // anónimo. Sin `define.amd` publica sus globales y Monaco sigue funcionando.
    var amd = window.define && window.define.amd;
    if (amd) window.define.amd = undefined;
    try {
      await script(base + '/xterm.js');
      await script(base + '/addon-fit/addon-fit.js');
      await script(base + '/addon-search/addon-search.js');
    } finally {
      if (amd) window.define.amd = amd;
    }
    // xterm.js mide los caracteres al abrir: la fuente tiene que estar lista.
    await document.fonts.load('13px "JetBrains Mono Variable"').catch(function () {});
    return window.Terminal;
  }

  function load() {
    if (!loading) {
      loading = start().catch(function () {
        loading = null;
        throw new Error('No se pudo cargar la terminal. Inténtalo de nuevo.');
      });
    }
    return loading;
  }

  /* ------------------------------------------------------------------- Tema */
  /* xterm.js sólo entiende colores hexadecimales o rgb: se leen ya resueltos. */
  function theme() {
    var probe = document.createElement('span');
    var context = document.createElement('canvas').getContext('2d', { willReadFrequently: true });
    probe.hidden = true;
    document.body.appendChild(probe);

    function hex(name) {
      probe.style.color = 'var(' + name + ')';
      context.clearRect(0, 0, 1, 1);
      context.fillStyle = getComputedStyle(probe).color;
      context.fillRect(0, 0, 1, 1);
      return '#' + Array.from(context.getImageData(0, 0, 1, 1).data.slice(0, 3), function (channel) {
        return channel.toString(16).padStart(2, '0');
      }).join('');
    }

    var colors = {
      background: hex('--kron-surface'), foreground: hex('--kron-text'), cursor: hex('--kron-text'),
      cursorAccent: hex('--kron-surface'), selectionBackground: hex('--kron-selection'),
      selectionInactiveBackground: hex('--kron-selected'), scrollbarSliderBackground: hex('--kron-pressed'),
      scrollbarSliderHoverBackground: hex('--kron-border-strong'), scrollbarSliderActiveBackground: hex('--kron-border-strong')
    };
    ['black', 'red', 'green', 'yellow', 'blue', 'magenta', 'cyan', 'white'].forEach(function (name) {
      var bright = 'bright' + name[0].toUpperCase() + name.slice(1);
      colors[name] = hex('--term-' + name);
      colors[bright] = hex('--term-bright-' + name);
    });
    probe.remove();
    return colors;
  }

  function options(extra) {
    return Object.assign({
      fontFamily: getComputedStyle(document.documentElement).getPropertyValue('--kron-font-mono').trim(),
      fontSize: 13,
      lineHeight: 1.2,
      scrollback: 5000,
      cursorBlink: true,
      theme: theme()
    }, extra);
  }

  function repaint() {
    var colors = theme();
    sessions.forEach(function (session) { session.term.options.theme = colors; });
    if (output) output.options.theme = colors;
  }

  new MutationObserver(function () { if (loading) repaint(); })
    .observe(document.documentElement, { attributeFilter: ['data-theme'] });

  /* --------------------------------------------------------- Rutas clicables */
  /* `archivo.py:42` o `File "archivo.py", line 42`: abre el archivo en Monaco. Nunca ejecuta nada. */
  var PATTERNS = [
    /File "([^"]+)", line (\d+)/g,
    /((?:[A-Za-z]:)?[\w.\/\\-]*\.[A-Za-z]\w*):(\d+)(?::\d+)?/g
  ];

  function relative(path) {
    var clean = path.replace(/\\/g, '/');
    if (/^[A-Za-z]:\//.test(clean) || clean.startsWith('/')) {
      var inside = windowsRoot ? clean.toLowerCase().startsWith(root.toLowerCase() + '/') : clean.startsWith(root + '/');
      if (!inside) return null;
      clean = clean.slice(root.length + 1);
    }
    clean = clean.replace(/^(\.\/)+/, '');
    if (!clean || clean.split('/').some(function (part) { return part === '..' || part === ''; })) return null;
    return clean;
  }

  function linkify(term) {
    term.registerLinkProvider({
      provideLinks: function (y, callback) {
        var line = term.buffer.active.getLine(y - 1);
        if (!line) return callback(undefined);
        var text = line.translateToString(true);
        var links = [];
        PATTERNS.forEach(function (pattern) {
          pattern.lastIndex = 0;
          var match;
          while ((match = pattern.exec(text))) {
            var path = relative(match[1]);
            var number = Number(match[2]);
            if (!path || !number) continue;
            links.push({
              range: { start: { x: match.index + 1, y: y }, end: { x: match.index + match[0].length, y: y } },
              text: match[0],
              decorations: { underline: true, pointerCursor: true },
              activate: function () {
                ide.showEditor();
                ide.tabs.open(this.path, this.line);
              }.bind({ path: path, line: number })
            });
          }
        });
        callback(links.length ? links : undefined);
      }
    });
  }

  /* -------------------------------------------------------------- Teclado */
  function copy(term) {
    var text = term.getSelection();
    if (!text) return;
    navigator.clipboard.writeText(text).then(function () {
      term.clearSelection();
    }, function () {
      window.KronCode.toast('No se pudo copiar la selección.', 'error');
    });
  }

  /* Devuelve false para que xterm.js no envíe la tecla a la shell. */
  function keys(term) {
    return function (e) {
      // Los atajos del IDE (Ctrl+P, Ctrl+B, Ctrl+J…) ya se atendieron en la fase de captura.
      if (e.defaultPrevented) return false;
      if (!(e.ctrlKey || e.metaKey) || e.altKey) return true;
      var key = e.key.toLowerCase();
      if (e.code === 'Backquote') return false;
      // Con texto seleccionado, Ctrl+C copia; sin selección interrumpe el comando.
      if (key === 'c' && (e.shiftKey || term.hasSelection())) {
        if (e.type === 'keydown') {
          e.preventDefault();
          copy(term);
        }
        return false;
      }
      // El navegador pega en la entrada de xterm.js, que lo envía como texto pegado.
      if (key === 'v') return false;
      if (key === 'f' && !e.shiftKey) {
        if (e.type === 'keydown') {
          e.preventDefault();
          openFinder();
        }
        return false;
      }
      return true;
    };
  }

  /* ---------------------------------------------------------------- Sesiones */
  var REASONS = {
    4400: 'La terminal recibió un mensaje que no entiende y se cerró.',
    4429: 'Hay demasiadas terminales abiertas en KronCode. Cierra alguna e inténtalo de nuevo.',
    1011: 'No se pudo iniciar la shell del sistema.'
  };

  function socketUrl(term) {
    var scheme = location.protocol === 'https:' ? 'wss://' : 'ws://';
    return scheme + location.host + view.dataset.socket + '?cols=' + term.cols + '&rows=' + term.rows;
  }

  function Session(Terminal) {
    counter += 1;
    var session = this;
    this.number = counter;
    this.socket = null;
    this.ended = true;

    this.tab = document.createElement('button');
    this.tab.type = 'button';
    this.tab.className = 'tab';
    this.tab.setAttribute('role', 'tab');
    this.tab.id = 'ide-term-tab-' + counter;
    this.tab.setAttribute('aria-controls', 'ide-term-' + counter);
    this.tab.textContent = 'Terminal ' + counter;
    this.tab.addEventListener('click', function () { show(session, true); });
    tablist.appendChild(this.tab);

    this.panel = document.createElement('div');
    this.panel.className = 'ide__xterm';
    this.panel.id = 'ide-term-' + counter;
    this.panel.setAttribute('role', 'tabpanel');
    this.panel.setAttribute('aria-labelledby', this.tab.id);
    this.panel.hidden = true;
    this.screen = document.createElement('div');
    this.screen.className = 'ide__xterm-screen';
    this.notice = document.createElement('div');
    this.notice.className = 'ide__term-notice';
    this.notice.setAttribute('role', 'status');
    this.notice.hidden = true;
    this.message = document.createElement('span');
    var restart = document.createElement('button');
    restart.type = 'button';
    restart.className = 'btn btn--sm';
    restart.textContent = 'Reiniciar terminal';
    restart.addEventListener('click', function () {
      session.connect();
      session.term.focus();
    });
    this.notice.append(window.KronCode.icon('circle-alert', 'sm'), this.message, restart);
    this.panel.append(this.screen, this.notice);
    hosts.appendChild(this.panel);

    this.term = new Terminal(options());
    this.fit = new window.FitAddon.FitAddon();
    this.search = new window.SearchAddon.SearchAddon();
    this.term.loadAddon(this.fit);
    this.term.loadAddon(this.search);
    this.term.open(this.screen);
    this.term.textarea.setAttribute('aria-label', 'Entrada de la terminal ' + counter);
    this.term.attachCustomKeyEventHandler(keys(this.term));
    linkify(this.term);
    this.term.onData(function (data) { session.send({ type: 'input', data: data }); });
    this.term.onResize(function (size) { session.send({ type: 'resize', cols: size.cols, rows: size.rows }); });
  }

  Session.prototype.send = function (payload) {
    if (!this.socket) return;
    // Lo que se escribe mientras conecta se envía al abrir; un tamaño viejo ya no sirve.
    if (this.socket.readyState === WebSocket.CONNECTING) {
      if (payload.type === 'input') this.pending.push(payload);
    } else if (this.socket.readyState === WebSocket.OPEN) {
      this.socket.send(JSON.stringify(payload));
    }
  };

  Session.prototype.connect = function () {
    var session = this;
    var opened = false;
    var exit = null;
    this.ended = false;
    this.notice.hidden = true;
    delete this.tab.dataset.ended;
    this.term.reset();
    this.fit.fit();
    var socket = this.socket = new WebSocket(socketUrl(this.term));
    this.pending = [];
    socket.onopen = function () {
      opened = true;
      session.send({ type: 'resize', cols: session.term.cols, rows: session.term.rows });
      session.pending.splice(0).forEach(function (payload) { session.send(payload); });
    };
    socket.onmessage = function (event) {
      var message = JSON.parse(event.data);
      if (message.type === 'output') {
        session.term.write(message.data);
        if (ide.problems) ide.problems.ingestChunk('terminal-' + session.number, message.data);
      } else if (message.type === 'exit') exit = message.code;
    };
    socket.onclose = function (event) {
      if (session.socket !== socket) return;
      session.socket = null;
      var text;
      if (exit !== null) text = 'La shell terminó' + (exit === 0 ? '.' : ' con el código ' + exit + '.');
      else if (REASONS[event.code]) text = REASONS[event.code];
      else if (!opened) text = 'No se pudo abrir la terminal. Recarga la página e inténtalo de nuevo.';
      else text = 'Se perdió la conexión con la terminal.';
      session.end(text);
    };
  };

  Session.prototype.end = function (text) {
    this.ended = true;
    this.message.textContent = text;
    this.notice.hidden = false;
    this.tab.dataset.ended = 'true';
    // El aviso ocupa una línea: la pantalla se ajusta para que no quede tapado.
    if (this === active) fitActive();
  };

  Session.prototype.dispose = function () {
    var socket = this.socket;
    this.socket = null;
    if (socket) socket.close(1000);
    this.term.dispose();
    this.tab.remove();
    this.panel.remove();
  };

  function fitActive() {
    if (active && active.panel.getClientRects().length) active.fit.fit();
  }

  function paint() {
    var none = !sessions.length;
    empty.hidden = !none;
    hosts.hidden = tablist.hidden = none;
    closeButton.disabled = findButton.disabled = none;
    addButton.disabled = sessions.length >= MAX_SESSIONS;
    sessions.forEach(function (session) {
      var current = session === active;
      session.tab.setAttribute('aria-selected', String(current));
      session.tab.tabIndex = current ? 0 : -1;
      session.panel.hidden = !current;
    });
    if (none) closeFinder();
  }

  function show(session, focus) {
    active = session;
    paint();
    fitActive();
    if (focus) session.term.focus();
  }

  async function create(focus) {
    if (sessions.length >= MAX_SESSIONS) return null;
    try {
      var Terminal = await load();
      var session = new Session(Terminal);
      sessions.push(session);
      show(session, focus);
      session.connect();
      return session;
    } catch (error) {
      window.KronCode.toast(error.message, 'error');
      return null;
    }
  }

  function closeActive() {
    if (!active) return;
    var index = sessions.indexOf(active);
    active.dispose();
    sessions.splice(index, 1);
    active = sessions[Math.min(index, sessions.length - 1)] || null;
    paint();
    if (active) show(active, true);
    else addButton.focus();
  }

  /* --------------------------------------------------------------- Búsqueda */
  function openFinder() {
    if (!active) return;
    finder.hidden = false;
    findStatus.textContent = '';
    var selection = active.term.getSelection();
    if (selection && !selection.includes('\n')) findInput.value = selection;
    findInput.select();
    findInput.focus();
    fitActive();
  }

  function closeFinder() {
    if (finder.hidden) return;
    finder.hidden = true;
    if (active) {
      active.search.clearDecorations();
      fitActive();
      active.term.focus();
    }
  }

  function find(backwards) {
    if (!active || !findInput.value) return;
    var found = backwards ? active.search.findPrevious(findInput.value) : active.search.findNext(findInput.value);
    findStatus.textContent = found ? '' : 'Sin coincidencias';
  }

  finder.addEventListener('submit', function (e) {
    e.preventDefault();
    find(e.submitter && e.submitter.dataset.terminal === 'previous');
  });
  findInput.addEventListener('keydown', function (e) {
    if (e.key === 'Escape') {
      e.preventDefault();
      e.stopPropagation();
      closeFinder();
    } else if (e.key === 'Enter' && e.shiftKey) {
      e.preventDefault();
      find(true);
    }
  });
  finder.querySelector('[data-terminal="search-close"]').addEventListener('click', closeFinder);

  /* ---------------------------------------------------------- Disposición */
  addButton.addEventListener('click', function () { create(true); });
  view.querySelector('[data-terminal="empty-new"]').addEventListener('click', function () { create(true); });
  closeButton.addEventListener('click', closeActive);
  findButton.addEventListener('click', openFinder);

  function visible() {
    return !view.hidden && view.getClientRects().length > 0;
  }

  /* La primera vez que se ve, la terminal abre una shell. */
  var starting = null;
  function ensure() {
    if (!visible()) return;
    if (!starting) {
      starting = create(false);
    } else {
      fitActive();
    }
  }

  var frame = 0;
  new ResizeObserver(function () {
    if (!frame) frame = requestAnimationFrame(function () { frame = 0; fitActive(); });
  }).observe(box);
  document.addEventListener('kroncode:layout', ensure);
  ensure();

  /* Ctrl+`: muestra la terminal y la enfoca; si ya tiene el foco, cierra el panel. */
  async function toggle() {
    if (view.contains(document.activeElement) && visible()) {
      window.KronCode.announce(ide.toggle('panel'));
      return;
    }
    ide.openPanelView('terminal');
    // Mostrar el panel ya pudo abrir la primera terminal.
    if (starting) await starting;
    if (!sessions.length) await create(true);
    else show(active, true);
  }

  window.addEventListener('pagehide', function () {
    sessions.forEach(function (session) { if (session.socket) session.socket.close(1000); });
  });

  ide.terminal = {
    toggle: toggle,
    create: create,
    focused: function () { return Boolean(document.activeElement && document.activeElement.closest('.ide__xterm')); }
  };

  /* --------------------------------------------------- Consola de ejecución */
  /* Salida de sólo lectura para comandos que KronCode ejecuta, separada de la terminal. */
  var outputView = document.getElementById('ide-view-output');
  var outputHost = outputView.querySelector('[data-console="host"]');
  var output = null;

  async function openConsole() {
    if (output) return output;
    var Terminal = await load();
    if (output) return output;
    output = new Terminal(options({ disableStdin: true, cursorBlink: false, cursorInactiveStyle: 'none' }));
    output.loadAddon(output.fit = new window.FitAddon.FitAddon());
    outputView.querySelector('[data-console="empty"]').hidden = true;
    outputHost.hidden = false;
    output.open(outputHost);
    output.textarea.setAttribute('aria-label', 'Consola de ejecución, sólo lectura');
    linkify(output);
    if (outputHost.getClientRects().length) output.fit.fit();
    new ResizeObserver(function () { if (outputHost.getClientRects().length) output.fit.fit(); }).observe(outputHost);
    return output;
  }

  ide.console = {
    write: async function (text) {
      var value = String(text);
      if (ide.problems) ide.problems.ingest(value, 'ejecución');
      (await openConsole()).write(value.replace(/\r?\n/g, '\r\n'));
    },
    clear: async function () {
      if (output) output.clear();
    }
  };
})();
