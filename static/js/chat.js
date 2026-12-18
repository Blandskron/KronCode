/*
 * KronCode — conversación: Markdown saneado, respuesta en streaming, redacción
 * y herramientas por mensaje. Degrada a texto plano si no se puede sanear.
 */
(function () {
  'use strict';

  var cfgEl = document.getElementById('chat-config');
  if (!cfgEl) return;
  var CFG = JSON.parse(cfgEl.textContent);

  var transcript = document.getElementById('transcript');
  var turns = document.getElementById('turns');
  var form = document.getElementById('composer');
  var input = document.getElementById('composer-input');
  var sendBtn = document.getElementById('send-btn');
  var hint = document.getElementById('composer-hint');

  var idleHint = Array.from(hint.childNodes);

  var controller = null;
  var streaming = false;
  var requestId = null;

  /* ------------------------------------------------------------- Utilidades */
  function csrfToken() {
    var m = document.cookie.match(/(?:^|;\s*)csrftoken=([^;]*)/);
    return m ? decodeURIComponent(m[1]) : '';
  }

  function iconButton(name, label) {
    var button = document.createElement('button');
    button.type = 'button';
    button.className = 'icon-btn icon-btn--sm';
    button.title = label;
    button.setAttribute('aria-label', label);
    button.appendChild(window.KronCode.icon(name, 'sm'));
    return button;
  }

  var markdownTags = [
    'a', 'blockquote', 'br', 'code', 'del', 'em', 'h1', 'h2', 'h3', 'h4', 'h5', 'h6', 'hr',
    'input', 'li', 'ol', 'p', 'pre', 's', 'strong', 'table', 'tbody', 'td', 'th', 'thead', 'tr', 'ul'
  ];

  function sanitizeHtml(dirty, tags, attributes) {
    var purifier = window.DOMPurify;
    if (!purifier || !purifier.isSupported || typeof purifier.sanitize !== 'function') return null;
    try {
      var fragment = purifier.sanitize(dirty, {
        ALLOWED_TAGS: tags,
        ALLOWED_ATTR: attributes,
        ALLOW_DATA_ATTR: false,
        ALLOW_ARIA_ATTR: false,
        RETURN_DOM_FRAGMENT: true
      });
      return fragment instanceof DocumentFragment ? fragment : null;
    } catch (e) {
      return null;
    }
  }

  function renderMarkdown(md) {
    if (!window.marked || typeof window.marked.parse !== 'function') return null;
    var dirty;
    try {
      dirty = window.marked.parse(md, { breaks: true, gfm: true, async: false });
    } catch (e) {
      return null;
    }
    var fragment = sanitizeHtml(dirty, markdownTags, [
      'href', 'title', 'class', 'start', 'align', 'type', 'checked', 'disabled'
    ]);
    if (!fragment) return null;

    fragment.querySelectorAll('[class]').forEach(function (element) {
      var languages = element.matches('code')
        ? Array.from(element.classList).filter(function (name) { return /^language-[\w+#.-]+$/i.test(name); })
        : [];
      if (languages.length) {
        element.className = languages.join(' ');
      } else {
        element.removeAttribute('class');
      }
    });
    fragment.querySelectorAll('input').forEach(function (input) {
      if (input.type !== 'checkbox' || !input.disabled) input.remove();
    });
    fragment.querySelectorAll('a[href]').forEach(function (link) {
      try {
        var protocol = new URL(link.getAttribute('href'), document.baseURI).protocol;
        if (protocol === 'http:' || protocol === 'https:' || protocol === 'mailto:') return;
      } catch (e) {
        // Invalid destinations become plain labels.
      }
      link.removeAttribute('href');
    });
    return fragment;
  }

  /* --------------------------------------------------- Chrome de los bloques */
  function decorateCode(scope) {
    scope.querySelectorAll('pre > code').forEach(function (code) {
      var pre = code.parentElement;
      if (pre.parentElement && pre.parentElement.classList.contains('code-block')) return;

      var lang = '';
      code.classList.forEach(function (c) {
        if (c.indexOf('language-') === 0) lang = c.slice(9);
      });

      if (window.hljs) {
        try {
          var result = lang && window.hljs.getLanguage(lang)
            ? window.hljs.highlight(code.textContent, { language: lang })
            : window.hljs.highlightAuto(code.textContent);
          var highlighted = sanitizeHtml(result.value, ['span'], ['class']);
          if (highlighted) {
            code.replaceChildren(highlighted);
            code.classList.add('hljs');
            lang = lang || result.language || '';
          }
        } catch (e) {
          /* sin resaltado: el texto sigue legible */
        }
      }

      var wrap = document.createElement('div');
      wrap.className = 'code-block';
      var head = document.createElement('div');
      head.className = 'code-block__head';
      var name = document.createElement('span');
      name.className = 'code-block__name';
      name.textContent = lang || 'texto';
      var actions = document.createElement('div');
      actions.className = 'code-block__head-actions';
      var copy = iconButton('copy', 'Copiar código');
      copy.dataset.copy = 'closest-pre';
      actions.appendChild(copy);
      head.append(name, actions);
      // El desplazamiento horizontal también funciona con el teclado.
      pre.tabIndex = 0;
      pre.setAttribute('role', 'region');
      pre.setAttribute('aria-label', 'Código: ' + name.textContent);

      pre.replaceWith(wrap);
      wrap.appendChild(head);
      wrap.appendChild(pre);
    });
  }

  function paint(el, md, streaming) {
    var text = String(md);
    var fragment = renderMarkdown(text);
    el.classList.toggle('prose--plain', fragment === null);
    if (fragment) {
      el.replaceChildren(fragment);
    } else {
      el.textContent = text;
    }
    if (streaming) {
      var caret = document.createElement('span');
      caret.className = 'caret';
      caret.setAttribute('aria-hidden', 'true');
      el.appendChild(caret);
    } else if (fragment) {
      decorateCode(el);
    }
  }

  /* ------------------------------------------------------------- Scrolling */
  function nearBottom() {
    return transcript.scrollHeight - transcript.scrollTop - transcript.clientHeight < 120;
  }

  function toBottom(smooth) {
    transcript.scrollTo({
      top: transcript.scrollHeight,
      behavior: smooth ? 'smooth' : 'auto'
    });
  }

  /* --------------------------------------------------- Construcción de turnos */
  function addTurn(role, markdown) {
    var article = document.createElement('article');
    article.className = 'turn turn--' + role;
    article.setAttribute('aria-label', role === 'user' ? 'Tu mensaje' : 'Mensaje de KronCode');

    if (role !== 'user') {
      var head = document.createElement('div');
      head.className = 'turn__head';
      var mark = document.createElement('span');
      mark.className = 'turn__mark';
      mark.appendChild(window.KronCode.icon('sparkles', 'sm'));
      var author = document.createElement('span');
      author.textContent = 'KronCode';
      head.append(mark, author);
      article.appendChild(head);
    }

    var body = document.createElement('div');
    body.className = 'turn__body prose';
    if (markdown != null) paint(body, markdown);
    article.appendChild(body);

    var tools = document.createElement('div');
    tools.className = 'turn__tools';
    var copy = iconButton('copy', 'Copiar mensaje');
    copy.dataset.copyTurn = '';
    tools.appendChild(copy);
    article.appendChild(tools);

    turns.appendChild(article);
    return { article: article, body: body, tools: tools };
  }

  function showMetrics(turn, metrics) {
    var text = metrics.summary || '';
    if (metrics.omitted_messages) {
      text += (text ? ' · ' : '') + (metrics.omitted_messages === 1
        ? '1 mensaje antiguo fuera de contexto'
        : metrics.omitted_messages + ' mensajes antiguos fuera de contexto');
    }
    if (!text) return;
    var line = document.createElement('p');
    line.className = 'turn__metrics';
    line.textContent = text;
    turn.article.insertBefore(line, turn.tools);
  }

  function showNotice(turn, message, quiet) {
    var note = document.createElement('div');
    note.className = 'turn__error mt-4' + (quiet ? ' turn__error--info' : '');
    note.setAttribute('role', quiet ? 'status' : 'alert');
    var text = document.createElement('div');
    text.textContent = message;
    note.append(quiet ? window.KronCode.icon('info', 'sm') : window.KronCode.icon('circle-alert', 'sm'), text);
    turn.body.appendChild(note);
  }

  /* ----------------------------------------------------------- Estado del UI */
  function setStreaming(on) {
    streaming = on;
    var label = on ? 'Detener generación' : 'Enviar mensaje';
    sendBtn.disabled = !on && input.value.trim() === '';
    sendBtn.setAttribute('aria-label', label);
    sendBtn.title = label;
    sendBtn.replaceChildren(on ? window.KronCode.icon('square', 'sm') : window.KronCode.icon('arrow-up'));
    if (on) {
      var spinner = window.KronCode.icon('loader-circle', 'sm');
      spinner.classList.add('icon--spin');
      hint.replaceChildren(spinner, 'Generando respuesta…');
    } else {
      hint.replaceChildren.apply(hint, idleHint);
    }
  }

  function autogrow() {
    input.style.height = 'auto';
    input.style.height = Math.min(input.scrollHeight, 224) + 'px';
  }

  function updateTitle(title) {
    var sidebarTitle = document.getElementById('active-thread-title');
    if (sidebarTitle) sidebarTitle.textContent = title;
    var topbarTitle = document.getElementById('topbar-thread-title');
    if (topbarTitle) topbarTitle.textContent = title;
    var row = sidebarTitle ? sidebarTitle.closest('[data-filter-key]') : null;
    if (row) row.dataset.filterKey = title;
    var field = document.getElementById('id_title');
    if (field) {
      if (field.value === field.defaultValue) field.value = title;
      field.defaultValue = title;
    }
    document.title = title + ' · KronCode';
  }

  function enableMessageDeletion(turn, messageId) {
    var template = document.getElementById('delete-message-template');
    if (!template) return;
    var fragment = template.content.cloneNode(true);
    fragment.querySelector('[name="message_id"]').value = String(messageId);
    turn.tools.appendChild(fragment);
  }

  /* ---------------------------------------------------------------- Detener */
  function stop() {
    var current = controller;
    if (!current) return;
    // Sin identificador, cerrar la conexión también detiene el modelo.
    if (!requestId || !CFG.cancelUrl) {
      current.abort();
      return;
    }
    sendBtn.disabled = true;
    hint.textContent = 'Deteniendo…';
    var abort = function () { current.abort(); };
    setTimeout(abort, 3000);
    fetch(CFG.cancelUrl.replace('00000000-0000-0000-0000-000000000000', requestId), {
      method: 'POST',
      headers: { 'X-CSRFToken': csrfToken() }
    }).then(function (res) { if (!res.ok) abort(); }).catch(abort);
  }

  /* ----------------------------------------------------------------- Envío */
  function send(text, context) {
    var opener = document.getElementById('opener');
    if (opener) opener.remove();

    var user = addTurn('user', text);
    var asst = addTurn('assistant', null);
    asst.body.innerHTML =
      '<span class="thinking" role="status" aria-label="Generando respuesta">' +
      '<span></span><span></span><span></span></span>';
    asst.tools.hidden = true;
    toBottom(false);
    setStreaming(true);

    controller = new AbortController();
    requestId = null;
    var answer = '';
    var failure = '';
    var finish = '';
    var saved = false;

    fetch(CFG.streamUrl, {
      method: 'POST',
      headers: {
        'Content-Type': 'application/json',
        'X-CSRFToken': csrfToken()
      },
      body: JSON.stringify(Object.assign({}, context, { message: text })),
      signal: controller.signal
    })
      .then(function (res) {
        if (!res.ok) {
          return res
            .json()
            .catch(function () { return {}; })
            .then(function (data) {
              throw new Error(data.error || 'El servidor respondió ' + res.status + '.');
            });
        }
        if (!res.body) throw new Error('Este navegador no permite leer respuestas en streaming.');

        var reader = res.body.getReader();
        var decoder = new TextDecoder('utf-8');
        var buffer = '';

        var pump = function () {
          return reader.read().then(function (chunk) {
            if (chunk.done) return;
            buffer += decoder.decode(chunk.value, { stream: true });

            var frames = buffer.split('\n\n');
            buffer = frames.pop();

            frames.forEach(function (frame) {
              var line = frame.trim();
              if (line.indexOf('data:') !== 0) return;
              var payload;
              try {
                payload = JSON.parse(line.slice(5).trim());
              } catch (e) {
                return;
              }
              if (payload.title) updateTitle(payload.title);
              if (payload.context && inspector) inspector.renderInspector(payload.context);
              if (payload.request_id) requestId = payload.request_id;
              if (payload.error) failure = payload.error;
              if (payload.notice) window.KronCode.toast(payload.notice, 'warning');
              if (payload.metrics) showMetrics(asst, payload.metrics);
              if (payload.user_message_id) enableMessageDeletion(user, payload.user_message_id);
              if (payload.token) {
                var stick = nearBottom();
                answer += payload.token;
                paint(asst.body, answer, true);
                if (stick) toBottom(false);
              }
              if (payload.done) {
                finish = payload.finish_reason || 'stop';
                if (payload.assistant_message_id) {
                  saved = true;
                  enableMessageDeletion(asst, payload.assistant_message_id);
                }
              }
            });

            return pump();
          });
        };
        return pump();
      })
      .then(function () {
        paint(asst.body, answer);
        if (answer) asst.tools.hidden = false;
        if (failure) {
          showNotice(asst, failure);
        } else if (finish === 'cancelled') {
          showNotice(asst, saved ? 'Generación detenida. Se guardó la respuesta parcial.' : 'Generación detenida.', true);
        } else if (!finish) {
          showNotice(asst, 'La conexión se cortó antes de terminar la respuesta.');
        } else if (!answer) {
          showNotice(asst, 'El modelo no devolvió contenido.');
        } else {
          window.KronCode.announce('Respuesta completa');
        }
      })
      .catch(function (err) {
        paint(asst.body, answer);
        if (answer) asst.tools.hidden = false;
        showNotice(asst, err.name === 'AbortError'
          ? 'Generación detenida. Recarga la página para ver lo que se guardó.'
          : err.message, err.name === 'AbortError');
      })
      .then(function () {
        controller = null;
        requestId = null;
        setStreaming(false);
        // El foco vuelve a la redacción salvo que la persona ya esté en otro sitio.
        var active = document.activeElement;
        if (!active || active === document.body || active === sendBtn) input.focus();
      });
  }

  /* ------------------------------------------------------------- Listeners */
  var panel = document.getElementById('chat-context');
  var inspector;
  var checking = false;
  if (panel) {
    var api = window.KronCode.contextInspector;
    inspector = api.createController({
      panelEl: panel, previewUrl: panel.dataset.preview, csrfToken: csrfToken(),
      getQuery: function () { return input.value.trim(); }
    });
    api.attachMentionAutocomplete({
      textarea: input, listEl: document.getElementById('chat-mentions'),
      suggestUrl: panel.dataset.suggest, onPick: inspector.scheduleRefresh
    });
    input.addEventListener('input', function () { inspector.resetApproval(); inspector.scheduleRefresh(); });
    inspector.scheduleRefresh();
  }

  form.addEventListener('submit', async function (e) {
    e.preventDefault();
    if (streaming) {
      stop();
      return;
    }
    var text = input.value.trim();
    if (!text || checking) return;
    var context;
    if (inspector) {
      checking = true;
      try {
        if (!await inspector.confirmPendingSensitive() || text !== input.value.trim()) return;
        context = inspector.getPayload();
      } finally {
        inspector.resetApproval();
        checking = false;
      }
    }
    input.value = '';
    autogrow();
    sendBtn.disabled = true;
    send(text, context);
  });

  input.addEventListener('input', function () {
    autogrow();
    if (!streaming) sendBtn.disabled = input.value.trim() === '';
  });

  input.addEventListener('keydown', function (e) {
    if (!e.defaultPrevented && e.key === 'Enter' && !e.shiftKey && !e.isComposing) {
      e.preventDefault();
      form.requestSubmit ? form.requestSubmit() : form.dispatchEvent(new Event('submit'));
    }
  });

  turns.addEventListener('click', function (e) {
    var btn = e.target.closest('[data-copy-turn]');
    if (!btn) return;
    var body = btn.closest('.turn').querySelector('.turn__body');
    window.KronCode.copyText(body.dataset.md || body.innerText, btn);
  });

  /* ------------------------------------------------------ Modelo del chat */
  var modelButton = document.getElementById('model-button');
  var modelList = document.getElementById('model-list');

  function modelRequest(options) {
    return fetch(CFG.modelsUrl, options).then(function (res) {
      return res.json().catch(function () { return {}; }).then(function (data) {
        if (!res.ok) throw new Error(data.error || 'El servidor respondió ' + res.status + '.');
        return data;
      });
    });
  }

  function chooseModel(entry) {
    modelRequest({
      method: 'POST',
      headers: { 'Content-Type': 'application/json', 'X-CSRFToken': csrfToken() },
      body: JSON.stringify({ source: entry.source, model: entry.model })
    }).then(function (data) {
      document.getElementById('active-model').textContent = data.current.model;
      document.getElementById('active-model-remote').hidden = data.current.is_local;
      modelButton.title = data.current.error || 'Cambiar el modelo del chat';
      window.KronCode.closeDialog(document.getElementById('model-dialog'));
      window.KronCode.toast('Modelo del chat: ' + data.current.model, 'success');
    }).catch(function (err) {
      // El diálogo modal deja los avisos flotantes fuera de alcance: se informa dentro.
      modelList.prepend(modelNotice(err.message));
    });
  }

  function modelNotice(message) {
    var note = document.createElement('p');
    note.className = 'field__error';
    note.setAttribute('role', 'alert');
    note.append(window.KronCode.icon('circle-alert', 'sm'), message);
    return note;
  }

  function listModels() {
    var loading = document.createElement('p');
    loading.className = 'row muted';
    var spinner = window.KronCode.icon('loader-circle', 'sm');
    spinner.classList.add('icon--spin');
    loading.append(spinner, 'Buscando modelos…');
    modelList.replaceChildren(loading);
    modelRequest({ headers: { Accept: 'application/json' } }).then(function (data) {
      modelList.replaceChildren.apply(modelList, data.models.map(function (entry) {
        var active = entry.provider === data.current.provider && entry.is_local === data.current.is_local &&
          entry.label === data.current.model;
        var option = document.createElement('button');
        option.type = 'button';
        option.className = 'btn model-option';
        option.setAttribute('aria-pressed', String(active));
        var name = document.createElement('span');
        name.className = 'model-option__name';
        name.textContent = entry.label;
        var place = document.createElement('span');
        place.className = 'badge' + (entry.is_local ? '' : ' badge--warning');
        place.textContent = entry.provider + (entry.is_local ? '' : ' · remoto');
        option.append(active ? window.KronCode.icon('circle-check', 'sm') : window.KronCode.icon('cpu', 'sm'), name, place);
        option.addEventListener('click', function () { chooseModel(entry); });
        return option;
      }));
      if (!data.models.length) modelList.replaceChildren(modelNotice('No hay modelos disponibles.'));
    }).catch(function (err) {
      modelList.replaceChildren(modelNotice(err.message));
    });
  }

  if (modelButton && modelList) modelButton.addEventListener('click', listModels);

  /* ----------------------------------------------------------- Arranque */
  function boot() {
    document.querySelectorAll('[data-md]').forEach(function (el) {
      paint(el, el.dataset.md);
    });
    toBottom(false);
    autogrow();
    setStreaming(false);
    input.focus();
  }

  boot();
})();
