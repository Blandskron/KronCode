/*
 * KronCode IDE — archivos abiertos: pestañas, cambios sin guardar, guardado y
 * conflictos. Publica `KronCode.ide.tabs` y emite `kroncode:file` al cambiar el
 * archivo activo.
 */
(function () {
  'use strict';

  var ide = window.KronCode.ide;
  if (!ide) return;

  var KronCode = window.KronCode;
  var files = ide.files;
  var strip = document.getElementById('ide-editor-tabs');
  var homeTab = document.getElementById('ide-tab-home');
  var home = document.getElementById('ide-home');
  var panel = document.getElementById('ide-file');
  var center = document.getElementById('ide-center');
  var status = document.getElementById('ide-file-status');
  var storageKey = 'kroncode.ide.' + document.getElementById('ide-body').dataset.workspace;
  var ENCODINGS = { 'utf-8-bom': 'UTF-8 con BOM', 'windows-1252': 'Windows-1252' };

  var docs = [];
  var active = null; // null es la pestaña Resumen.
  var opening = new Map();
  var counter = 0;
  var reported = false;

  function baseName(path) { return path.slice(path.lastIndexOf('/') + 1); }
  function parent(path) { return path.slice(0, Math.max(path.lastIndexOf('/'), 0)); }
  function inside(path, folder) { return path === folder || path.startsWith(folder + '/'); }
  function find(path) { return docs.find(function (doc) { return doc.path === path; }); }
  function isDirty(doc) { return doc.model.getAlternativeVersionId() !== doc.saved; }
  function dirtyDocs() { return docs.filter(isDirty); }
  function fail(error) { KronCode.toast(error.message, 'error'); }

  /* ---------------------------------------------------------------- Pintado */
  function part(root, name) { return root.querySelector('[data-file="' + name + '"]'); }

  function paintTab(doc) {
    var dirty = doc.marked = isDirty(doc);
    var repeated = docs.some(function (other) { return other !== doc && baseName(other.path) === baseName(doc.path); });
    doc.tab.title = doc.path;
    doc.tab.replaceChildren(KronCode.icon(doc.sensitive ? 'lock' : 'file', 'sm'), baseName(doc.path));
    if (repeated) {
      var folder = document.createElement('span');
      folder.className = 'muted';
      folder.textContent = parent(doc.path) || 'raíz';
      doc.tab.append(folder);
    }
    if (dirty) {
      var mark = document.createElement('span');
      var text = document.createElement('span');
      mark.className = 'dot dot--accent';
      text.className = 'sr-only';
      text.textContent = ', sin guardar';
      doc.tab.append(mark, text);
    }
  }

  function paintPosition() {
    if (!active) return;
    var position = ide.editor.position();
    if (position) part(status, 'position').textContent = 'Línea ' + position.lineNumber + ', columna ' + position.column;
  }

  function paint() {
    docs.forEach(paintTab);
    docs.concat({ tab: homeTab, close: null }).forEach(function (doc) {
      var selected = doc.tab === (active ? active.tab : homeTab);
      doc.tab.setAttribute('aria-selected', String(selected));
      doc.tab.tabIndex = selected ? 0 : -1;
    });
    home.hidden = Boolean(active);
    panel.hidden = status.hidden = !active;
    if (active) {
      panel.setAttribute('aria-labelledby', active.tab.id);
      part(panel, 'path').textContent = part(panel, 'path').title = active.path;
      part(panel, 'sensitive').hidden = !active.sensitive;
      part(panel, 'read-only').hidden = !active.read_only;
      part(panel, 'save').hidden = active.read_only;
      part(status, 'ending').textContent = active.model.getEOL() === '\n' ? 'LF' : 'CRLF';
      part(status, 'encoding').textContent = ENCODINGS[active.encoding] || active.encoding.toUpperCase();
      part(status, 'language').textContent = ide.editor.languageName(active.model);
      paintPosition();
    }
    report();
  }

  /* La ventana de escritorio pregunta antes de cerrarse si hay cambios. */
  function report(force) {
    var unsaved = dirtyDocs().length > 0;
    var api = window.pywebview && window.pywebview.api;
    if (!api || !api.set_unsaved || (unsaved === reported && !force)) return;
    reported = unsaved;
    api.set_unsaved(unsaved);
  }

  window.addEventListener('pywebviewready', function () { report(true); });

  /* Las pestañas vuelven al recargar. Sólo se guardan rutas, nunca contenido. */
  function remember() {
    var paths = docs.filter(function (doc) { return !doc.sensitive; }).map(function (doc) { return doc.path; });
    try {
      sessionStorage.setItem(storageKey, JSON.stringify({ paths: paths, active: active && active.path }));
    } catch (e) { /* sin almacenamiento, las pestañas no se recuperan */ }
  }

  /* ---------------------------------------------------------------- Pestañas */
  function activate(doc) {
    active = doc;
    panel.hidden = !doc; // Monaco mide al mostrarse.
    if (doc) ide.showEditor();
    ide.editor.show(doc);
    paint();
    (doc ? doc.tab : homeTab).scrollIntoView({ block: 'nearest', inline: 'nearest' });
    remember();
    document.dispatchEvent(new CustomEvent('kroncode:file', { detail: doc && doc.path }));
  }

  function attach(doc, content) {
    doc.model = ide.editor.createModel(doc.path, content);
    doc.saved = doc.model.getAlternativeVersionId();
    doc.view = null;
    doc.model.onDidChangeContent(function () {
      if (isDirty(doc) === doc.marked) return;
      paintTab(doc);
      report();
    });
    doc.model.onDidChangeLanguage(paint);
  }

  function addTab(doc) {
    var wrapper = document.createElement('div');
    var close = document.createElement('button');
    doc.tab = document.createElement('button');
    doc.tab.type = close.type = 'button';
    doc.tab.id = 'ide-tab-file-' + (counter += 1);
    doc.tab.className = 'tab';
    doc.tab.setAttribute('role', 'tab');
    doc.tab.setAttribute('aria-controls', panel.id);
    doc.tab.setAttribute('aria-keyshortcuts', 'Delete');
    // Con el ratón se cierra aquí; con el teclado, con Supr o Alt+W.
    close.className = 'icon-btn icon-btn--sm';
    close.tabIndex = -1;
    close.setAttribute('aria-hidden', 'true');
    close.title = 'Cerrar (Alt+W)';
    close.append(KronCode.icon('x', 'sm'));
    wrapper.className = 'ide__tab';
    wrapper.setAttribute('role', 'presentation');
    wrapper.append(doc.tab, close);
    doc.tab.addEventListener('click', function () {
      activate(doc);
      ide.editor.focus();
    });
    doc.tab.addEventListener('keydown', function (e) {
      if (e.key === 'Delete') closeDoc(doc, true);
    });
    wrapper.addEventListener('auxclick', function (e) { if (e.button === 1) closeDoc(doc); });
    close.addEventListener('click', function () { closeDoc(doc); });
    strip.append(wrapper);
  }

  homeTab.addEventListener('click', function () { activate(null); });

  /* ---------------------------------------------------------------- Apertura */
  /* `quiet` recupera un archivo sin preguntar ni avisar: falla si hace falta confirmar. */
  async function fetchDoc(path, quiet) {
    var acknowledged = false;
    var results = await Promise.all([
      quiet ? files.read(path, false) : files.guarded(function (acknowledge) {
        acknowledged = acknowledge;
        return files.read(path, acknowledge);
      }),
      ide.editor.load()
    ]);
    var data = results[0];
    if (!data) return null;
    var doc = Object.assign({}, data, { acknowledge: acknowledged, saving: null });
    delete doc.content;
    attach(doc, data.content);
    docs.push(doc);
    addTab(doc);
    if (!quiet && doc.model.getValue() !== data.content) {
      KronCode.toast('«' + baseName(path) + '» mezcla finales de línea. Si lo guardas, quedarán todos iguales.', 'warning');
    }
    return doc;
  }

  function getDoc(path, quiet) {
    var doc = find(path);
    if (doc) return Promise.resolve(doc);
    if (!opening.has(path)) {
      center.setAttribute('aria-busy', 'true');
      opening.set(path, fetchDoc(path, quiet).finally(function () {
        opening.delete(path);
        if (!opening.size) center.removeAttribute('aria-busy');
      }));
    }
    return opening.get(path);
  }

  async function open(path, line) {
    try {
      var doc = await getDoc(path);
      if (!doc || !docs.includes(doc)) return;
      activate(doc);
      if (line) ide.editor.goTo(line);
      ide.editor.focus();
    } catch (error) {
      fail(error);
    }
  }

  async function restore() {
    var stored;
    try {
      stored = JSON.parse(sessionStorage.getItem(storageKey));
    } catch (e) { /* se empieza sin pestañas */ }
    if (!stored || !Array.isArray(stored.paths) || !stored.paths.length) return;
    for (var path of stored.paths) {
      // Un archivo que ya no está, o que ahora pide confirmación, no se recupera.
      try {
        await getDoc(path, true);
      } catch (e) { /* sigue con el siguiente */ }
    }
    var doc = stored.active && find(stored.active);
    if (doc && !active) activate(doc);
    else paint();
  }

  /* ---------------------------------------------------------------- Guardado */
  async function write(doc, etag, options) {
    var version = doc.model.getAlternativeVersionId();
    var result = await files.save(Object.assign({
      path: doc.path, content: doc.model.getValue(), etag: etag, acknowledge: doc.acknowledge
    }, options));
    doc.etag = result.etag;
    doc.encoding = result.encoding;
    doc.saved = version;
    paint();
    KronCode.announce('Guardado: ' + baseName(doc.path));
    return true;
  }

  async function reload(doc) {
    var data = await files.read(doc.path, doc.acknowledge);
    // Como una edición más, para que deshacer devuelva lo descartado.
    doc.model.pushStackElement();
    doc.model.pushEditOperations([], [{ range: doc.model.getFullModelRange(), text: data.content }], function () { return null; });
    doc.model.pushStackElement();
    Object.assign(doc, { etag: data.etag, encoding: data.encoding, read_only: data.read_only });
    doc.saved = doc.model.getAlternativeVersionId();
    paint();
    return true;
  }

  /* Cada rechazo de la API se resuelve con una decisión de la persona. */
  async function resolveProblem(doc, error) {
    var name = '«' + baseName(doc.path) + '»';
    if (error.code === 'conflict') {
      var choice = await ide.ask({
        title: 'El archivo cambió en el disco',
        text: name + ' se modificó fuera de este editor desde que lo abriste. Sobrescribirlo borra esos cambios; cargar la versión del disco descarta los tuyos.',
        actions: [
          { value: 'reload', label: 'Cargar la del disco' },
          { value: 'overwrite', label: 'Sobrescribir', tone: 'danger' }
        ]
      });
      if (choice === 'reload') return reload(doc);
      return choice === 'overwrite' && attempt(doc, error.etag || doc.etag);
    }
    if (error.code === 'deleted') {
      if (!await ide.ask({
        title: 'El archivo ya no existe',
        text: name + ' se eliminó o se movió desde que lo abriste. Puedes volver a crearlo con el texto del editor.',
        actions: [{ value: 'create', label: 'Volver a crearlo', tone: 'primary' }]
      })) return false;
      var created = await files.create({ path: doc.path, kind: 'file', acknowledge: doc.acknowledge });
      ide.explorer.refresh();
      return attempt(doc, created.etag);
    }
    if (error.code === 'encoding') {
      return Boolean(await ide.ask({
        title: 'Cambiar la codificación',
        text: name + ' usa ' + (ENCODINGS[error.encoding] || error.encoding) + ', que no admite algunos caracteres del texto. Se puede guardar como UTF-8.',
        actions: [{ value: 'utf-8', label: 'Guardar como UTF-8', tone: 'primary' }]
      })) && attempt(doc, doc.etag, { encoding: 'utf-8' });
    }
    throw error;
  }

  async function attempt(doc, etag, options) {
    try {
      return await write(doc, etag, options);
    } catch (error) {
      return resolveProblem(doc, error);
    }
  }

  /* Resuelve con true si lo que había al pedirlo quedó en el disco. */
  async function save(doc) {
    if (doc.saving && !await doc.saving) return false;
    if (!isDirty(doc)) return true;
    if (!doc.saving) {
      doc.saving = attempt(doc, doc.etag).catch(function (error) {
        fail(error);
        return false;
      }).finally(function () { doc.saving = null; });
    }
    return doc.saving;
  }

  async function saveAll() {
    for (var doc of dirtyDocs()) {
      if (!await save(doc)) return false;
    }
    return true;
  }

  function saveActive() {
    if (!active || active.read_only) return;
    if (isDirty(active)) save(active);
    else KronCode.announce('No hay cambios que guardar');
  }

  part(panel, 'save').addEventListener('click', saveActive);

  /* ------------------------------------------------------------------ Cierre */
  function discard(doc) {
    var index = docs.indexOf(doc);
    docs.splice(index, 1);
    if (active === doc) activate(docs[Math.min(index, docs.length - 1)] || null);
    doc.tab.parentElement.remove();
    doc.model.dispose();
    paint();
    remember();
  }

  async function closeDoc(doc, fromTab) {
    if (doc.saving) await doc.saving;
    if (!docs.includes(doc)) return;
    if (isDirty(doc)) {
      var choice = await ide.ask({
        title: 'Cambios sin guardar',
        text: '«' + baseName(doc.path) + '» tiene cambios que se perderán si lo cierras sin guardar.',
        actions: [
          { value: 'discard', label: 'Cerrar sin guardar', tone: 'danger' },
          { value: 'save', label: 'Guardar y cerrar', tone: 'primary' }
        ]
      });
      if (!choice || (choice === 'save' && (!await save(doc) || isDirty(doc))) || !docs.includes(doc)) return;
    }
    discard(doc);
    if (fromTab || !active) (active ? active.tab : homeTab).focus();
    else ide.editor.focus();
  }

  window.addEventListener('beforeunload', function (e) {
    if (!dirtyDocs().length) return;
    e.preventDefault();
    e.returnValue = true; // WebKitGTK no atiende a preventDefault().
  });

  /* Un formulario cambia de página, y el agente lee los archivos del disco. */
  document.addEventListener('submit', async function (e) {
    var form = e.target;
    var dirty = dirtyDocs();
    if (form.method !== 'post' || !dirty.length) return;
    e.preventDefault();
    e.stopPropagation();
    if (await ide.ask({
      title: 'Cambios sin guardar',
      text: 'Hay cambios sin guardar en: ' + dirty.map(function (doc) { return baseName(doc.path); }).join(', ') + '. Guárdalos para continuar.',
      actions: [{ value: 'save', label: 'Guardar y continuar', tone: 'primary' }]
    }) && await saveAll()) form.requestSubmit(e.submitter);
  }, true);

  /* ------------------------------------------------- Cambios en el explorador */
  function under(path) { return docs.filter(function (doc) { return inside(doc.path, path); }); }

  /* Monaco no puede cambiar la ruta de un modelo: se crea otro con el mismo texto. */
  function renamed(from, to, result) {
    under(from).forEach(function (doc) {
      var dirty = isDirty(doc);
      var previous = doc.model;
      var view = doc === active ? null : doc.view;
      doc.path = to + doc.path.slice(from.length);
      doc.sensitive = result.sensitive || (result.is_dir && doc.sensitive);
      doc.acknowledge = doc.sensitive;
      attach(doc, previous.getValue());
      doc.model.setEOL(previous.getEndOfLineSequence());
      doc.saved = dirty ? -1 : doc.model.getAlternativeVersionId();
      doc.view = view;
      if (doc === active) ide.editor.show(doc);
      previous.dispose();
    });
    paint();
    remember();
  }

  ide.editor.onCursor(paintPosition);
  ide.tabs = {
    open: open,
    saveActive: saveActive,
    closeActive: function () { if (active) closeDoc(active); },
    activePath: function () { return active && active.path; },
    unsavedUnder: function (path) { return under(path).filter(isDirty).length; },
    settle: function (path) { return Promise.all(under(path).map(function (doc) { return doc.saving; })); },
    renamed: renamed,
    removed: function (path) { under(path).forEach(discard); }
  };
  ide.restoreTabs = restore;
})();
