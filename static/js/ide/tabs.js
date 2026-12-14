/*
 * KronCode IDE — archivos abiertos: pestañas, cambios sin guardar, guardado y
 * conflictos. Publica `KronCode.ide.tabs` y emite `kroncode:file` al cambiar el
 * archivo activo, `kroncode:saved` cuando el editor y el disco coinciden y
 * `kroncode:model-closed` al liberar el modelo de un archivo.
 *
 * Otras pestañas, como las comparaciones, se añaden con `addView`; si editan
 * un archivo abierto, su `path` hace que `Ctrl+S` lo guarde.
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
  var views = []; // Pestañas que no son un archivo: { kind: 'view', panel, onShow, onHide, onClose }.
  var active = null; // null es la pestaña Resumen.
  var opening = new Map();
  var counter = 0;
  var reported = false;

  function baseName(path) { return path.slice(path.lastIndexOf('/') + 1); }
  function parent(path) { return path.slice(0, Math.max(path.lastIndexOf('/'), 0)); }
  function inside(path, folder) { return path === folder || path.startsWith(folder + '/'); }
  function find(path) { return docs.find(function (doc) { return doc.path === path; }); }
  function isView(item) { return Boolean(item) && item.kind === 'view'; }
  function activeDoc() { return isView(active) ? null : active; }
  function isDirty(doc) { return doc.model.getAlternativeVersionId() !== doc.saved; }
  function emit(name, detail) { document.dispatchEvent(new CustomEvent(name, { detail: detail })); }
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
    if (doc === active) part(panel, 'compare').hidden = !dirty;
  }

  function paintPosition() {
    if (!activeDoc()) return;
    var position = ide.editor.position();
    if (position) part(status, 'position').textContent = 'Línea ' + position.lineNumber + ', columna ' + position.column;
  }

  function paint() {
    var doc = activeDoc();
    docs.forEach(paintTab);
    docs.concat(views, { tab: homeTab }).forEach(function (item) {
      var selected = item.tab === (active ? active.tab : homeTab);
      item.tab.setAttribute('aria-selected', String(selected));
      item.tab.tabIndex = selected ? 0 : -1;
    });
    home.hidden = Boolean(active);
    panel.hidden = status.hidden = !doc;
    views.forEach(function (view) { view.panel.hidden = true; });
    if (isView(active)) {
      active.panel.hidden = false;
      active.panel.setAttribute('aria-labelledby', active.tab.id);
    }
    if (doc) {
      panel.setAttribute('aria-labelledby', active.tab.id);
      part(panel, 'path').textContent = part(panel, 'path').title = active.path;
      part(panel, 'sensitive').hidden = !active.sensitive;
      part(panel, 'read-only').hidden = !active.read_only;
      part(panel, 'save').hidden = active.read_only;
      part(panel, 'compare').hidden = !isDirty(active);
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
  function activate(item) {
    if (isView(active) && active !== item) active.onHide();
    active = item;
    var doc = activeDoc();
    panel.hidden = !doc; // Monaco mide al mostrarse.
    if (item) ide.showEditor();
    ide.editor.show(doc);
    paint();
    if (isView(item)) item.onShow();
    (item ? item.tab : homeTab).scrollIntoView({ block: 'nearest', inline: 'nearest' });
    remember();
    emit('kroncode:file', doc && doc.path);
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

  function addTab(doc, controls) {
    var wrapper = document.createElement('div');
    var close = document.createElement('button');
    doc.tab = document.createElement('button');
    doc.tab.type = close.type = 'button';
    doc.tab.id = 'ide-tab-file-' + (counter += 1);
    doc.tab.className = 'tab';
    doc.tab.setAttribute('role', 'tab');
    doc.tab.setAttribute('aria-controls', (controls || panel).id);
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
      focusActive();
    });
    doc.tab.addEventListener('keydown', function (e) {
      if (e.key === 'Delete') closeItem(doc, true);
    });
    wrapper.addEventListener('auxclick', function (e) { if (e.button === 1) closeItem(doc); });
    close.addEventListener('click', function () { closeItem(doc); });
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

  function focusActive() {
    if (isView(active)) ide.diff.focus();
    else if (active) ide.editor.focus();
  }

  async function open(path, line, column) {
    try {
      var doc = await getDoc(path);
      if (!doc || !docs.includes(doc)) return;
      activate(doc);
      if (line) ide.editor.goTo(line, column);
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
    var content = doc.model.getValue();
    var result = await files.save(Object.assign({
      path: doc.path, content: content, etag: etag, acknowledge: doc.acknowledge
    }, options));
    doc.etag = result.etag;
    doc.encoding = result.encoding;
    doc.saved = version;
    paint();
    emit('kroncode:saved', { path: doc.path, content: content });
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
    emit('kroncode:saved', { path: doc.path, content: data.content });
    return true;
  }

  /* Cada rechazo de la API se resuelve con una decisión de la persona. */
  async function resolveProblem(doc, error) {
    var name = '«' + baseName(doc.path) + '»';
    if (error.code === 'conflict') {
      var choice = await ide.ask({
        title: 'El archivo cambió en el disco',
        text: name + ' se modificó fuera de este editor desde que lo abriste. Sobrescribirlo borra esos cambios; cargar la versión del disco descarta los tuyos. Compararlas no guarda nada.',
        actions: [
          { value: 'compare', label: 'Comparar' },
          { value: 'reload', label: 'Cargar la del disco' },
          { value: 'overwrite', label: 'Sobrescribir', tone: 'danger' }
        ]
      });
      if (choice === 'compare') {
        await ide.diff.compareWithDisk(doc);
        return false;
      }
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

  /* Resuelve con true si lo que había al pedirlo quedó en el disco. Espera al
     guardado en curso; si aquel no terminó (por ejemplo, se canceló un aviso),
     esta petición lo intenta de nuevo. */
  async function save(doc) {
    while (doc.saving) await doc.saving;
    if (!isDirty(doc)) return true;
    doc.saving = attempt(doc, doc.etag).catch(function (error) {
      fail(error);
      return false;
    }).finally(function () { doc.saving = null; });
    return doc.saving;
  }

  async function saveAll() {
    for (var doc of dirtyDocs()) {
      if (!await save(doc)) return false;
    }
    return true;
  }

  /* En una comparación que edita un archivo abierto, se guarda ese archivo. */
  function saveActive() {
    var doc = isView(active) ? active.path && find(active.path) : activeDoc();
    if (!doc || doc.read_only) return;
    if (isDirty(doc)) save(doc);
    else KronCode.announce('No hay cambios que guardar');
  }

  part(panel, 'save').addEventListener('click', saveActive);
  part(panel, 'compare').addEventListener('click', function () {
    if (activeDoc()) ide.diff.compareWithDisk(activeDoc());
  });

  /* ------------------------------------------------------------------ Cierre */
  function discard(doc) {
    var index = docs.indexOf(doc);
    docs.splice(index, 1);
    if (active === doc) activate(docs[Math.min(index, docs.length - 1)] || views[views.length - 1] || null);
    doc.tab.parentElement.remove();
    emit('kroncode:model-closed', doc.model);
    doc.model.dispose();
    paint();
    remember();
  }

  function discardView(view) {
    var index = views.indexOf(view);
    if (index === -1) return;
    views.splice(index, 1);
    if (active === view) activate(views[Math.min(index, views.length - 1)] || docs[docs.length - 1] || null);
    view.tab.parentElement.remove();
    view.onClose();
    paint();
  }

  function closeItem(item, fromTab) {
    if (!isView(item)) return closeDoc(item, fromTab);
    discardView(item);
    if (fromTab || !active) (active ? active.tab : homeTab).focus();
    else focusActive();
  }

  /* Una pestaña propia de otro módulo. Devuelve cómo activarla y cerrarla. */
  function addView(options) {
    var view = Object.assign({ kind: 'view' }, options);
    views.push(view);
    addTab(view, view.panel);
    view.tab.title = options.title || options.label;
    view.tab.replaceChildren(KronCode.icon(options.icon || 'file', 'sm'), options.label);
    return {
      activate: function () {
        activate(view);
        focusActive();
      },
      close: function () { discardView(view); }
    };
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
    else focusActive();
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
      emit('kroncode:model-closed', previous);
      previous.dispose();
    });
    paint();
    remember();
  }

  ide.editor.onCursor(paintPosition);
  ide.tabs = {
    open: open,
    addView: addView,
    saveActive: saveActive,
    closeActive: function () { if (active) closeItem(active); },
    activePath: function () { var doc = activeDoc(); return doc && doc.path; },
    goTo: function (line) {
      if (!activeDoc()) return;
      ide.editor.goTo(line);
      ide.editor.focus();
    },
    unsavedUnder: function (path) { return under(path).filter(isDirty).length; },
    unsavedPaths: function (paths) {
      var wanted = new Set(paths);
      return docs.filter(function (doc) { return wanted.has(doc.path) && isDirty(doc); })
        .map(function (doc) { return doc.path; });
    },
    savePaths: async function (paths) {
      var wanted = new Set(paths);
      for (var doc of docs) {
        if (wanted.has(doc.path) && isDirty(doc) && !await save(doc)) return false;
      }
      return true;
    },
    syncReplaced: async function (items) {
      for (var item of items) {
        var doc = find(item.path);
        if (doc && !isDirty(doc)) {
          try { await reload(doc); } catch (e) { /* si se cerró mientras tanto, continúa */ }
        }
      }
    },
    settle: function (path) { return Promise.all(under(path).map(function (doc) { return doc.saving; })); },
    renamed: renamed,
    removed: function (path) { under(path).forEach(discard); }
  };
  ide.restoreTabs = restore;
})();
