/*
 * KronCode IDE — Monaco Editor: carga local, tema y vista del archivo activo.
 * Se carga al abrir el primer archivo. Publica `KronCode.ide.editor`.
 */
(function () {
  'use strict';

  var ide = window.KronCode.ide;
  if (!ide) return;

  var host = document.getElementById('ide-monaco');
  var loading = null;
  var monaco = null;
  var editor = null;
  var shown = null;
  var cursorListeners = [];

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

  function load() {
    if (!loading) {
      loading = start().catch(function () {
        loading = null;
        throw new Error('No se pudo cargar el editor. Inténtalo de nuevo.');
      });
    }
    return loading;
  }

  async function start() {
    var base = host.dataset.monaco;
    // El idioma no es un módulo: el cargador de Monaco se quedaría esperándolo.
    await script(base + '/nls/lang/es.js');
    if (!window.require) await script(base + '/loader.js');
    window.require.config({ paths: { vs: base } });
    await Promise.all([
      new Promise(function (resolve, reject) { window.require(['vs/editor/editor.main'], resolve, reject); }),
      // Monaco mide los caracteres al arrancar: la fuente tiene que estar lista.
      document.fonts.load('13px "JetBrains Mono Variable"').catch(function () {})
    ]);
    monaco = window.monaco;

    // Sin el resto del proyecto, los errores de tipos e importaciones serían falsos.
    [monaco.typescript.typescriptDefaults, monaco.typescript.javascriptDefaults].forEach(function (defaults) {
      defaults.setDiagnosticsOptions({ noSemanticValidation: true, noSyntaxValidation: false });
    });

    paint();
    editor = monaco.editor.create(host, Object.assign(options(), { model: null }));
    editor.onDidChangeCursorPosition(function () {
      cursorListeners.forEach(function (listener) { listener(editor.getPosition()); });
    });
    monaco.editor.onDidChangeMarkers(publishMarkers);
    document.addEventListener('kroncode:model-closed', function () { setTimeout(publishMarkers, 0); });
    publishMarkers();
    return monaco;
  }

  function publishMarkers() {
    if (!monaco) return;
    var severities = monaco.MarkerSeverity;
    var openUris = new Set(monaco.editor.getModels()
      .filter(function (model) { return model.uri.scheme === 'file'; })
      .map(function (model) { return model.uri.toString(); }));
    var items = monaco.editor.getModelMarkers({}).filter(function (marker) {
      return openUris.has(marker.resource.toString());
    }).map(function (marker) {
      var severity = marker.severity === severities.Error ? 'error'
        : marker.severity === severities.Warning ? 'warning' : 'info';
      var code = typeof marker.code === 'object' && marker.code ? marker.code.value : (marker.code || '');
      return {
        severity: severity,
        path: marker.resource.path.replace(/^\/+/, ''),
        line: marker.startLineNumber || 1,
        column: marker.startColumn || 1,
        code: String(code || ''),
        message: marker.message,
        source: marker.source || 'editor'
      };
    });
    document.dispatchEvent(new CustomEvent('kroncode:markers', { detail: items }));
  }

  /* Lo comparten el editor y el visor de diferencias. */
  function options() {
    return {
      theme: 'kroncode',
      fontFamily: getComputedStyle(host).fontFamily,
      fontSize: 13,
      lineHeight: 20,
      minimap: { enabled: false },
      overviewRulerBorder: false,
      scrollBeyondLastLine: false,
      fixedOverflowWidgets: true,
      // Las palabras de un archivo con credenciales no se sugieren en otro.
      wordBasedSuggestions: 'currentDocument',
      unusualLineTerminators: 'off',
      stickyScroll: { enabled: false },
      padding: { top: 8 }
    };
  }

  /* ------------------------------------------------------------------- Tema */
  /* Monaco sólo admite colores hexadecimales: se leen ya resueltos de los tokens. */
  function palette() {
    var probe = document.createElement('span');
    var context = document.createElement('canvas').getContext('2d', { willReadFrequently: true });
    probe.hidden = true;
    document.body.appendChild(probe);

    function hex(name) {
      probe.style.color = 'var(' + name + ')';
      context.clearRect(0, 0, 1, 1);
      context.fillStyle = getComputedStyle(probe).color;
      context.fillRect(0, 0, 1, 1);
      return '#' + Array.from(context.getImageData(0, 0, 1, 1).data, function (channel) {
        return channel.toString(16).padStart(2, '0');
      }).join('');
    }

    var rules = {
      comment: 'comment', keyword: 'keyword', tag: 'keyword', string: 'string', 'string.key': 'attr', regexp: 'string',
      'attribute.value': 'string', number: 'number', constant: 'number', type: 'type', class: 'type', annotation: 'attr',
      'attribute.name': 'attr', function: 'function', predefined: 'function', variable: 'variable', metatag: 'attr'
    };
    var colors = {
      'editor.background': 'surface', 'editor.foreground': 'text',
      'editorLineNumber.foreground': 'text-tertiary', 'editorLineNumber.activeForeground': 'text',
      'editorCursor.foreground': 'text', 'editor.selectionBackground': 'selection',
      'editor.inactiveSelectionBackground': 'selected', 'editor.lineHighlightBackground': 'hover',
      'editor.lineHighlightBorder': 'hover', 'editorIndentGuide.background1': 'border',
      'editorIndentGuide.activeBackground1': 'border-strong', 'editorWhitespace.foreground': 'border-strong',
      'editorBracketHighlight.foreground1': 'text', 'editorBracketHighlight.foreground2': 'text',
      'editorBracketHighlight.foreground3': 'text',
      'editorBracketMatch.background': 'selected', 'editorBracketMatch.border': 'border-strong',
      'editor.wordHighlightBackground': 'selected', 'editor.wordHighlightStrongBackground': 'selected',
      'editor.wordHighlightTextBackground': 'selected', 'editor.selectionHighlightBackground': 'selected',
      'editorWidget.background': 'surface-raised', 'editorWidget.foreground': 'text', 'editorWidget.border': 'border',
      'editorSuggestWidget.selectedBackground': 'selected', 'editorSuggestWidget.selectedForeground': 'text',
      'editorSuggestWidget.highlightForeground': 'accent', 'editorSuggestWidget.focusHighlightForeground': 'accent',
      'editorHoverWidget.background': 'surface-raised', 'editorHoverWidget.border': 'border',
      'editorError.foreground': 'danger', 'editorWarning.foreground': 'warning', 'editorInfo.foreground': 'info',
      'input.background': 'input-bg', 'input.foreground': 'input-fg', 'input.border': 'input-border',
      'input.placeholderForeground': 'input-placeholder', 'inputOption.activeBorder': 'accent-border',
      'inputOption.activeBackground': 'accent-subtle', 'inputOption.activeForeground': 'accent-strong',
      'focusBorder': 'focus-ring', 'foreground': 'text', 'icon.foreground': 'text-secondary',
      'list.hoverBackground': 'hover', 'list.activeSelectionBackground': 'selected', 'list.activeSelectionForeground': 'text',
      'list.focusBackground': 'selected', 'list.focusForeground': 'text', 'list.highlightForeground': 'accent',
      'list.focusHighlightForeground': 'accent', 'quickInput.background': 'surface-raised', 'quickInput.foreground': 'text',
      'quickInputList.focusBackground': 'selected', 'quickInputList.focusForeground': 'text',
      'menu.background': 'surface-raised', 'menu.foreground': 'text', 'menu.border': 'border',
      'menu.selectionBackground': 'selected', 'menu.selectionForeground': 'text', 'menu.separatorBackground': 'border',
      'scrollbarSlider.background': 'pressed', 'scrollbarSlider.hoverBackground': 'border-strong',
      'scrollbarSlider.activeBackground': 'border-strong', 'textLink.foreground': 'accent',
      // Diferencias: la línea con el fondo suave y el texto cambiado, con un borde.
      // Un fondo más fuerte bajaría el contraste de los comentarios por debajo de 4,5:1.
      'diffEditor.insertedLineBackground': 'diff-add-bg', 'diffEditor.removedLineBackground': 'diff-remove-bg',
      'diffEditor.insertedTextBackground': 'diff-add-bg/00', 'diffEditor.removedTextBackground': 'diff-remove-bg/00',
      'diffEditor.insertedTextBorder': 'diff-add-fg/99', 'diffEditor.removedTextBorder': 'diff-remove-fg/99',
      'diffEditorGutter.insertedLineBackground': 'diff-add-bg', 'diffEditorGutter.removedLineBackground': 'diff-remove-bg',
      'diffEditorOverview.insertedForeground': 'diff-add-fg/99', 'diffEditorOverview.removedForeground': 'diff-remove-fg/99',
      'diffEditor.border': 'border', 'diffEditor.diagonalFill': 'border',
      'diffEditor.unchangedRegionBackground': 'bg-subtle', 'diffEditor.unchangedRegionForeground': 'text-secondary',
      'diffEditor.unchangedCodeBackground': 'bg-subtle'
    };
    var result = {
      rules: Object.keys(rules).map(function (token) {
        return { token: token, foreground: hex('--hl-' + rules[token]).slice(1, 7) };
      }),
      colors: {}
    };
    // `token/AA` añade transparencia en hexadecimal.
    Object.keys(colors).forEach(function (name) {
      var value = colors[name].split('/');
      result.colors[name] = value[1] ? hex('--kron-' + value[0]).slice(0, 7) + value[1] : hex('--kron-' + value[0]);
    });
    probe.remove();
    return result;
  }

  function paint() {
    var dark = document.documentElement.dataset.theme === 'dark';
    var values = palette();
    monaco.editor.defineTheme('kroncode', {
      base: dark ? 'vs-dark' : 'vs', inherit: true, rules: values.rules, colors: values.colors
    });
    monaco.editor.setTheme('kroncode');
  }

  new MutationObserver(function () { if (monaco) paint(); })
    .observe(document.documentElement, { attributeFilter: ['data-theme'] });

  /* ----------------------------------------------------------------- Modelos */
  /* El lenguaje lo decide el nombre del archivo. */
  function createModel(path, content) {
    var uri = monaco.Uri.from({ scheme: 'file', path: '/' + path });
    // Otro programa pudo mover un archivo al lugar de uno que sigue abierto.
    if (monaco.editor.getModel(uri)) uri = uri.with({ query: String(Date.now()) });
    return monaco.editor.createModel(content, undefined, uri);
  }

  function show(doc) {
    if (!editor) return;
    if (shown && shown.model && !shown.model.isDisposed()) shown.view = editor.saveViewState();
    shown = doc;
    editor.setModel(doc ? doc.model : null);
    if (!doc) return;
    editor.updateOptions({
      ariaLabel: doc.path, readOnly: doc.read_only,
      readOnlyMessage: { value: 'El archivo es de sólo lectura.' }
    });
    editor.layout();
    if (doc.view) editor.restoreViewState(doc.view);
  }

  function goTo(line, column) {
    editor.setPosition({ lineNumber: line, column: column || 1 });
    editor.revealLineInCenter(line);
  }

  document.addEventListener('kroncode:layout', function () {
    if (editor && host.getClientRects().length) editor.layout();
  });

  ide.editor = {
    load: load,
    options: options,
    createModel: createModel,
    show: show,
    goTo: goTo,
    focus: function () { editor.focus(); },
    position: function () { return editor.getPosition(); },
    selection: function () {
      if (!editor || !shown || !shown.model || shown.model.isDisposed()) return null;
      var sel = editor.getSelection();
      if (!sel || sel.isEmpty()) return null;
      var text = shown.model.getValueInRange(sel);
      if (!text) return null;
      return {
        path: shown.path,
        text: text,
        start_line: sel.startLineNumber,
        end_line: sel.endLineNumber
      };
    },
    onCursor: function (listener) { cursorListeners.push(listener); },
    languageName: function (model) {
      var id = model.getLanguageId();
      var language = monaco.languages.getLanguages().find(function (item) { return item.id === id; });
      return id === 'plaintext' ? 'Texto' : (language && language.aliases && language.aliases[0]) || id;
    }
  };
})();
