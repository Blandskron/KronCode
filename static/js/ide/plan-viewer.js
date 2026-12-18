/*
 * KronCode IDE — visor del plan del agente. Publica `KronCode.ide.planViewer`.
 *
 * `render(container, session, handlers)` pinta el plan. Si la sesión ya no está
 * trabajando, el objetivo y los pasos se editan, y en una sesión Plan se añade un
 * comentario y se ejecuta con Agent. Todo el texto va con `textContent`.
 * `handlers.save(plan)` y `handlers.execute(plan, comment)` devuelven promesas.
 */
(function () {
  'use strict';

  var ide = window.KronCode.ide;
  if (!ide) return;

  var KronCode = window.KronCode;

  /* Crea un elemento con atributos y nodos o textos hijos. */
  function el(tag, attrs, children) {
    var node = document.createElement(tag);
    Object.keys(attrs || {}).forEach(function (key) {
      var value = attrs[key];
      if (value === false || value === null || value === undefined) return;
      if (key === 'text') node.textContent = value;
      else if (key === 'className') node.className = value;
      else if (key === 'value') node.value = value;
      else if (key in node && typeof value !== 'string') node[key] = value;
      else node.setAttribute(key, value === true ? '' : value);
    });
    (children || []).forEach(function (child) {
      if (child === null || child === undefined || child === false) return;
      node.append(child);
    });
    return node;
  }

  function field(id, label, value, hint, rows) {
    var hintId = id + '-hint';
    return el('div', { className: 'field' }, [
      el('label', { for: id, text: label }),
      el('textarea', { id: id, rows: String(rows || 3), 'aria-describedby': hint ? hintId : null, value: value }),
      hint ? el('p', { className: 'field__hint', id: hintId, text: hint }) : null
    ]);
  }

  function readOnly(plan) {
    return el('div', { className: 'stack stack-2' }, [
      el('p', { className: 'agent-plan__objective', text: plan.objective }),
      el('ol', { className: 'agent-plan__steps' }, plan.steps.map(function (step) { return el('li', { text: step }); }))
    ]);
  }

  function editable(container, session, handlers) {
    var plan = session.plan;
    var executable = session.actions.execute_plan;
    var error = el('p', { className: 'field__error', role: 'alert', hidden: true }, [KronCode.icon('circle-alert', 'sm'), el('span')]);
    var form = el('form', { className: 'stack stack-3', novalidate: true, 'aria-label': 'Editar el plan' }, [
      field('agent-plan-objective', 'Objetivo', plan.objective, null, 2),
      field('agent-plan-steps', 'Pasos', plan.steps.join('\n'), 'Un paso por línea.', Math.min(10, plan.steps.length + 1)),
      executable ? field('agent-plan-comment', 'Comentario para el agente', '', 'Opcional. Lo recibe junto con el plan al ejecutarlo.', 2) : null,
      error,
      el('div', { className: 'row row--wrap' }, [
        el('button', { type: 'submit', className: 'btn btn--sm', 'data-plan': 'save', text: 'Guardar el plan' }),
        executable ? el('button', { type: 'submit', className: 'btn btn--sm btn--primary', 'data-plan': 'execute', text: 'Ejecutar con Agent' }) : null
      ])
    ]);
    var value = function (id) { return form.querySelector('#' + id).value; };

    form.addEventListener('input', function () { container.dataset.dirty = '1'; });
    form.addEventListener('submit', async function (e) {
      e.preventDefault();
      var button = e.submitter;
      var next = {
        objective: value('agent-plan-objective').trim(),
        steps: value('agent-plan-steps').split('\n').map(function (line) { return line.trim(); }).filter(Boolean)
      };
      error.hidden = true;
      if (!next.objective || !next.steps.length) {
        error.lastChild.textContent = 'Escribe el objetivo y al menos un paso.';
        error.hidden = false;
        return;
      }
      button.setAttribute('aria-busy', 'true');
      form.querySelectorAll('button').forEach(function (item) { item.disabled = true; });
      try {
        if (button.dataset.plan === 'execute') await handlers.execute(next, executable ? value('agent-plan-comment') : '');
        else await handlers.save(next);
        delete container.dataset.dirty;
      } catch (failure) {
        error.lastChild.textContent = failure.message;
        error.hidden = false;
      } finally {
        button.removeAttribute('aria-busy');
        form.querySelectorAll('button').forEach(function (item) { item.disabled = false; });
      }
    });
    return form;
  }

  function render(container, session, handlers) {
    var plan = session.plan;
    var editing = Boolean(plan) && session.actions.edit_plan;
    var key = JSON.stringify([session.id, plan, editing, session.actions.execute_plan]);
    // No se pisa lo que la persona está escribiendo.
    if (container.dataset.key === key || (container.dataset.dirty && container.dataset.session === String(session.id))) return;
    container.dataset.key = key;
    container.dataset.session = String(session.id);
    delete container.dataset.dirty;
    container.replaceChildren();
    if (!plan) return;
    container.append(editing ? editable(container, session, handlers) : readOnly(plan));
  }

  ide.planViewer = { render: render, el: el };
})();
