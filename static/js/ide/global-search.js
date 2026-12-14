/*
 * KronCode IDE — búsqueda global en el workspace con filtros y reemplazo
 * controlado multi-archivo con previsualización diff.
 * Publica `KronCode.ide.search`.
 */
(function () {
  'use strict';

  var ide = window.KronCode.ide;
  var view = document.getElementById('ide-view-search');
  if (!ide || !view) return;

  var KronCode = window.KronCode;
  var form = document.getElementById('ide-search-form');
  var queryInput = document.getElementById('q');
  var globInput = document.getElementById('ide-search-glob');
  var replaceToggle = view.querySelector('[data-search-mode="replace"]');
  var replaceBox = document.getElementById('ide-search-replace');
  var replaceInput = document.getElementById('ide-replace-input');
  var previewButton = view.querySelector('[data-replace-preview]');
  var applyButton = view.querySelector('[data-replace-apply]');
  var clearButton = view.querySelector('[data-search-clear]');
  var errorBox = document.getElementById('ide-search-error');
  var output = document.getElementById('ide-search-output');
  var optionButtons = Array.from(view.querySelectorAll('[data-search-opt]'));

  var turn = 0;
  var pendingPreview = null;
  var replaceDiffs = [];

  function baseName(path) { return path.slice(path.lastIndexOf('/') + 1); }

  function isPressed(name) {
    var btn = view.querySelector('[data-search-opt="' + name + '"]');
    return Boolean(btn && btn.getAttribute('aria-pressed') === 'true');
  }

  function setError(message, field) {
    errorBox.hidden = !message;
    errorBox.querySelector('span').textContent = message || '';
    [queryInput, globInput, replaceInput].forEach(function (input) {
      if (!input) return;
      if (message && input === (field || queryInput)) input.setAttribute('aria-invalid', 'true');
      else input.removeAttribute('aria-invalid');
    });
  }

  function updateClearVisibility() {
    var hasText = Boolean(queryInput.value.trim() || globInput.value.trim() || replaceInput.value);
    clearButton.hidden = !hasText && !output.childNodes.length;
  }

  function closeReplaceDiffs() {
    replaceDiffs.splice(0).forEach(function (diffView) {
      if (diffView && diffView.tab) diffView.tab.close();
    });
  }

  function invalidatePreview() {
    pendingPreview = null;
    applyButton.hidden = true;
    applyButton.disabled = true;
  }

  function renderEmpty(text) {
    var box = document.createElement('div');
    var paragraph = document.createElement('p');
    box.className = 'empty empty--compact';
    paragraph.textContent = text;
    box.append(KronCode.icon('search', 'lg'), paragraph);
    output.replaceChildren(box);
  }

  function formatSearchSummary(data) {
    var total = data.total;
    var filesCount = data.file_count;
    var scanned = data.scanned_files;
    var summary;
    if (total === 1) {
      summary = '1 coincidencia en todo el workspace (1 archivo de ' + scanned + (scanned === 1 ? ' inspeccionado).' : ' inspeccionados).');
    } else {
      summary = total + ' coincidencias en ' + filesCount + (filesCount === 1 ? ' archivo' : ' archivos') +
        ' (de ' + scanned + (scanned === 1 ? ' inspeccionado).' : ' inspeccionados).');
    }
    if (data.truncated) {
      summary += ' Se muestran las primeras ' + data.matches.length + '.';
    }
    return summary;
  }

  function renderSearchResults(data) {
    updateClearVisibility();
    if (!data.matches.length) {
      renderEmpty('Ningún archivo legible contiene ese texto.');
      KronCode.announce('Sin coincidencias.');
      return;
    }
    var summary = document.createElement('p');
    summary.className = 'ide__note';
    summary.dataset.searchSummary = '';
    summary.textContent = formatSearchSummary(data);

    var list = document.createElement('ul');
    list.className = 'ide__results';
    data.matches.forEach(function (match) {
      var li = document.createElement('li');
      var button = document.createElement('button');
      var fileSpan = document.createElement('span');
      var lineSpan = document.createElement('span');
      var code = document.createElement('code');
      button.type = 'button';
      button.className = 'ide__result';
      button.dataset.open = match.file;
      button.dataset.line = String(match.line_number);
      button.dataset.col = String(match.column || 1);
      fileSpan.className = 'ide__result-file';
      fileSpan.textContent = match.file;
      lineSpan.className = 'muted';
      lineSpan.textContent = ', línea ' + match.line_number;
      fileSpan.append(lineSpan);
      code.textContent = match.content;
      button.append(fileSpan, code);
      li.append(button);
      list.append(li);
    });
    output.replaceChildren(summary, list);
    KronCode.announce(summary.textContent);
  }

  function renderPreviewResults(data, params) {
    updateClearVisibility();
    if (!data.files.length) {
      invalidatePreview();
      renderEmpty('Ningún archivo cambiaría con este reemplazo.');
      KronCode.announce('Ningún archivo cambiaría con este reemplazo.');
      return;
    }

    var writable = data.files.filter(function (item) { return !item.read_only; });
    var writableCount = writable.reduce(function (acc, item) { return acc + item.replacements; }, 0);
    var skippedReadOnly = data.files.length - writable.length;

    var summary = document.createElement('p');
    summary.className = 'ide__note';
    summary.dataset.searchSummary = '';
    var text = 'Vista previa: ' + data.total_replacements +
      (data.total_replacements === 1 ? ' reemplazo en ' : ' reemplazos en ') +
      data.file_count + (data.file_count === 1 ? ' archivo' : ' archivos') +
      ' (de ' + data.scanned_files + ' inspeccionados).';
    if (data.truncated) {
      text += ' Se previsualizan los primeros ' + data.files.length + ' archivos.';
    }
    if (skippedReadOnly > 0) {
      text += ' ' + skippedReadOnly + (skippedReadOnly === 1 ? ' archivo es de sólo lectura y se omitirá.' : ' archivos son de sólo lectura y se omitirán.');
    }
    summary.textContent = text;

    var list = document.createElement('ul');
    list.className = 'ide__results';
    data.files.forEach(function (file) {
      var li = document.createElement('li');
      li.className = 'ide__replace-item';

      var head = document.createElement('div');
      head.className = 'ide__replace-head';

      var openBtn = document.createElement('button');
      openBtn.type = 'button';
      openBtn.className = 'ide__replace-file';
      openBtn.dataset.open = file.path;
      openBtn.dataset.line = String((file.samples[0] && file.samples[0].line_number) || 1);
      openBtn.textContent = file.path;

      var badge = document.createElement('span');
      badge.className = 'badge badge--mono';
      badge.textContent = file.read_only ? 'Sólo lectura' : (file.replacements + (file.replacements === 1 ? ' cambio' : ' cambios'));

      var diffBtn = document.createElement('button');
      diffBtn.type = 'button';
      diffBtn.className = 'btn btn--sm btn--ghost';
      diffBtn.dataset.replaceDiff = file.path;
      diffBtn.textContent = 'Comparar';

      head.append(openBtn, badge, diffBtn);
      li.append(head);

      if (file.samples && file.samples.length) {
        var samples = document.createElement('div');
        samples.className = 'ide__replace-samples';
        file.samples.slice(0, 2).forEach(function (sample) {
          var before = document.createElement('code');
          var after = document.createElement('code');
          before.className = 'ide__replace-line ide__replace-line--before';
          after.className = 'ide__replace-line ide__replace-line--after';
          before.textContent = '− ' + sample.before;
          after.textContent = '+ ' + sample.after;
          samples.append(before, after);
        });
        li.append(samples);
      }
      list.append(li);
    });

    output.replaceChildren(summary, list);

    if (writable.length) {
      pendingPreview = {
        query: params.query,
        replacement: params.replacement,
        regex: params.regex,
        case_sensitive: params.case_sensitive,
        glob: params.glob,
        targets: writable.map(function (item) { return { path: item.path, etag: item.etag }; }),
        totalReplacements: writableCount
      };
      applyButton.textContent = 'Reemplazar en ' + writable.length + (writable.length === 1 ? ' archivo' : ' archivos');
      applyButton.disabled = false;
      applyButton.hidden = false;
    } else {
      invalidatePreview();
    }
    KronCode.announce(summary.textContent);
  }

  function handleApiError(error) {
    if (error.code === 'invalid_regex' || error.code === 'invalid') {
      setError(error.message, queryInput);
      queryInput.focus();
      return;
    }
    if (error.code === 'invalid_glob') {
      setError(error.message, globInput);
      globInput.focus();
      return;
    }
    if (error.code === 'invalid_replacement') {
      setError(error.message, replaceInput);
      replaceInput.focus();
      return;
    }
    KronCode.toast(error.message, 'error');
  }

  async function executeSearch() {
    var query = queryInput.value.trim();
    setError('');
    invalidatePreview();
    if (!query) {
      setError('Escribe el texto que quieres buscar.', queryInput);
      queryInput.focus();
      return;
    }
    var mine = turn += 1;
    view.setAttribute('aria-busy', 'true');
    try {
      var data = await ide.files.search({
        q: query,
        regex: isPressed('regex') ? 'true' : 'false',
        case: isPressed('case') ? 'true' : 'false',
        glob: globInput.value.trim()
      });
      if (mine !== turn) return;
      renderSearchResults(data);
    } catch (error) {
      if (mine === turn) handleApiError(error);
    } finally {
      if (mine === turn) view.removeAttribute('aria-busy');
    }
  }

  async function executePreview() {
    var query = queryInput.value.trim();
    setError('');
    if (!query) {
      setError('Escribe el texto que quieres buscar.', queryInput);
      queryInput.focus();
      return null;
    }
    var params = {
      query: query,
      replacement: replaceInput.value,
      regex: isPressed('regex'),
      case_sensitive: isPressed('case'),
      glob: globInput.value.trim(),
      dry_run: true
    };
    var mine = turn += 1;
    view.setAttribute('aria-busy', 'true');
    previewButton.setAttribute('aria-busy', 'true');
    try {
      var data = await ide.files.replace(params);
      if (mine !== turn) return null;
      renderPreviewResults(data, params);
      return data;
    } catch (error) {
      if (mine === turn) handleApiError(error);
      return null;
    } finally {
      previewButton.removeAttribute('aria-busy');
      if (mine === turn) view.removeAttribute('aria-busy');
    }
  }

  async function openReplaceDiff(path) {
    var query = queryInput.value.trim();
    if (!query) return;
    try {
      var data = await ide.files.replace({
        query: query,
        replacement: replaceInput.value,
        regex: isPressed('regex'),
        case_sensitive: isPressed('case'),
        glob: globInput.value.trim(),
        dry_run: true,
        detail_path: path
      });
      if (!data || !data.detail) return;
      var diffView = await ide.diff.open({
        key: 'replace:' + path,
        path: path,
        title: baseName(path) + ' (reemplazo)',
        original: data.detail.original,
        originalLabel: 'Actual',
        modified: data.detail.modified,
        modifiedLabel: 'Con reemplazo'
      });
      if (diffView && !replaceDiffs.includes(diffView)) replaceDiffs.push(diffView);
    } catch (error) {
      handleApiError(error);
    }
  }

  async function executeApply() {
    if (!pendingPreview || !pendingPreview.targets.length) return;
    var snapshot = pendingPreview;
    var targetPaths = snapshot.targets.map(function (item) { return item.path; });
    var unsaved = ide.tabs.unsavedPaths(targetPaths);

    if (unsaved.length) {
      var saveChoice = await ide.ask({
        title: 'Cambios sin guardar',
        text: 'Hay cambios sin guardar en: ' + unsaved.map(baseName).join(', ') + '. Guárdalos para actualizar la vista previa antes del reemplazo.',
        actions: [{ value: 'save', label: 'Guardar y actualizar', tone: 'primary' }]
      });
      if (!saveChoice || !await ide.tabs.savePaths(unsaved)) return;
      await executePreview();
      if (!pendingPreview || !pendingPreview.targets.length) return;
      snapshot = pendingPreview;
    }

    var filesCount = snapshot.targets.length;
    var changesCount = snapshot.totalReplacements;
    var actionLabel = 'Reemplazar en ' + filesCount + (filesCount === 1 ? ' archivo' : ' archivos');
    var confirmed = await ide.ask({
      title: 'Confirmar reemplazo',
      text: 'Se aplicarán ' + changesCount + (changesCount === 1 ? ' reemplazo en ' : ' reemplazos en ') +
        filesCount + (filesCount === 1 ? ' archivo' : ' archivos') + ' del workspace. Los cambios se guardarán en el disco.',
      actions: [{ value: 'apply', label: actionLabel, tone: 'primary' }]
    });
    if (!confirmed) return;

    applyButton.setAttribute('aria-busy', 'true');
    view.setAttribute('aria-busy', 'true');
    try {
      var result = await ide.files.replace({
        query: snapshot.query,
        replacement: snapshot.replacement,
        regex: snapshot.regex,
        case_sensitive: snapshot.case_sensitive,
        glob: snapshot.glob,
        dry_run: false,
        targets: snapshot.targets
      });
      closeReplaceDiffs();
      invalidatePreview();
      await ide.tabs.syncReplaced(result.files || []);
      var doneText = 'Reemplazados ' + result.total_replacements +
        (result.total_replacements === 1 ? ' cambio en ' : ' cambios en ') +
        result.replaced_files + (result.replaced_files === 1 ? ' archivo.' : ' archivos.');
      KronCode.toast(doneText, 'success');
      KronCode.announce(doneText);
      var note = document.createElement('p');
      note.className = 'ide__note';
      note.dataset.searchSummary = '';
      note.textContent = doneText;
      output.replaceChildren(note);
    } catch (error) {
      if (error.code === 'conflict') {
        invalidatePreview();
      }
      handleApiError(error);
    } finally {
      applyButton.removeAttribute('aria-busy');
      view.removeAttribute('aria-busy');
    }
  }

  function clearAll() {
    turn += 1;
    queryInput.value = '';
    globInput.value = '';
    replaceInput.value = '';
    setError('');
    invalidatePreview();
    closeReplaceDiffs();
    output.replaceChildren();
    clearButton.hidden = true;
    var url = new URL(location.pathname, location.href);
    history.replaceState(history.state, '', url);
    queryInput.focus();
  }

  optionButtons.forEach(function (button) {
    button.addEventListener('click', function () {
      var next = button.getAttribute('aria-pressed') !== 'true';
      var key = button.dataset.searchOpt;
      button.setAttribute('aria-pressed', String(next));
      var hidden = view.querySelector('[data-search-hidden="' + key + '"]');
      if (hidden) hidden.value = next ? '1' : '';
      invalidatePreview();
      if (queryInput.value.trim()) executeSearch();
    });
  });

  replaceToggle.addEventListener('click', function () {
    var open = replaceBox.hidden;
    replaceBox.hidden = !open;
    replaceToggle.setAttribute('aria-expanded', String(open));
    if (open) replaceInput.focus();
  });

  [queryInput, globInput, replaceInput].forEach(function (input) {
    input.addEventListener('input', function () {
      setError('');
      invalidatePreview();
      updateClearVisibility();
    });
  });

  replaceInput.addEventListener('keydown', function (e) {
    if (e.key === 'Enter') {
      e.preventDefault();
      executePreview();
    }
  });

  form.addEventListener('submit', function (e) {
    e.preventDefault();
    executeSearch();
  });

  previewButton.addEventListener('click', executePreview);
  applyButton.addEventListener('click', executeApply);

  view.addEventListener('click', function (e) {
    var clear = e.target.closest('[data-search-clear]');
    if (clear) {
      e.preventDefault();
      clearAll();
      return;
    }
    var diffBtn = e.target.closest('[data-replace-diff]');
    if (diffBtn) {
      openReplaceDiff(diffBtn.dataset.replaceDiff);
      return;
    }
    var openBtn = e.target.closest('[data-open]');
    if (openBtn) {
      ide.tabs.open(openBtn.dataset.open, Number(openBtn.dataset.line), Number(openBtn.dataset.col || 1));
    }
  });

  ide.search = {
    run: executeSearch,
    preview: executePreview,
    clear: clearAll
  };
})();
