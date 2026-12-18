/*
 * KronCode IDE — Panel Agéntico. Crea sesiones con su modo, muestra en vivo las
 * fases, el consumo, el plan y los pasos, y permite aprobar, rechazar con
 * comentario, detener, ver un cambio en el Diff Editor y restaurar archivos.
 *
 * Lee el estado con `GET /api/agents/sessions/<id>/` y lo actualiza con los
 * eventos SSE de `/agents/<id>/events/`. Si el agente escribe o se restaura un
 * archivo, las pestañas sin cambios propios se recargan desde el disco; las que
 * tienen cambios sin guardar los conservan y avisan del conflicto al guardar.
 * Todo texto del agente o de una herramienta se pinta con `textContent`.
 */
(function () {
  'use strict';

  var KronCode = window.KronCode;
  var ide = KronCode.ide;
  if (!ide || !ide.planViewer) return;

  var root = document.getElementById('agent-panel');
  if (!root) return;

  var el = ide.planViewer.el;
  var form = document.getElementById('agent-form');
  var api = root.dataset.api;
  var csrf = document.querySelector('#ide-layout [name="csrfmiddlewaretoken"]').value;
  var FILE_TOOLS = new Set(['create_file', 'apply_patch', 'delete_file', 'replace_file_content']);
  var FINISHED = ['completed', 'failed', 'cancelled'];
  var ACTIVE = ['queued', 'running'];
  var REFRESH_EVENTS = ['phase_changed', 'plan_updated', 'tool_proposed', 'tool_executed', 'validation_result',
    'step_approved', 'step_rejected', 'session_status', 'session_completed', 'budget_exceeded',
    'workspace_busy', 'session_rolled_back', 'plan_executed'];
  var STATUS_TONES = {
    queued: 'info', running: 'info', waiting_approval: 'warning', paused_recoverable: 'warning',
    paused_budget: 'warning', completed: 'success', failed: 'danger', cancelled: ''
  };
  var STEP_TONES = { proposed: 'warning', approved: 'info', executing: 'info', rejected: 'danger', failed: 'danger' };

  var session = null;
  var source = null;
  var refreshTimer = null;
  var composing = false;
  var cards = new Map(); // id del paso → { key, li }
  var opened = new Set();

  function part(name) { return root.querySelector('[data-agent="' + name + '"]'); }
  function baseName(path) { return path.slice(path.lastIndexOf('/') + 1); }
  function fail(error) { KronCode.toast(error.message, 'error'); }
  function isActive() { return session && ACTIVE.includes(session.status); }

  /* ------------------------------------------------------------------- API */
  async function call(method, url, body) {
    var options = { method: method, headers: { Accept: 'application/json' } };
    if (method !== 'GET') {
      options.headers['Content-Type'] = 'application/json';
      options.headers['X-CSRFToken'] = csrf;
      options.body = JSON.stringify(body || {});
    }
    var response;
    var data;
    try {
      response = await fetch(url, options);
      data = await response.json();
    } catch (e) {
      throw new Error('KronCode no respondió. Comprueba que siga abierto e inténtalo de nuevo.');
    }
    if (!response.ok) throw Object.assign(new Error(data.error || 'No se pudo completar la operación.'), data);
    return data;
  }

  function url(id, action) { return api + id + '/' + (action ? action + '/' : ''); }

  async function act(action, body, button) {
    if (button) { button.disabled = true; button.setAttribute('aria-busy', 'true'); }
    try {
      var data = await call('POST', url(session.id, action), body);
      if (data.session) show(data.session);
      else scheduleRefresh();
      return data;
    } catch (error) {
      if (error.session) show(error.session);
      throw error;
    } finally {
      if (button && button.isConnected) { button.disabled = false; button.removeAttribute('aria-busy'); }
    }
  }

  /* ----------------------------------------------------- Archivos del editor */
  function syncFiles(paths) {
    var unique = Array.from(new Set(paths.filter(Boolean)));
    if (!unique.length) return;
    if (ide.tabs) ide.tabs.syncReplaced(unique.map(function (path) { return { path: path }; }));
    if (ide.explorer && ide.explorer.refresh) ide.explorer.refresh();
  }

  function unsaved(paths) { return ide.tabs ? ide.tabs.unsavedPaths(paths) : []; }

  /* ------------------------------------------------------------------- SSE */
  function disconnect() {
    if (source) source.close();
    source = null;
  }

  function scheduleRefresh() {
    clearTimeout(refreshTimer);
    refreshTimer = setTimeout(function () {
      if (!session) return;
      call('GET', url(session.id)).then(function (data) {
        if (session && data.session.id === session.id) show(data.session, true);
      }).catch(function () { /* el próximo evento lo intenta de nuevo */ });
    }, 150);
  }

  function connect() {
    if (!session || source) return;
    var id = session.id;
    source = new EventSource('/agents/' + id + '/events/?after=' + session.last_event);
    source.addEventListener('thought_delta', function (e) {
      var live = part('live');
      var text = (live.textContent + JSON.parse(e.data).delta).slice(-600);
      live.textContent = text;
      live.hidden = false;
    });
    source.addEventListener('tool_executed', function (e) {
      var data = JSON.parse(e.data);
      if (data.ok && FILE_TOOLS.has(data.tool) && data.args) syncFiles([data.args.filepath]);
    });
    source.addEventListener('session_rolled_back', function (e) { syncFiles(JSON.parse(e.data).files || []); });
    REFRESH_EVENTS.forEach(function (kind) { source.addEventListener(kind, scheduleRefresh); });
    source.addEventListener('idle', function () {
      disconnect();
      scheduleRefresh();
    });
  }

  /* --------------------------------------------------------------- Pintado */
  function badge(text, tone, iconName) {
    return el('span', { className: 'badge' + (tone ? ' badge--' + tone : '') }, [iconName ? KronCode.icon(iconName, 'sm') : null, text]);
  }

  function button(label, options) {
    var node = el('button', { type: 'button', className: 'btn btn--sm' + (options.tone ? ' btn--' + options.tone : '') },
      [options.icon ? KronCode.icon(options.icon, 'sm') : null, label]);
    node.addEventListener('click', function () { options.action(node).catch(fail); });
    return node;
  }

  function paintHeader() {
    part('title').textContent = 'Sesión ' + session.id;
    var status = part('status');
    status.className = 'badge' + (STATUS_TONES[session.status] ? ' badge--' + STATUS_TONES[session.status] : '');
    status.textContent = session.status_label;
    part('task').textContent = session.task;
    part('mode').textContent = 'Modo ' + session.mode_label;
    part('detail').href = session.detail_url;
    part('stop').hidden = !session.actions.stop;
  }

  function paintPhases() {
    var list = part('phases');
    var current = session.phases.findIndex(function (phase) { return phase.value === session.phase; });
    var done = session.status === 'completed';
    list.replaceChildren.apply(list, session.phases.map(function (phase, index) {
      var state = index < current || (done && index === current) ? 'done' : index === current ? 'current' : 'todo';
      var item = el('li', { className: 'agent-phase', 'data-state': state, 'aria-current': state === 'current' ? 'step' : null }, [
        el('span', { className: 'agent-phase__mark', 'aria-hidden': 'true' }),
        el('span', { text: phase.label })
      ]);
      if (state === 'done') item.append(el('span', { className: 'sr-only', text: ' (hecha)' }));
      return item;
    }));
  }

  function meter(label, value, max, text) {
    var full = max !== null && value >= max;
    var attrs = { className: 'meter' + (full ? ' meter--danger' : ''), max: String(max || 1), value: String(Math.min(value, max || 1)), 'aria-label': label };
    return el('div', { className: 'agent-budget__row' }, [
      el('span', { className: 'agent-budget__label', text: label }),
      el('span', { className: 'agent-budget__value num', text: text }),
      max === null ? null : el('progress', attrs)
    ]);
  }

  function paintBudget() {
    var usage = session.usage;
    var nf = new Intl.NumberFormat('es');
    var box = part('budget');
    box.replaceChildren(
      meter('Iteraciones', usage.iterations[0], usage.iterations[1], usage.iterations[0] + ' de ' + usage.iterations[1]),
      meter('Tokens', usage.tokens[0], usage.tokens[1], nf.format(usage.tokens[0]) + ' de ' + nf.format(usage.tokens[1])),
      meter('Costo', usage.cost_usd[0], usage.cost_usd[1],
        usage.cost_usd[0].toFixed(4) + ' USD' + (usage.cost_usd[1] === null ? ', sin límite' : ' de ' + usage.cost_usd[1].toFixed(2))),
      meter('Tiempo activo', usage.seconds[0], usage.seconds[1], Math.round(usage.seconds[0]) + ' s de ' + usage.seconds[1] + ' s')
    );
  }

  function callout(tone, iconName, title, text, actions) {
    return el('div', { className: 'callout callout--' + tone }, [
      KronCode.icon(iconName),
      el('div', { className: 'callout__body' }, [
        el('p', { className: 'callout__title', text: title }),
        text ? el('p', { text: text }) : null,
        actions && actions.length ? el('div', { className: 'callout__actions' }, actions) : null
      ])
    ]);
  }

  function rollbackButton(label) {
    return button(label, { icon: 'trash-2', action: function (node) { return restore(null, node); } });
  }

  function paintCallout() {
    var box = part('callout');
    var actions = session.actions;
    var waiting = session.steps.filter(function (step) { return step.approvable; });
    var node = null;
    switch (session.status) {
      case 'queued':
      case 'running':
        node = callout('info', 'loader-circle', session.status === 'queued' ? 'En cola' : 'El agente está trabajando',
          'Los pasos aparecen aquí a medida que avanza.');
        node.firstChild.classList.add('icon--spin');
        break;
      case 'waiting_approval':
        node = callout('warning', 'shield', 'El agente espera tu aprobación',
          waiting.length ? 'Revisa el paso pendiente y apruébalo o recházalo con un comentario.' : null);
        break;
      case 'paused_budget':
        node = callout('warning', 'triangle-alert', 'Límite alcanzado: ' + session.pause_label.toLowerCase(),
          session.pause_reason === 'loop' ? 'Repetía la misma acción con el mismo resultado. Revisa los últimos pasos antes de seguir.'
            : 'El agente se detuvo antes de superarlo.', [
            button('Ampliar presupuesto y reanudar', { tone: 'primary', icon: 'play', action: function (b) { return act('extend', {}, b); } }),
            actions.rollback ? rollbackButton('Revertir y cerrar') : null
          ].filter(Boolean));
        break;
      case 'paused_recoverable':
        node = callout('warning', 'triangle-alert', 'Sesión en pausa',
          'KronCode se cerró mientras trabajaba. Ningún cambio se aplica sin tu aprobación.',
          [button('Reanudar la sesión', { icon: 'play', action: function (b) { return act('resume', {}, b); } })]);
        break;
      case 'completed':
        node = callout('success', 'circle-check', 'Sesión terminada', null, actions.rollback ? [rollbackButton('Revertir los cambios')] : []);
        break;
      case 'failed':
        node = callout('danger', 'circle-alert', 'La sesión terminó con error', 'El último paso explica el motivo.',
          actions.rollback ? [rollbackButton('Revertir los cambios')] : []);
        break;
      case 'cancelled':
        node = callout('info', 'info', 'Sesión detenida',
          actions.rollback ? 'Los cambios que aplicó el agente siguen en los archivos.' : null,
          actions.rollback ? [rollbackButton('Revertir los cambios')] : []);
        break;
    }
    box.replaceChildren.apply(box, node ? [node] : []);
  }

  function codeBlock(name, text, diff) {
    var pre = el('pre', { className: 'output', tabindex: '0', role: 'region', 'aria-label': name, text: text });
    if (diff) pre.dataset.diff = '';
    return el('div', { className: 'code-block' }, [
      el('div', { className: 'code-block__head' }, [el('span', { className: 'code-block__name', text: name })]),
      pre
    ]);
  }

  function stepIcon(step) {
    if (step.status === 'proposed') return 'triangle-alert';
    if (step.status === 'rejected') return 'x';
    if (step.status === 'failed') return 'circle-alert';
    return step.tool ? 'wrench' : 'sparkles';
  }

  function stepCard(step, number) {
    var details = el('details', { className: 'agent-step', open: step.approvable || opened.has(step.id) });
    details.addEventListener('toggle', function () {
      if (details.open) opened.add(step.id);
      else opened.delete(step.id);
    });
    var tone = STEP_TONES[step.status];
    details.append(el('summary', { className: 'agent-step__summary' }, [
      el('span', { className: 'agent-step__mark' + (step.status === 'proposed' ? ' agent-step__mark--pending' : '') }, [KronCode.icon(stepIcon(step), 'sm')]),
      el('span', { className: 'agent-step__title', text: 'Paso ' + number }),
      step.tool ? el('span', { className: 'badge badge--mono truncate', text: step.tool }) : null,
      step.status !== 'done' ? badge(step.status_label, tone) : null
    ]));

    var body = el('div', { className: 'agent-step__body stack stack-3' }, [
      step.thought ? el('p', { className: 'agent-step__text', text: step.thought }) : null,
      step.status === 'rejected' ? el('p', { className: 'agent-step__text', text: 'Motivo del rechazo: ' + (step.feedback || 'sin comentario') }) : null,
      step.args ? codeBlock('Argumentos del paso ' + number, JSON.stringify(step.args, null, 2)) : null,
      step.result ? codeBlock((step.status === 'proposed' || step.status === 'rejected' ? 'Vista previa, sin aplicar' : 'Resultado') + ' del paso ' + number, step.result, true) : null
    ]);

    var tools = [];
    if (step.reviewable) {
      tools.push(button(step.status === 'proposed' ? 'Ver el cambio en el editor' : 'Ver el cambio aplicado',
        { icon: 'file-text', action: function () { return review(step); } }));
    }
    if (step.restorable) {
      tools.push(button('Restaurar hasta este checkpoint', { icon: 'trash-2', action: function (node) { return restore(step, node, number); } }));
    }
    if (tools.length) body.append(el('div', { className: 'row row--wrap' }, tools));
    if (step.approvable) body.append(approval(step, number));
    details.append(body);
    KronCode.paintDiffs(details);
    return el('li', {}, [details]);
  }

  function approval(step, number) {
    var id = 'agent-reject-' + step.id;
    var feedback = el('textarea', { id: id, rows: '2', maxlength: '4000', 'aria-describedby': id + '-hint' });
    return el('div', { className: 'agent-approval stack stack-3' }, [
      el('div', { className: 'row row--wrap' }, [
        button('Aprobar paso ' + number, { tone: 'primary', icon: 'check', action: function (node) { return approve(step, node); } })
      ]),
      el('div', { className: 'field' }, [
        el('label', { for: id, text: 'Comentario para el agente' }),
        feedback,
        el('p', { className: 'field__hint', id: id + '-hint', text: 'Si rechazas, el paso no se aplica y el agente replanifica con tu comentario.' })
      ]),
      el('div', { className: 'row row--wrap' }, [
        button('Rechazar con comentario', { icon: 'x', action: function (node) {
          return act('reject', { step_id: step.id, feedback: feedback.value }, node);
        } })
      ])
    ]);
  }

  function paintSteps() {
    var list = part('steps');
    var seen = new Set();
    var nodes = session.steps.map(function (step, index) {
      var key = JSON.stringify(step);
      var card = cards.get(step.id);
      if (!card || card.key !== key) {
        card = { key: key, li: stepCard(step, index + 1) };
        cards.set(step.id, card);
      }
      seen.add(step.id);
      return card.li;
    });
    cards.forEach(function (card, id) { if (!seen.has(id)) cards.delete(id); });
    list.replaceChildren.apply(list, nodes);
    part('no-steps').hidden = nodes.length > 0;
  }

  function paintForm() {
    var hasSession = Boolean(session);
    var busy = hasSession && !FINISHED.includes(session.status);
    var showForm = !busy || composing;
    form.hidden = !showForm;
    part('context').hidden = !showForm;
    part('new').hidden = showForm;
    var approvable = hasSession && session.steps.some(function (step) { return step.approvable; });
    // Una sola acción principal: la del paso, el límite o el plan, si la hay.
    var other = approvable || (hasSession && (session.status === 'paused_budget' || session.actions.execute_plan));
    part('start').classList.toggle('btn--primary', !other);
  }

  function show(next, fromEvent) {
    var changed = !session || session.id !== next.id;
    if (changed) {
      disconnect();
      cards.clear();
      opened.clear();
      part('live').textContent = '';
      part('live').hidden = true;
    }
    session = next;
    part('session').hidden = false;
    var fallback = part('fallback');
    if (fallback) fallback.hidden = true;
    if (!isActive()) part('live').hidden = true;
    paintHeader();
    paintPhases();
    paintBudget();
    paintCallout();
    ide.planViewer.render(part('plan-body'), session, { save: savePlan, execute: executePlan });
    part('plan').hidden = !session.plan;
    paintSteps();
    paintForm();
    if (!fromEvent || isActive()) connect();
  }

  async function load(id) {
    var data = await call('GET', url(id));
    show(data.session);
  }

  /* ------------------------------------------------------------- Acciones */
  async function approve(step, node) {
    var dirty = step.path ? unsaved([step.path]) : [];
    if (dirty.length && !await ide.ask({
      title: 'Cambios sin guardar',
      text: '«' + baseName(step.path) + '» tiene cambios sin guardar en el editor. Si apruebas, el agente escribe en el disco y tu pestaña conserva tus cambios; al guardarla, KronCode te mostrará el conflicto.',
      actions: [{ value: 'approve', label: 'Aprobar igualmente', tone: 'primary' }]
    })) return;
    await act('approve', { step_id: step.id }, node);
    KronCode.announce('Paso aprobado. El agente continúa.');
  }

  async function review(step) {
    var data = await call('GET', url(session.id, 'steps/' + step.id + '/change'));
    var name = baseName(data.path);
    await ide.diff.open({
      key: 'agent:' + session.id + ':' + step.id + ':' + (data.applied ? 'applied' : 'proposed'),
      path: data.path,
      title: name + (data.applied ? ' (cambio del agente)' : ' (propuesta del agente)'),
      original: data.original,
      originalLabel: data.applied ? 'Antes del agente' : data.created ? 'Archivo nuevo' : 'En el disco',
      modified: data.modified,
      modifiedLabel: data.applied ? 'Después del agente' : data.deleted ? 'Eliminado' : 'Propuesta'
    });
    // En una ventana estrecha el panel ocupa el sitio del editor: se cierra para ver la comparación.
    if (!document.getElementById('ide-center').getClientRects().length) document.querySelector('[data-ide-toggle="aside"]').click();
    if (data.stale) KronCode.toast('«' + name + '» cambió desde la propuesta. Si apruebas, el paso fallará sin escribir; recházalo para que el agente lo proponga de nuevo.', 'warning');
  }

  async function restore(step, node, number) {
    var dirty = unsaved(session.files);
    var text = (step
      ? 'Se restauran los archivos que cambió el agente desde el paso ' + number + ', incluido.'
      : 'Se restauran todos los archivos que cambió el agente en esta sesión y la sesión se cierra.')
      + ' Si alguno cambió después, no se restaura nada.'
      + (dirty.length ? ' Tienes cambios sin guardar en ' + dirty.map(baseName).join(', ') + ': esas pestañas no se recargan.' : '');
    if (!await ide.ask({
      title: step ? 'Restaurar hasta este checkpoint' : 'Revertir los cambios del agente',
      text: text,
      actions: [{ value: 'restore', label: step ? 'Restaurar' : 'Revertir y cerrar', tone: 'danger' }]
    })) return;
    try {
      var data = await act('rollback', step ? { step_id: step.id } : {}, node);
      syncFiles(data.restored || []);
      var count = data.restored ? data.restored.length : 0;
      KronCode.toast(count === 1 ? 'Se restauró 1 archivo.' : count ? 'Se restauraron ' + count + ' archivos.' : 'No había cambios que restaurar.', 'success');
    } catch (error) {
      if (!error.conflicts) throw error;
      KronCode.toast('No se restauró nada. Cambiaron después del agente: '
        + error.conflicts.map(function (item) { return item.path; }).join(', ') + '. Revísalos y vuelve a intentarlo.', 'error');
    }
  }

  async function savePlan(plan) {
    await act('plan', plan);
    KronCode.toast('Plan guardado.', 'success');
  }

  async function executePlan(plan, comment) {
    var data = await call('POST', url(session.id, 'plan/execute'), Object.assign({ comment: comment }, plan));
    show(data.session);
    KronCode.toast('La sesión ' + data.session.id + ' ejecuta el plan en modo Agent.', 'success');
  }

  /* --------------------------------------------------------------- Eventos */
  part('stop').addEventListener('click', function () {
    var node = part('stop');
    act('cancel', {}, node).then(function () {
      KronCode.announce('Sesión detenida.');
    }).catch(fail);
  });

  part('new').addEventListener('click', function () {
    composing = true;
    paintForm();
    document.getElementById('ide-task').focus();
  });

  form.addEventListener('submit', async function (e) {
    if (e.defaultPrevented) return;
    e.preventDefault();
    var error = part('form-error');
    var start = part('start');
    var data = new FormData(form); // Dispara `formdata`: el inspector añade el contexto.
    var context = {};
    try { context = JSON.parse(data.get('context') || '{}'); } catch (ignored) { /* sin contexto */ }
    error.hidden = true;
    start.disabled = true;
    start.setAttribute('aria-busy', 'true');
    try {
      var created = await call('POST', api, {
        workspace_id: data.get('workspace_id'), task_description: data.get('task_description'),
        mode: data.get('mode'), context: context
      });
      document.getElementById('ide-task').value = '';
      composing = false;
      show(created.session);
      KronCode.announce('Tarea iniciada en la sesión ' + created.session.id + '.');
    } catch (failure) {
      error.lastChild.textContent = failure.message;
      error.hidden = false;
    } finally {
      start.disabled = false;
      start.removeAttribute('aria-busy');
    }
  });

  /* Las tareas de la vista Agente se abren en el panel. */
  document.addEventListener('click', function (e) {
    var link = e.target.closest('[data-agent-open]');
    if (!link || e.button !== 0 || e.ctrlKey || e.metaKey || e.shiftKey) return;
    e.preventDefault();
    var aside = document.getElementById('ide-aside');
    if (aside.hidden) document.querySelector('[data-ide-toggle="aside"]').click();
    load(Number(link.dataset.agentOpen)).then(function () { part('title').focus(); }).catch(fail);
  });

  window.addEventListener('pagehide', disconnect);
  part('title').tabIndex = -1;
  if (root.dataset.session) load(Number(root.dataset.session)).catch(fail);
  else paintForm();

  ide.agent = { load: load, current: function () { return session; } };
})();
