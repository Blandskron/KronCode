/*
 * KronCode IDE — Panel de Problemas unificado.
 * Reúne diagnósticos vivos de Monaco Editor, fallos parseados de tests/tracebacks
 * y linters en la terminal/consola, y expone `KronCode.ide.problems` para futuros
 * clientes como el puente LSP.
 */
(function () {
  'use strict';

  var ide = window.KronCode.ide;
  var view = document.getElementById('ide-view-problems');
  var tab = document.getElementById('ide-tab-problems');
  if (!ide || !view || !tab) return;

  var KronCode = window.KronCode;
  var list = view.querySelector('[data-problems="list"]');
  var empty = view.querySelector('[data-problems="empty"]');
  var emptyText = empty.querySelector('p');
  var summary = view.querySelector('[data-problems="summary"]');
  var clearButton = view.querySelector('[data-problems="clear"]');
  var filterButtons = Array.from(view.querySelectorAll('[data-problems-filter]'));
  var root = (view.dataset.root || '').replace(/\\/g, '/').replace(/\/+$/, '');
  var windowsRoot = /^[A-Za-z]:\//.test(root);

  var MAX_CAPTURED = 200;
  var ANSI_RE = /\x1b(?:\[[0-9;?]*[A-Za-z]|\][^\x07\x1b]*(?:\x07|\x1b\\))/g;
  var TRACEBACK_RE = /^\s*File "([^"]+)", line (\d+)(?:, in .+)?$/;
  var PYTHON_EXC_RE = /^\s*(?:E\s+)?([A-Za-z_]\w*(?:Error|Exception|Warning|Failure))(?:\s*:\s*(.*))?$/;
  var CARET_RE = /^(\s*)\^+\s*$/;
  var TSC_RE = /^\s*((?:[A-Za-z]:)?[^\s()]+?\.[A-Za-z0-9_+-]+)\((\d+),(\d+)\):\s*(error|warning|info)\s+([A-Z]{1,5}\d{2,5})?\s*:?\s*(.+)$/i;
  var PYTEST_RE = /^\s*((?:[A-Za-z]:)?[^\s:]+?\.py):(\d+):\s*([A-Za-z_]\w*(?:Error|Exception|Warning|Failure))(?:\s*:\s*(.*))?$/;
  var LINTER_RE = /^\s*((?:[A-Za-z]:)?[^\s:()]+?\.[A-Za-z0-9_+-]+):(\d+)(?::(\d+))?:\s*(?:(error|warning|info|note|fatal)\b(?:\s*\[?[A-Za-z0-9_.-]+\]?)?\s*:?\s*|([A-Z]{1,5}\d{2,5})\b\s*:?\s*)(.+)$/i;

  var SEVERITY_ORDER = { error: 0, warning: 1, info: 2 };
  var SEVERITY_META = {
    error: { label: 'Error', icon: 'circle-alert', badge: 'badge--danger' },
    warning: { label: 'Advertencia', icon: 'triangle-alert', badge: 'badge--warning' },
    info: { label: 'Info', icon: 'info', badge: 'badge--info' }
  };

  var sources = new Map(); // fuente -> lista de problemas
  var streamBuffers = new Map(); // canal -> estado de parseo incremental
  var activeFilter = 'all';

  function relativePath(rawPath) {
    var clean = String(rawPath || '').trim().replace(/^['"]|['"]$/g, '').replace(/\\/g, '/');
    if (/^[A-Za-z]:\//.test(clean) || clean.startsWith('/')) {
      var inside = windowsRoot
        ? clean.toLowerCase().startsWith(root.toLowerCase() + '/')
        : clean.startsWith(root + '/');
      if (!inside) return null;
      clean = clean.slice(root.length + 1);
    }
    clean = clean.replace(/^(\.\/)+/, '');
    if (!clean || clean.split('/').some(function (part) {
      return part === '' || part === '..' || part.toLowerCase() === '.git';
    })) {
      return null;
    }
    return clean;
  }

  function normalizeItem(item, fallbackSource) {
    var path = relativePath(item.path);
    if (!path || !item.message) return null;
    var severity = SEVERITY_META[item.severity] ? item.severity : 'error';
    return {
      severity: severity,
      path: path,
      line: Math.max(1, Number(item.line) || 1),
      column: Math.max(1, Number(item.column) || 1),
      code: String(item.code || ''),
      message: String(item.message).trim(),
      source: String(item.source || fallbackSource || 'diagnóstico')
    };
  }

  function parseLines(lines, state, sourceName) {
    var found = [];

    function push(severity, rawPath, lineNo, colNo, message, code) {
      var normalized = normalizeItem({
        severity: severity,
        path: rawPath,
        line: lineNo,
        column: colNo,
        code: code,
        message: message,
        source: sourceName
      });
      if (normalized) found.push(normalized);
    }

    for (var i = 0; i < lines.length; i += 1) {
      var line = lines[i];
      var tb = TRACEBACK_RE.exec(line);
      if (tb) {
        var rel = relativePath(tb[1]);
        if (rel) {
          state.frame = { path: rel, line: Number(tb[2]) || 1, column: 1, snippetIndent: null };
        }
        continue;
      }

      if (state.frame) {
        if (state.frame.snippetIndent === null && line.trim() && !PYTHON_EXC_RE.test(line)) {
          state.frame.snippetIndent = line.length - line.trimStart().length;
          continue;
        }
        var caret = CARET_RE.exec(line);
        if (caret && state.frame.snippetIndent !== null) {
          state.frame.column = Math.max(1, caret[1].length - state.frame.snippetIndent + 1);
          continue;
        }
        var exc = PYTHON_EXC_RE.exec(line);
        if (exc) {
          var excName = exc[1];
          var detail = (exc[2] || '').trim();
          var text = detail ? (excName + ': ' + detail) : excName;
          push(excName.endsWith('Warning') ? 'warning' : 'error', state.frame.path, state.frame.line, state.frame.column, text, excName);
          state.frame = null;
          continue;
        }
        if (!line.trim()) state.frame = null;
      }

      var tsc = TSC_RE.exec(line);
      if (tsc) {
        var tscSev = tsc[4].toLowerCase();
        push(tscSev === 'warning' ? 'warning' : tscSev === 'info' ? 'info' : 'error', tsc[1], tsc[2], tsc[3], tsc[6], tsc[5] || '');
        continue;
      }

      var py = PYTEST_RE.exec(line);
      if (py) {
        var pyExc = py[3];
        var pyDetail = (py[4] || '').trim();
        push('error', py[1], py[2], 1, pyDetail ? (pyExc + ': ' + pyDetail) : pyExc, pyExc);
        continue;
      }

      var lint = LINTER_RE.exec(line);
      if (lint) {
        var rawSev = (lint[4] || '').toLowerCase();
        var lintCode = lint[5] || '';
        var sev = (rawSev === 'warning' || lintCode.startsWith('W')) ? 'warning'
          : (rawSev === 'info' || rawSev === 'note') ? 'info' : 'error';
        push(sev, lint[1], lint[2], lint[3] || 1, lint[6], lintCode);
      }
    }
    return found;
  }

  function parse(text, sourceName) {
    var clean = String(text || '').replace(ANSI_RE, '');
    return parseLines(clean.split(/\r?\n/), { frame: null }, sourceName || 'terminal');
  }

  function allProblems() {
    var seen = new Set();
    var merged = [];
    sources.forEach(function (items) {
      items.forEach(function (item) {
        var key = [item.severity, item.path, item.line, item.column, item.message].join('\u0000');
        if (seen.has(key)) return;
        seen.add(key);
        merged.push(item);
      });
    });
    merged.sort(function (a, b) {
      return (SEVERITY_ORDER[a.severity] - SEVERITY_ORDER[b.severity]) ||
        a.path.localeCompare(b.path) || (a.line - b.line) || (a.column - b.column);
    });
    return merged;
  }

  function hasCapturedSources() {
    var captured = false;
    sources.forEach(function (items, key) {
      if (key !== 'editor' && !key.startsWith('lsp') && items.length) captured = true;
    });
    return captured;
  }

  function paintTabCount(total) {
    if (!total) {
      tab.replaceChildren('Problemas');
      return;
    }
    var badge = document.createElement('span');
    badge.className = 'badge badge--mono';
    badge.dataset.problemsBadge = '';
    badge.textContent = String(total);
    tab.replaceChildren('Problemas ', badge);
  }

  function paint() {
    var all = allProblems();
    var errors = all.filter(function (item) { return item.severity === 'error'; }).length;
    var warnings = all.filter(function (item) { return item.severity === 'warning'; }).length;
    var visible = activeFilter === 'all' ? all : all.filter(function (item) { return item.severity === activeFilter; });

    paintTabCount(all.length);
    clearButton.disabled = !hasCapturedSources();

    if (!all.length) {
      summary.textContent = 'Sin problemas';
      list.replaceChildren();
      list.hidden = true;
      empty.hidden = false;
      emptyText.textContent = 'No hay problemas detectados en los archivos abiertos ni en las salidas recientes.';
      return;
    }

    var parts = [];
    if (errors) parts.push(errors + (errors === 1 ? ' error' : ' errores'));
    if (warnings) parts.push(warnings + (warnings === 1 ? ' advertencia' : ' advertencias'));
    if (!parts.length) parts.push(all.length + (all.length === 1 ? ' aviso' : ' avisos'));
    summary.textContent = parts.join(', ');

    if (!visible.length) {
      list.replaceChildren();
      list.hidden = true;
      empty.hidden = false;
      emptyText.textContent = 'Ningún problema coincide con este filtro.';
      return;
    }

    empty.hidden = true;
    list.hidden = false;
    list.replaceChildren.apply(list, visible.map(function (item) {
      var meta = SEVERITY_META[item.severity];
      var li = document.createElement('li');
      var button = document.createElement('button');
      var badge = document.createElement('span');
      var message = document.createElement('span');
      var location = document.createElement('span');

      button.type = 'button';
      button.className = 'ide__problem';
      button.dataset.problemPath = item.path;
      button.dataset.problemLine = String(item.line);
      button.dataset.problemCol = String(item.column);

      badge.className = 'badge ' + meta.badge;
      badge.append(KronCode.icon(meta.icon, 'sm'), meta.label);

      message.className = 'ide__problem-msg';
      message.textContent = item.message + (item.code && !item.message.startsWith(item.code) ? ' [' + item.code + ']' : '');

      location.className = 'ide__problem-loc';
      location.textContent = item.path + ':' + item.line + ':' + item.column + ' · ' + item.source;

      button.append(badge, message, location);
      li.append(button);
      return li;
    }));
  }

  function setSource(source, items) {
    var normalized = (items || []).map(function (item) {
      return normalizeItem(item, source);
    }).filter(Boolean);
    if (normalized.length) sources.set(source, normalized);
    else sources.delete(source);
    paint();
  }

  function appendCaptured(source, found) {
    if (!found.length) return;
    var current = (sources.get(source) || []).concat(found);
    if (current.length > MAX_CAPTURED) current = current.slice(current.length - MAX_CAPTURED);
    sources.set(source, current);
    paint();
  }

  function ingest(text, source) {
    var name = source || 'terminal';
    var found = parse(text, name);
    appendCaptured(name, found);
    return found;
  }

  function ingestChunk(channel, chunk) {
    var state = streamBuffers.get(channel);
    if (!state) {
      state = { carry: '', frame: null };
      streamBuffers.set(channel, state);
    }
    var combined = state.carry + String(chunk || '').replace(ANSI_RE, '');
    var lines = combined.split(/\r?\n/);
    state.carry = lines.pop() || '';
    if (!lines.length) return;
    var label = channel.startsWith('terminal') ? 'terminal' : channel;
    var found = parseLines(lines, state, label);
    appendCaptured(channel, found);
  }

  function clear(source) {
    if (source) {
      sources.delete(source);
      streamBuffers.delete(source);
    } else {
      Array.from(sources.keys()).forEach(function (key) {
        if (key !== 'editor' && !key.startsWith('lsp')) sources.delete(key);
      });
      streamBuffers.clear();
    }
    paint();
  }

  filterButtons.forEach(function (button) {
    button.addEventListener('click', function () {
      activeFilter = button.dataset.problemsFilter;
      filterButtons.forEach(function (other) {
        other.setAttribute('aria-pressed', String(other === button));
      });
      paint();
    });
  });

  clearButton.addEventListener('click', function () {
    clear();
    KronCode.announce('Problemas capturados limpiados.');
  });

  list.addEventListener('click', function (e) {
    var target = e.target.closest('[data-problem-path]');
    if (!target) return;
    ide.showEditor();
    ide.tabs.open(
      target.dataset.problemPath,
      Number(target.dataset.problemLine) || 1,
      Number(target.dataset.problemCol) || 1
    );
  });

  document.addEventListener('kroncode:markers', function (e) {
    setSource('editor', e.detail || []);
  });

  paint();

  ide.problems = {
    set: setSource,
    clear: clear,
    parse: parse,
    ingest: ingest,
    ingestChunk: ingestChunk,
    list: allProblems,
    count: function () { return allProblems().length; }
  };
})();
