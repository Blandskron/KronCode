/*
 * KronCode IDE — apertura rápida: `Ctrl+P` busca un archivo por su nombre y
 * `Ctrl+G` va a una línea del archivo activo. Publica `KronCode.ide.quickOpen`.
 *
 * La lista de rutas llega de la API una vez y se filtra aquí, sin peticiones
 * mientras se escribe. `ruta:12` abre el archivo en la línea 12.
 */
(function () {
  'use strict';

  var ide = window.KronCode.ide;
  if (!ide) return;

  var KronCode = window.KronCode;
  var dialog = document.getElementById('ide-quick');
  var input = document.getElementById('ide-quick-input');
  var list = document.getElementById('ide-quick-list');
  var note = document.getElementById('ide-quick-note');
  var SHOWN = 50;
  var RECENT = 20;

  var index = null; // { paths, lower, sensitive, truncated, limit }
  var loading = null;
  var failure = null;
  var recent = [];
  var options = [];
  var current = -1;

  /* --------------------------------------------------------------- Rutas */
  function load() {
    if (!loading) {
      loading = ide.files.paths().then(function (data) {
        index = {
          paths: data.paths,
          lower: data.paths.map(function (path) { return path.toLowerCase(); }),
          sensitive: new Set(data.sensitive),
          truncated: data.truncated,
          limit: data.limit
        };
        failure = null;
      }, function (error) {
        failure = error;
      }).finally(function () {
        loading = null;
        if (dialog.open) render();
      });
    }
    return loading;
  }

  /* El explorador cambió archivos: la próxima vez se pide la lista otra vez. */
  document.addEventListener('kroncode:files-changed', function () { if (index) index.stale = true; });

  document.addEventListener('kroncode:file', function (e) {
    if (!e.detail) return;
    recent = [e.detail].concat(recent.filter(function (path) { return path !== e.detail; })).slice(0, RECENT);
  });

  /* --------------------------------------------------------- Puntuación */
  /* Cada letra de la consulta, en orden. Suman las seguidas, las que abren un
     nombre o una palabra y las del nombre del archivo. */
  var SEPARATORS = '/\\_-. ';

  function match(path, lower, query, from) {
    var positions = [];
    var score = 0;
    var previous = -2;
    var j = 0;
    for (var i = from; i < lower.length && j < query.length; i++) {
      if (lower[i] !== query[j]) continue;
      var bonus = 1;
      if (i === previous + 1) bonus += 5;
      if (i === 0 || SEPARATORS.indexOf(path[i - 1]) !== -1) bonus += 8;
      else if (path[i] !== lower[i] && path[i - 1] === lower[i - 1]) bonus += 6;
      score += bonus;
      positions.push(i);
      previous = i;
      j += 1;
    }
    return j === query.length ? { score: score, positions: positions } : null;
  }

  function rank(path, lower, query) {
    var base = lower.lastIndexOf('/') + 1;
    var inName = match(path, lower, query, base);
    var result = inName || match(path, lower, query, 0);
    if (!result) return null;
    if (inName) result.score += 20 + (lower.startsWith(query, base) ? 20 : 0);
    result.score -= lower.length / 100;
    return result;
  }

  function search(query) {
    var found = [];
    for (var i = 0; i < index.paths.length; i++) {
      var result = rank(index.paths[i], index.lower[i], query);
      if (result) found.push({ path: index.paths[i], score: result.score, positions: result.positions });
    }
    found.sort(function (a, b) { return b.score - a.score || a.path.length - b.path.length; });
    return found.slice(0, SHOWN);
  }

  /* Sin consulta: los últimos abiertos y después el resto, en orden. */
  function initial() {
    var known = new Set(index.paths);
    var first = recent.filter(function (path) { return known.has(path) && path !== ide.tabs.activePath(); });
    var seen = new Set(first);
    return first.concat(index.paths.filter(function (path) { return !seen.has(path); }))
      .slice(0, SHOWN).map(function (path) { return { path: path, positions: [] }; });
  }

  /* ------------------------------------------------------------- Consulta */
  function parse() {
    var text = input.value.trim().replace(/\\/g, '/');
    var line = text.match(/:(\d*)$/);
    return {
      query: (line ? text.slice(0, line.index) : text).replace(/\s+/g, '').toLowerCase(),
      line: line ? Number(line[1]) || 0 : null
    };
  }

  /* ------------------------------------------------------------- Pintado */
  function highlighted(text, positions, offset) {
    var fragment = document.createDocumentFragment();
    var plain = '';
    for (var i = 0; i < text.length; i++) {
      if (positions.indexOf(i + offset) === -1) {
        plain += text[i];
        continue;
      }
      if (plain) fragment.append(plain);
      plain = '';
      var hit = document.createElement('span');
      hit.className = 'ide__quick-hit';
      hit.textContent = text[i];
      fragment.append(hit);
    }
    if (plain) fragment.append(plain);
    return fragment;
  }

  function option(item, number) {
    var element = document.createElement('li');
    var name = document.createElement('span');
    var folder = document.createElement('span');
    var cut = item.path.lastIndexOf('/') + 1;
    element.id = 'ide-quick-option-' + number;
    element.className = 'ide__quick-option';
    element.setAttribute('role', 'option');
    element.setAttribute('aria-selected', 'false');
    element.dataset.path = item.path;
    name.className = 'ide__quick-name';
    name.append(highlighted(item.path.slice(cut), item.positions, cut));
    folder.className = 'ide__quick-folder truncate';
    folder.append(highlighted(item.path.slice(0, Math.max(cut - 1, 0)), item.positions, 0));
    element.append(KronCode.icon(index.sensitive.has(item.path) ? 'lock' : 'file', 'sm'), name, folder);
    if (index.sensitive.has(item.path)) {
      var hidden = document.createElement('span');
      hidden.className = 'sr-only';
      hidden.textContent = ', puede contener credenciales';
      element.append(hidden);
    }
    return element;
  }

  function select(position) {
    if (current !== -1 && options[current]) options[current].setAttribute('aria-selected', 'false');
    current = options.length ? (position + options.length) % options.length : -1;
    if (current === -1) {
      input.removeAttribute('aria-activedescendant');
      return;
    }
    options[current].setAttribute('aria-selected', 'true');
    input.setAttribute('aria-activedescendant', options[current].id);
    options[current].scrollIntoView({ block: 'nearest' });
  }

  function say(text) { note.textContent = text; }

  function render() {
    var request = parse();
    options = [];
    current = -1;
    list.replaceChildren();
    input.removeAttribute('aria-activedescendant');
    if (request.line !== null && !request.query) {
      var active = ide.tabs.activePath();
      say(!active ? 'Abre un archivo para ir a una de sus líneas.'
        : request.line ? 'Pulsa Enter para ir a la línea ' + request.line + ' de «' + active.slice(active.lastIndexOf('/') + 1) + '».'
          : 'Escribe el número de la línea.');
      return;
    }
    if (!index) {
      say(failure ? failure.message : 'Cargando la lista de archivos…');
      return;
    }
    var items = request.query ? search(request.query) : initial();
    items.forEach(function (item, number) { options.push(option(item, number)); });
    list.append.apply(list, options);
    select(0);
    var text;
    if (!index.paths.length) text = 'El workspace no tiene archivos que abrir.';
    else if (!items.length) text = 'Ningún archivo coincide con «' + input.value.trim() + '».';
    else if (!request.query) text = 'Escribe parte del nombre o de la ruta.';
    else text = items.length === SHOWN ? 'Se muestran las ' + SHOWN + ' mejores coincidencias.' : items.length + (items.length === 1 ? ' archivo.' : ' archivos.');
    if (index.truncated) text += ' Sólo se buscan ' + index.limit.toLocaleString('es') + ' archivos: los de las carpetas menos profundas.';
    say(text);
  }

  /* ------------------------------------------------------------- Acciones */
  function choose(path) {
    var request = parse();
    dialog.close();
    if (path) ide.tabs.open(path, request.line || undefined);
    else if (request.line && ide.tabs.activePath()) ide.tabs.goTo(request.line);
  }

  function accept() {
    var request = parse();
    if (request.line !== null && !request.query) choose(null);
    else if (current !== -1) choose(options[current].dataset.path);
  }

  input.addEventListener('input', render);
  input.addEventListener('keydown', function (e) {
    var moves = { ArrowDown: 1, ArrowUp: -1, PageDown: 10, PageUp: -10 };
    if (e.key in moves && options.length) {
      e.preventDefault();
      var target = current + moves[e.key];
      // Las páginas se detienen en los extremos; las flechas dan la vuelta.
      select(Math.abs(moves[e.key]) > 1 ? Math.max(0, Math.min(options.length - 1, target)) : target);
    } else if (e.key === 'Enter') {
      e.preventDefault();
      if (!e.isComposing) accept();
    }
  });

  list.addEventListener('click', function (e) {
    var item = e.target.closest('[role="option"]');
    if (item) choose(item.dataset.path);
  });

  function show(prefix) {
    if (dialog.open) return;
    input.value = prefix || '';
    if (!index || index.stale) load();
    render();
    KronCode.openDialog('ide-quick');
    input.setSelectionRange(input.value.length, input.value.length);
  }

  ide.quickOpen = {
    files: function () { show(''); },
    line: function () { show(':'); }
  };
})();
