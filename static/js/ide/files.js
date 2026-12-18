/*
 * KronCode IDE — cliente de la API de archivos y diálogos que necesitan sus
 * respuestas. Publica `KronCode.ide.files`, `ask` y `askName`.
 */
(function () {
  'use strict';

  var ide = window.KronCode.ide;
  if (!ide) return;

  var body = document.getElementById('ide-body');
  var base = new URL('../', new URL(body.dataset.treeUrl, location.href));
  var token = document.querySelector('#ide-layout [name="csrfmiddlewaretoken"]').value;

  /* ------------------------------------------------------------------- API */
  /* Devuelve los datos, o falla con un Error que lleva `code` y los detalles de la API. */
  async function request(method, name, params) {
    var url = new URL(name + '/', base);
    var options = { method: method, headers: { Accept: 'application/json' } };
    if (method === 'GET') {
      url.search = new URLSearchParams(params);
    } else {
      options.headers['Content-Type'] = 'application/json';
      options.headers['X-CSRFToken'] = token;
      options.body = JSON.stringify(params);
    }
    var response;
    var data;
    try {
      response = await fetch(url, options);
      data = await response.json();
    } catch (e) {
      throw Object.assign(new Error('KronCode no respondió. Comprueba que siga abierto e inténtalo de nuevo.'), { code: 'network' });
    }
    if (!response.ok) throw Object.assign(new Error(data.error || 'No se pudo completar la operación.'), data);
    return data;
  }

  /* Ejecuta `operation(acknowledge)`. Si toca credenciales, avisa antes de repetirla. */
  async function guarded(operation) {
    try {
      return await operation(false);
    } catch (error) {
      if (error.code !== 'sensitive') throw error;
    }
    var answer = await ask({
      title: 'Archivo con credenciales',
      text: 'Este archivo puede contener claves o contraseñas. Está excluido del contexto de la IA: el agente y la búsqueda no lo leen.',
      actions: [{ value: 'continue', label: 'Continuar' }]
    });
    return answer ? operation(true) : null;
  }

  /* -------------------------------------------------------------- Diálogos */
  var askDialog = document.getElementById('ide-ask');
  var nameDialog = document.getElementById('ide-name');

  /* El evento `close` llega después de cerrar: si antes se abre otra pregunta,
     se responde aquí la anterior, y la nueva no atiende ese evento atrasado. */
  var settle = null;

  /* Resuelve con el `value` de la acción elegida, o null si se cancela. */
  function ask(options) {
    if (settle && !askDialog.open) settle();
    return new Promise(function (resolve) {
      var answer = null;
      function done() {
        askDialog.removeEventListener('close', onClose);
        settle = null;
        resolve(answer);
      }
      function onClose() { if (!askDialog.open) done(); }
      settle = done;
      askDialog.querySelector('h2').textContent = options.title;
      askDialog.querySelector('[data-ask-text]').textContent = options.text;
      askDialog.querySelector('[data-ask-actions]').replaceChildren.apply(
        askDialog.querySelector('[data-ask-actions]'),
        options.actions.map(function (action) {
          var button = document.createElement('button');
          button.type = 'button';
          button.className = 'btn' + (action.tone ? ' btn--' + action.tone : '');
          button.textContent = action.label;
          button.addEventListener('click', function () {
            answer = action.value;
            askDialog.close();
          });
          return button;
        })
      );
      askDialog.addEventListener('close', onClose);
      window.KronCode.openDialog('ide-ask');
    });
  }

  /* Pide una ruta. El diálogo sigue abierto, con el error, hasta que `submit` la acepte. Después llama a `done`. */
  function askName(options) {
    var form = nameDialog.querySelector('form');
    var input = form.querySelector('input');
    var problem = form.querySelector('.field__error');
    var button = form.querySelector('[type="submit"]');
    var busy = false;

    function fail(message) {
      problem.hidden = !message;
      problem.querySelector('span').textContent = message;
      if (message) input.setAttribute('aria-invalid', 'true');
      else input.removeAttribute('aria-invalid');
    }

    nameDialog.querySelector('h2').textContent = options.title;
    button.textContent = options.action;
    input.value = options.value;
    fail('');

    form.onsubmit = async function (e) {
      e.preventDefault();
      if (busy) return;
      var path = input.value.trim().replace(/\\/g, '/').replace(/^(\.?\/)+|\/+$/g, '');
      if (!path) {
        fail('Escribe un nombre.');
        input.focus();
        return;
      }
      busy = true;
      try {
        var result = await options.submit(path);
        if (result !== null) {
          nameDialog.close();
          options.done(path, result); // Con el diálogo cerrado ya se puede mover el foco.
        }
      } catch (error) {
        fail(error.message);
        input.focus();
      } finally {
        busy = false;
      }
    };
    window.KronCode.openDialog('ide-name');
    var name = options.value.lastIndexOf('/') + 1;
    var dot = options.value.lastIndexOf('.');
    input.setSelectionRange(name, dot > name ? dot : options.value.length);
  }

  ide.ask = ask;
  ide.askName = askName;
  ide.files = {
    guarded: guarded,
    tree: function (path) { return request('GET', 'tree', { path: path }); },
    paths: function () { return request('GET', 'paths', {}); },
    read: function (path, acknowledge) { return request('GET', 'file', { path: path, acknowledge: acknowledge }); },
    save: function (data) { return request('PUT', 'file', data); },
    create: function (data) { return request('POST', 'create', data); },
    rename: function (data) { return request('POST', 'rename', data); },
    remove: function (data) { return request('POST', 'delete', data); },
    search: function (params) { return request('GET', 'search', params); },
    replace: function (data) { return request('POST', 'replace', data); },
    contextSuggest: function (params) { return request('GET', 'context/suggest', params); },
    contextPreview: function (data) { return request('POST', 'context/preview', data); }
  };
})();
