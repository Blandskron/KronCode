/*
 * KronCode — Autocompletado de @menciones e Inspector de Contexto y Privacidad.
 * Expone `window.KronCode.contextInspector` para el IDE y para chats vinculados a un workspace.
 */
(function () {
  'use strict';

  var KronCode = window.KronCode;
  if (!KronCode) return;

  var ICON_BY_KIND = {
    selection: 'sparkles',
    folder: 'folder',
    symbol: 'cpu',
    file: 'file-text'
  };

  var REASON_LABELS = {
    privacy_guard: 'Bloqueado por PrivacyGuard',
    privacy_confirmation_required: 'Requiere confirmación manual',
    budget_exceeded: 'Fuera de presupuesto de tokens',
    unreadable: 'No legible o binario'
  };

  function el(tag, className, text) {
    var node = document.createElement(tag);
    if (className) node.className = className;
    if (text !== undefined && text !== null) node.textContent = String(text);
    return node;
  }

  function formatNumber(n) {
    return Number(n || 0).toLocaleString('es-ES');
  }

  function parseMentionAtCursor(textarea) {
    var pos = textarea.selectionStart || 0;
    if ((textarea.selectionEnd || 0) !== pos) return null;
    var before = textarea.value.slice(0, pos);
    var match = /(?:^|[\s(\[{'"`])@([^\s@]*)$/.exec(before);
    if (!match) return null;
    var raw = match[1] || '';
    var start = pos - raw.length - 1;
    var kind = 'all';
    var q = raw;
    var prefixMatch = /^(archivo|file|carpeta|folder|símbolo|simbolo|symbol):(.*)$/i.exec(raw);
    if (prefixMatch) {
      var p = prefixMatch[1].toLowerCase();
      if (p === 'archivo' || p === 'file') kind = 'file';
      else if (p === 'carpeta' || p === 'folder') kind = 'folder';
      else if (p === 'símbolo' || p === 'simbolo' || p === 'symbol') kind = 'symbol';
      q = prefixMatch[2] || '';
    }
    return { start: start, end: pos, kind: kind, q: q, raw: raw };
  }

  function attachMentionAutocomplete(options) {
    var textarea = options.textarea;
    var listEl = options.listEl;
    if (!textarea || !listEl || !options.suggestUrl) return null;

    var items = [];
    var activeIndex = 0;
    var currentToken = null;
    var timer = null;
    var fetchSeq = 0;

    function close() {
      clearTimeout(timer);
      items = [];
      activeIndex = 0;
      currentToken = null;
      listEl.replaceChildren();
      listEl.hidden = true;
      fetchSeq += 1;
      textarea.removeAttribute('aria-activedescendant');
    }

    function applyChoice(item) {
      if (!item || !currentToken) return;
      var value = textarea.value;
      var before = value.slice(0, currentToken.start);
      var after = value.slice(currentToken.end);
      var inserted = item.token + (after.startsWith(' ') ? '' : ' ');
      textarea.value = before + inserted + after;
      var nextPos = before.length + inserted.length;
      textarea.focus();
      textarea.setSelectionRange(nextPos, nextPos);
      close();
      textarea.dispatchEvent(new Event('input', { bubbles: true }));
      if (typeof options.onPick === 'function') options.onPick(item);
    }

    function render() {
      listEl.replaceChildren();
      if (!items.length) {
        close();
        return;
      }
      var listId = listEl.id || 'mention-suggest-list';
      items.forEach(function (item, idx) {
        var optId = listId + '-opt-' + idx;
        var btn = el('button', 'mention-menu__item');
        btn.type = 'button';
        btn.id = optId;
        btn.setAttribute('role', 'option');
        btn.setAttribute('aria-selected', String(idx === activeIndex));

        var iconName = item.sensitive ? 'lock' : (ICON_BY_KIND[item.kind] || 'file');
        btn.appendChild(KronCode.icon(iconName, 'sm'));

        var body = el('span', 'mention-menu__meta');
        body.appendChild(el('strong', 'mention-menu__token', item.token));
        if (item.detail) body.appendChild(el('span', 'mention-menu__detail', item.detail));
        btn.appendChild(body);

        if (item.sensitive) {
          btn.appendChild(el('span', 'badge badge--danger', 'Sensible'));
        }
        btn.addEventListener('mousedown', function (ev) {
          ev.preventDefault();
          applyChoice(item);
        });
        listEl.appendChild(btn);
      });
      listEl.hidden = false;
      textarea.setAttribute('aria-activedescendant', listId + '-opt-' + activeIndex);
    }

    async function querySuggestions(token) {
      var seq = ++fetchSeq;
      var ctx = typeof options.getContextState === 'function' ? (options.getContextState() || {}) : {};
      var params = new URLSearchParams({
        q: token.q || '',
        kind: token.kind || 'all',
        limit: '15'
      });
      if (ctx.active_file) params.set('active_file', ctx.active_file);
      if (ctx.selection && ctx.selection.text) params.set('has_selection', '1');
      try {
        var res = await fetch(options.suggestUrl + '?' + params.toString(), {
          headers: { Accept: 'application/json' }
        });
        if (!res.ok || seq !== fetchSeq) return;
        var data = await res.json();
        if (seq !== fetchSeq) return;
        items = Array.isArray(data.suggestions) ? data.suggestions : [];
        activeIndex = 0;
        render();
      } catch (e) {
        if (seq === fetchSeq) close();
      }
    }

    function checkCursor() {
      fetchSeq += 1;
      var parsed = parseMentionAtCursor(textarea);
      if (!parsed) {
        close();
        return;
      }
      currentToken = parsed;
      clearTimeout(timer);
      timer = setTimeout(function () { querySuggestions(parsed); }, 90);
    }

    textarea.addEventListener('input', checkCursor);
    textarea.addEventListener('click', checkCursor);
    textarea.addEventListener('keydown', function (ev) {
      if (listEl.hidden || !items.length) return;
      if (ev.key === 'ArrowDown') {
        ev.preventDefault();
        activeIndex = (activeIndex + 1) % items.length;
        render();
      } else if (ev.key === 'ArrowUp') {
        ev.preventDefault();
        activeIndex = (activeIndex - 1 + items.length) % items.length;
        render();
      } else if (ev.key === 'Enter' || ev.key === 'Tab') {
        ev.preventDefault();
        applyChoice(items[activeIndex]);
      } else if (ev.key === 'Escape') {
        ev.preventDefault();
        close();
      }
    });
    textarea.addEventListener('blur', function () {
      setTimeout(function () {
        if (document.activeElement !== textarea && !listEl.contains(document.activeElement)) close();
      }, 120);
    });

    return { close: close, refresh: checkCursor };
  }

  function ensureConfirmDialog() {
    var existing = document.getElementById('ctx-sensitive-dialog');
    if (existing) return existing;

    var dlg = document.createElement('dialog');
    dlg.className = 'dialog';
    dlg.id = 'ctx-sensitive-dialog';
    dlg.setAttribute('aria-labelledby', 'ctx-sensitive-title');

    var frame = el('div', 'dialog__frame stack stack-4');
    var head = el('div', 'dialog__head');
    var title = el('h2', null, 'Confirmar inclusión de archivo sensible');
    title.id = 'ctx-sensitive-title';
    head.appendChild(title);
    var closeBtn = el('button', 'icon-btn');
    closeBtn.type = 'button';
    closeBtn.setAttribute('aria-label', 'Cerrar');
    closeBtn.setAttribute('data-close', '');
    closeBtn.appendChild(KronCode.icon('x', 'sm'));
    head.appendChild(closeBtn);
    frame.appendChild(head);

    var body = el('div', 'dialog__body stack stack-4');
    var intro = el('p', 'small', '');
    intro.setAttribute('data-ctx-confirm', 'intro');
    body.appendChild(intro);

    var list = el('ul', 'stack stack-2 ctx-confirm__list');
    list.setAttribute('data-ctx-confirm', 'list');
    body.appendChild(list);

    var remoteWrap = el('label', 'ctx-confirm__remote');
    remoteWrap.setAttribute('data-ctx-confirm', 'remote-wrap');
    remoteWrap.hidden = true;
    var remoteCheck = document.createElement('input');
    remoteCheck.type = 'checkbox';
    remoteCheck.setAttribute('data-ctx-confirm', 'remote-check');
    remoteWrap.appendChild(remoteCheck);
    remoteWrap.appendChild(el('span', 'small', 'Desbloquear envío a proveedor REMOTO bajo mi responsabilidad.'));
    body.appendChild(remoteWrap);
    frame.appendChild(body);

    var foot = el('div', 'dialog__foot');
    var cancelBtn = el('button', 'btn');
    cancelBtn.type = 'button';
    cancelBtn.setAttribute('data-ctx-confirm', 'cancel');
    cancelBtn.textContent = 'Mantener excluido';
    var confirmBtn = el('button', 'btn btn--danger');
    confirmBtn.type = 'button';
    confirmBtn.setAttribute('data-ctx-confirm', 'accept');
    confirmBtn.textContent = 'Incluir explícitamente';
    foot.appendChild(cancelBtn);
    foot.appendChild(confirmBtn);
    frame.appendChild(foot);

    dlg.appendChild(frame);
    document.body.appendChild(dlg);
    return dlg;
  }

  function promptSensitiveConfirmation(pending, destination) {
    if (!pending || !pending.length) return Promise.resolve({ confirmed: false, paths: [], allowRemote: false });
    var dlg = ensureConfirmDialog();
    var intro = dlg.querySelector('[data-ctx-confirm="intro"]');
    var list = dlg.querySelector('[data-ctx-confirm="list"]');
    var remoteWrap = dlg.querySelector('[data-ctx-confirm="remote-wrap"]');
    var remoteCheck = dlg.querySelector('[data-ctx-confirm="remote-check"]');
    var cancelBtn = dlg.querySelector('[data-ctx-confirm="cancel"]');
    var confirmBtn = dlg.querySelector('[data-ctx-confirm="accept"]');

    var needsRemoteUnlock = pending.some(function (req) { return req.requires_remote_unlock; });
    intro.textContent = needsRemoteUnlock
      ? 'Destino actual: REMOTO (' + (destination && destination.label ? destination.label : 'externo') + '). PrivacyGuard bloquea secretos hacia proveedores externos salvo desbloqueo deliberado.'
      : 'Destino actual: LOCAL (' + (destination && destination.label ? destination.label : 'equipo local') + '). Estos archivos están protegidos por PrivacyGuard y requieren confirmación explícita.';

    list.replaceChildren();
    pending.forEach(function (req) {
      var li = el('li', 'ctx-confirm__item');
      li.appendChild(el('strong', 'mono small', req.rel_path));
      li.appendChild(el('span', 'small muted', req.warning || req.reason));
      list.appendChild(li);
    });

    remoteWrap.hidden = !needsRemoteUnlock;
    remoteCheck.checked = false;
    confirmBtn.disabled = needsRemoteUnlock;

    return new Promise(function (resolve) {
      function cleanup(result) {
        remoteCheck.removeEventListener('change', onToggle);
        cancelBtn.removeEventListener('click', onCancel);
        confirmBtn.removeEventListener('click', onAccept);
        dlg.removeEventListener('close', onClose);
        if (dlg.open) dlg.close();
        resolve(result);
      }
      function onToggle() {
        confirmBtn.disabled = needsRemoteUnlock && !remoteCheck.checked;
      }
      function onCancel() {
        cleanup({ confirmed: false, paths: [], allowRemote: false });
      }
      function onAccept() {
        cleanup({
          confirmed: true,
          paths: pending.map(function (req) { return req.rel_path; }),
          allowRemote: Boolean(needsRemoteUnlock && remoteCheck.checked)
        });
      }
      function onClose() {
        cleanup({ confirmed: false, paths: [], allowRemote: false });
      }

      remoteCheck.addEventListener('change', onToggle);
      cancelBtn.addEventListener('click', onCancel);
      confirmBtn.addEventListener('click', onAccept);
      dlg.addEventListener('close', onClose);
      KronCode.openDialog('ctx-sensitive-dialog');
    });
  }

  function createController(options) {
    var panelEl = options.panelEl;
    if (!panelEl) return null;

    var approvedSensitive = new Set();
    var allowRemoteOverride = false;
    var lastPreview = null;
    var debounceTimer = null;
    var reqSeq = 0;

    function getStatePayload() {
      var activeFile = typeof options.getActiveFile === 'function' ? options.getActiveFile() : null;
      var selection = typeof options.getSelection === 'function' ? options.getSelection() : null;
      var errors = typeof options.getRecentErrors === 'function' ? options.getRecentErrors() : [];
      return {
        query: typeof options.getQuery === 'function' ? String(options.getQuery() || '') : '',
        role: options.role || 'chat',
        active_file: activeFile || null,
        selection: selection || null,
        recent_errors: Array.isArray(errors) ? errors : [],
        approved_sensitive_paths: Array.from(approvedSensitive),
        allow_remote_sensitive_override: allowRemoteOverride
      };
    }

    function renderInspector(data) {
      lastPreview = data || null;
      panelEl.replaceChildren();
      if (!data) return;

      var header = el('div', 'ctx-inspector__head');
      header.appendChild(el('span', 'ctx-inspector__title', 'Contexto y privacidad'));
      var dest = data.destination || {};
      var destBadge = el(
        'span',
        'badge ' + (dest.is_local ? 'badge--info' : 'badge--warning'),
        dest.is_local ? 'Local' : 'Remoto'
      );
      destBadge.title = dest.label || '';
      header.appendChild(destBadge);
      panelEl.appendChild(header);

      var budget = data.budget || {};
      var summary = el(
        'p',
        'small muted ctx-inspector__budget',
        formatNumber(budget.used_context_tokens) + ' ctx + '
        + formatNumber(budget.fixed_overhead_tokens + budget.history_tokens) + ' prompt / '
        + formatNumber(budget.total_prompt_budget) + ' máx (' + (dest.label || 'Modelo activo') + ')'
      );
      panelEl.appendChild(summary);

      var pending = Array.isArray(data.pending_sensitive_confirmations) ? data.pending_sensitive_confirmations : [];
      if (pending.length) {
        var alertBox = el('div', 'ctx-inspector__alert stack stack-2');
        var alertMsg = el(
          'p',
          'small',
          pending.length === 1
            ? 'PrivacyGuard retuvo «' + pending[0].rel_path + '» hasta confirmación explícita.'
            : 'PrivacyGuard retuvo ' + pending.length + ' archivos sensibles hasta confirmación explícita.'
        );
        alertBox.appendChild(alertMsg);
        var reviewBtn = el('button', 'btn btn--sm btn--danger', 'Confirmar acceso sensible…');
        reviewBtn.type = 'button';
        reviewBtn.addEventListener('click', function () {
          confirmPendingSensitive();
        });
        alertBox.appendChild(reviewBtn);
        panelEl.appendChild(alertBox);
      }

      var included = Array.isArray(data.included_items) ? data.included_items : [];
      var includedBox = el('div', 'ctx-inspector__section stack stack-1');
      includedBox.appendChild(
        el('div', 'ctx-inspector__subhead small', 'Incluidos (' + included.length + ') · ' + formatNumber(budget.used_context_tokens) + ' tok')
      );
      if (!included.length) {
        includedBox.appendChild(el('p', 'small muted', 'Sin piezas del workspace seleccionadas todavía.'));
      } else {
        var ul = el('ul', 'ctx-inspector__list');
        included.forEach(function (item) {
          var li = el('li', 'ctx-inspector__item');
          var prio = el('span', 'badge ctx-prio ctx-prio--' + String(item.priority || 'P2').toLowerCase(), item.priority);
          li.appendChild(prio);

          var name = el('span', 'ctx-inspector__name truncate', item.rel_path || item.title);
          name.title = item.title + (item.rel_path ? ' (' + item.rel_path + ')' : '');
          li.appendChild(name);

          if (item.sensitive_override) {
            li.appendChild(el('span', 'badge badge--warning', 'Autorizado'));
          }
          if (item.truncated) {
            var trunc = el('span', 'badge', 'Recortado');
            trunc.title = 'Original: ' + formatNumber(item.original_tokens) + ' tokens';
            li.appendChild(trunc);
          }
          li.appendChild(el('span', 'ctx-inspector__tokens tabular', formatNumber(item.tokens) + ' tok'));
          ul.appendChild(li);
        });
        includedBox.appendChild(ul);
      }
      panelEl.appendChild(includedBox);

      var excluded = Array.isArray(data.excluded_items) ? data.excluded_items : [];
      var blocked = Array.isArray(data.privacy_blocked_files) ? data.privacy_blocked_files : [];
      var totalExcl = excluded.length + blocked.length;
      if (totalExcl > 0) {
        var details = document.createElement('details');
        details.className = 'ctx-inspector__details';
        var sum = document.createElement('summary');
        sum.className = 'small muted';
        sum.textContent = 'Excluidos / protegidos (' + totalExcl + ')';
        details.appendChild(sum);

        var exList = el('ul', 'ctx-inspector__list');
        var seen = new Set();
        excluded.concat(blocked).forEach(function (item) {
          var key = item.rel_path + '|' + item.reason;
          if (seen.has(key)) return;
          seen.add(key);
          var li = el('li', 'ctx-inspector__item');
          li.appendChild(KronCode.icon('shield', 'sm'));
          var label = el('span', 'ctx-inspector__name truncate', item.rel_path);
          label.title = REASON_LABELS[item.reason] || item.detail || item.reason;
          li.appendChild(label);
          li.appendChild(el('span', 'small muted', REASON_LABELS[item.reason] || item.reason));
          exList.appendChild(li);
        });
        details.appendChild(exList);
        panelEl.appendChild(details);
      }

      if (typeof options.onStateChange === 'function') options.onStateChange(data);
    }

    async function refreshNow() {
      if (!options.previewUrl) return null;
      var seq = ++reqSeq;
      var payload = getStatePayload();
      try {
        var res = await fetch(options.previewUrl, {
          method: 'POST',
          headers: {
            'Content-Type': 'application/json',
            'Accept': 'application/json',
            'X-CSRFToken': options.csrfToken || ''
          },
          body: JSON.stringify(payload)
        });
        if (seq !== reqSeq) return null;
        var data = await res.json();
        if (!res.ok) {
          if (seq === reqSeq) {
            lastPreview = null;
            panelEl.replaceChildren(el('p', 'small', data.error || 'Revisa el contexto y vuelve a intentarlo.'));
            var details = panelEl.closest('details');
            if (details) details.open = true;
          }
          return null;
        }
        if (seq === reqSeq) renderInspector(data);
        return data;
      } catch (e) {
        return null;
      }
    }

    function scheduleRefresh() {
      clearTimeout(debounceTimer);
      debounceTimer = setTimeout(refreshNow, 180);
    }

    async function confirmPendingSensitive() {
      var data = await refreshNow();
      if (!data) return false;
      var pending = data && data.pending_sensitive_confirmations ? data.pending_sensitive_confirmations : [];
      if (!pending.length) return true;
      var decision = await promptSensitiveConfirmation(pending, data.destination);
      if (!decision.confirmed) return false;
      decision.paths.forEach(function (p) { approvedSensitive.add(p); });
      if (decision.allowRemote) allowRemoteOverride = true;
      await refreshNow();
      return true;
    }

    return {
      refreshNow: refreshNow,
      scheduleRefresh: scheduleRefresh,
      renderInspector: renderInspector,
      getPayload: getStatePayload,
      resetApproval: function () {
        approvedSensitive.clear();
        allowRemoteOverride = false;
      },
      getLastPreview: function () { return lastPreview; },
      confirmPendingSensitive: confirmPendingSensitive
    };
  }

  KronCode.contextInspector = {
    attachMentionAutocomplete: attachMentionAutocomplete,
    createController: createController,
    promptSensitiveConfirmation: promptSensitiveConfirmation
  };

  /* ------------------------------------------------------------- Arranque IDE */
  var ide = KronCode.ide;
  var ideBody = document.getElementById('ide-body');
  var ideTask = document.getElementById('ide-task');
  var ideInspector = document.getElementById('ide-context-inspector');
  var ideSuggestList = document.getElementById('ide-mention-list');
  if (!ide || !ideBody || !ideTask || !ideInspector) return;

  var treeUrl = ideBody.dataset.treeUrl || '';
  var baseUrl = treeUrl ? new URL('../', new URL(treeUrl, location.href)) : null;
  var csrfInput = document.querySelector('#ide-layout [name="csrfmiddlewaretoken"]');
  var csrfToken = csrfInput ? csrfInput.value : '';

  function ideContextState() {
    var errors = [];
    if (ide.problems && typeof ide.problems.list === 'function') {
      errors = ide.problems.list().slice(0, 8).map(function (p) {
        return p.path + ':' + p.line + ' [' + p.severity + '] ' + p.message;
      });
    }
    return {
      active_file: ide.tabs ? ide.tabs.activePath() : null,
      selection: ide.editor && typeof ide.editor.selection === 'function' ? ide.editor.selection() : null,
      recent_errors: errors
    };
  }

  var controller = createController({
    previewUrl: baseUrl ? new URL('context/preview/', baseUrl).toString() : '',
    csrfToken: csrfToken,
    role: 'agent',
    panelEl: ideInspector,
    getQuery: function () { return ideTask.value; },
    getActiveFile: function () { return ide.tabs ? ide.tabs.activePath() : null; },
    getSelection: function () { return ide.editor && typeof ide.editor.selection === 'function' ? ide.editor.selection() : null; },
    getRecentErrors: function () { return ideContextState().recent_errors; }
  });

  if (ideSuggestList && baseUrl) {
    attachMentionAutocomplete({
      textarea: ideTask,
      listEl: ideSuggestList,
      suggestUrl: new URL('context/suggest/', baseUrl).toString(),
      getContextState: ideContextState,
      onPick: function () { if (controller) controller.refreshNow(); }
    });
  }

  if (controller) {
    ideTask.addEventListener('input', function () { controller.resetApproval(); controller.scheduleRefresh(); });
    document.addEventListener('kroncode:file', controller.scheduleRefresh);
    document.addEventListener('kroncode:markers', controller.scheduleRefresh);
    if (ide.editor && typeof ide.editor.onCursor === 'function') {
      ide.editor.onCursor(controller.scheduleRefresh);
    }
    var refreshBtn = document.getElementById('ide-context-refresh');
    if (refreshBtn) refreshBtn.addEventListener('click', controller.refreshNow);

    // Mantener el flujo nativo de envío del agente salvo cuando hay secretos pendientes de confirmar.
    var ideForm = ideTask.closest('form');
    if (ideForm) {
      ideForm.addEventListener('formdata', function (ev) {
        ev.formData.set('context', JSON.stringify(controller.getPayload()));
        controller.resetApproval();
      });
      ideForm.addEventListener('submit', function (ev) {
        var preview = controller.getLastPreview();
        if (preview && preview.pending_sensitive_confirmations && preview.pending_sensitive_confirmations.length) {
          ev.preventDefault();
          controller.confirmPendingSensitive().then(function () {
            // El usuario revisó los secretos en el diálogo; no auto-reenviamos sin su clic explícito.
          });
        }
      });
    }

    controller.scheduleRefresh();
  }
})();
