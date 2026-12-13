/*
 * KronCode IDE — comparación de dos versiones de un texto con el Diff Editor
 * de Monaco, en una pestaña. Publica `KronCode.ide.diff`.
 *
 * `ide.diff.open({ key, path, title, original, originalLabel, modified | model,
 * modifiedLabel })`: `original` es texto; el lado modificado es texto o el
 * modelo de un archivo abierto, que entonces se edita también desde aquí.
 */
(function () {
  'use strict';

  var ide = window.KronCode.ide;
  if (!ide) return;

  var KronCode = window.KronCode;
  var panel = document.getElementById('ide-diff');
  var host = document.getElementById('ide-diff-host');
  var modes = panel.querySelectorAll('[data-diff-mode]');
  var MIN_SIDE_BY_SIDE = 600; // Ancho en píxeles por debajo del cual no caben dos columnas legibles.

  var monaco = null;
  var editor = null;
  var views = [];
  var shown = null;
  var sideBySide = true;
  var counter = 0;

  function part(name) { return panel.querySelector('[data-diff="' + name + '"]'); }
  function baseName(path) { return path.slice(path.lastIndexOf('/') + 1); }

  /* ------------------------------------------------------------ Diff Editor */
  function create() {
    editor = monaco.editor.createDiffEditor(host, Object.assign(ide.editor.options(), {
      originalEditable: false,
      originalAriaLabel: 'Versión original',
      modifiedAriaLabel: 'Versión modificada',
      renderSideBySide: sideBySide,
      useInlineViewWhenSpaceIsLimited: false,
      ignoreTrimWhitespace: false,
      renderIndicators: true,
      enableSplitViewResizing: true,
      hideUnchangedRegions: { enabled: true, contextLineCount: 3, minimumLineCount: 5, revealLineCount: 20 }
    }));
    editor.onDidUpdateDiff(count);
  }

  function count() {
    if (!shown) return;
    var changes = editor.getLineChanges();
    var text = !changes ? '' : !changes.length ? 'Sin diferencias'
      : changes.length === 1 ? '1 cambio' : changes.length + ' cambios';
    part('count').textContent = text;
    part('previous').disabled = part('next').disabled = !changes || !changes.length;
  }

  /* Dos columnas sólo si caben; si no, la vista en línea y el botón lo dice. */
  function layout() {
    if (!editor || !shown || !host.getClientRects().length) return;
    var fits = host.clientWidth >= MIN_SIDE_BY_SIDE;
    var side = sideBySide && fits;
    editor.updateOptions({ renderSideBySide: side });
    modes.forEach(function (button) {
      button.setAttribute('aria-pressed', String((button.dataset.diffMode === 'side') === side));
    });
    var sideButton = panel.querySelector('[data-diff-mode="side"]');
    sideButton.setAttribute('aria-disabled', String(!fits));
    sideButton.title = fits ? '' : 'No hay ancho suficiente para dos columnas';
    // Cada cambio de opciones del Diff Editor recalcula las etiquetas de sus dos editores.
    editor.getOriginalEditor().updateOptions({ ariaLabel: shown.originalLabel + ': ' + shown.path });
    editor.getModifiedEditor().updateOptions({ ariaLabel: shown.modifiedLabel + ': ' + shown.path });
    editor.layout();
  }

  modes.forEach(function (button) {
    button.addEventListener('click', function () {
      if (button.getAttribute('aria-disabled') === 'true') return;
      sideBySide = button.dataset.diffMode === 'side';
      layout();
    });
  });

  part('previous').addEventListener('click', function () { move('previous'); });
  part('next').addEventListener('click', function () { move('next'); });

  function move(direction) {
    editor.goToDiff(direction);
    editor.getModifiedEditor().focus();
  }

  document.addEventListener('kroncode:layout', layout);
  window.addEventListener('resize', layout);

  /* ---------------------------------------------------------------- Vistas */
  function show(view) {
    shown = view;
    if (!editor) create();
    editor.setModel({ original: view.original, modified: view.modified });
    editor.getModifiedEditor().updateOptions({
      readOnly: !view.editable, readOnlyMessage: { value: 'Esta versión no se puede editar.' }
    });
    part('original').textContent = view.originalLabel;
    part('modified').textContent = view.modifiedLabel;
    layout();
    if (view.state) editor.restoreViewState(view.state);
    count();
  }

  function hide(view) {
    if (shown !== view) return;
    view.state = editor.saveViewState();
    shown = null;
  }

  /* Los modelos sólo se liberan cuando el editor ya no los muestra. */
  function dispose(view) {
    views.splice(views.indexOf(view), 1);
    if (shown === view) shown = null;
    if (editor && editor.getModel() && editor.getModel().original === view.original) editor.setModel(null);
    view.original.dispose();
    if (view.owned) view.modified.dispose();
  }

  function model(text, path, language) {
    counter += 1;
    var uri = monaco.Uri.from({ scheme: 'kroncode-diff', path: '/' + path, query: String(counter) });
    return monaco.editor.createModel(text, language, uri);
  }

  async function open(spec) {
    monaco = await ide.editor.load();
    var view = spec.key && views.find(function (item) { return item.key === spec.key; });
    if (view) {
      view.original.setValue(spec.original);
      view.tab.activate();
      return view;
    }
    var language = spec.model ? spec.model.getLanguageId() : undefined;
    view = {
      key: spec.key,
      path: spec.path,
      original: model(spec.original, spec.path, language),
      modified: spec.model || model(spec.modified, spec.path, language),
      owned: !spec.model,
      editable: Boolean(spec.model),
      originalLabel: spec.originalLabel,
      modifiedLabel: spec.modifiedLabel,
      state: null
    };
    views.push(view);
    view.tab = ide.tabs.addView({
      panel: panel,
      path: view.editable ? spec.path : null,
      icon: 'file-text',
      label: spec.title || baseName(spec.path) + ' (comparación)',
      title: view.originalLabel + ' ↔ ' + view.modifiedLabel + ': ' + spec.path,
      onShow: function () { show(view); },
      onHide: function () { hide(view); },
      onClose: function () { dispose(view); }
    });
    view.tab.activate();
    return view;
  }

  /* Un archivo cerrado o renombrado se lleva su modelo: sus comparaciones se cierran. */
  document.addEventListener('kroncode:model-closed', function (e) {
    views.filter(function (view) { return view.modified === e.detail; }).forEach(function (view) { view.tab.close(); });
  });

  /* Tras guardar o recargar, «En el disco» vuelve a ser lo que hay en el disco. */
  document.addEventListener('kroncode:saved', function (e) {
    views.forEach(function (view) {
      if (view.key === 'disk:' + e.detail.path) view.original.setValue(e.detail.content);
    });
  });

  /* Lo que hay en el editor frente a lo que hay en el disco. */
  async function compareWithDisk(doc) {
    try {
      var data = await ide.files.read(doc.path, doc.acknowledge);
      return open({
        key: 'disk:' + doc.path,
        path: doc.path,
        title: baseName(doc.path) + ' (disco ↔ editor)',
        original: data.content,
        originalLabel: 'En el disco',
        model: doc.model,
        modifiedLabel: 'En el editor'
      });
    } catch (error) {
      KronCode.toast(error.message, 'error');
      return null;
    }
  }

  ide.diff = {
    open: open,
    compareWithDisk: compareWithDisk,
    focus: function () { if (editor) editor.getModifiedEditor().focus(); }
  };
})();
