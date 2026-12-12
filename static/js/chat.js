/* ==========================================================================
   KronCode — Superficie conversacional
   Render de Markdown, streaming SSE, autocrecimiento del composer y
   herramientas por mensaje. Degrada a texto plano si no se puede sanear.
   ========================================================================== */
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

  var controller = null;
  var streaming = false;
  var requestId = null;

  /* ------------------------------------------------------------- Utilidades */
  function csrfToken() {
    var m = document.cookie.match(/(?:^|;\s*)csrftoken=([^;]*)/);
    return m ? decodeURIComponent(m[1]) : '';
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
      head.innerHTML =
        '<span></span>' +
        '<div class="code-block__head-actions">' +
        '<button type="button" class="icon-btn" data-copy="closest-pre" ' +
        'aria-label="Copiar código" title="Copiar código">' +
        '<svg class="icon icon--sm" aria-hidden="true"><use href="#i-copy"></use></svg>' +
        '</button></div>';
      head.firstElementChild.textContent = lang || 'texto';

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

    if (role !== 'user') {
      var head = document.createElement('div');
      head.className = 'turn__head';
      head.innerHTML =
        '<svg class="icon icon--sm" aria-hidden="true"><use href="#i-spark"></use></svg>' +
        '<span>KronCode</span>';
      article.appendChild(head);
    }

    var body = document.createElement('div');
    body.className = 'turn__body prose';
    if (markdown != null) paint(body, markdown);
    article.appendChild(body);

    var tools = document.createElement('div');
    tools.className = 'turn__tools';
    tools.innerHTML =
      '<button type="button" class="icon-btn" data-copy-turn ' +
      'aria-label="Copiar mensaje" title="Copiar mensaje">' +
      '<svg class="icon icon--sm" aria-hidden="true"><use href="#i-copy"></use></svg>' +
      '</button>';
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

  function showNotice(turn, message) {
    var note = document.createElement('div');
    note.className = 'turn__error mt-4';
    note.setAttribute('role', 'alert');
    note.innerHTML =
      '<svg class="icon icon--sm" aria-hidden="true"><use href="#i-alert"></use></svg><div></div>';
    note.lastElementChild.textContent = message;
    turn.body.appendChild(note);
  }

  /* ----------------------------------------------------------- Estado del UI */
  function setStreaming(on) {
    streaming = on;
    var use = sendBtn.querySelector('use');
    if (on) {
      sendBtn.classList.add('composer__send--stop');
      sendBtn.disabled = false;
      sendBtn.setAttribute('aria-label', 'Detener generación');
      sendBtn.title = 'Detener generación';
      use.setAttribute('href', '#i-stop');
      hint.innerHTML =
        '<svg class="icon icon--sm icon--spin" aria-hidden="true">' +
        '<use href="#i-loader"></use></svg> Generando respuesta…';
    } else {
      sendBtn.classList.remove('composer__send--stop');
      sendBtn.setAttribute('aria-label', 'Enviar mensaje');
      sendBtn.title = 'Enviar';
      use.setAttribute('href', '#i-arrow-up');
      sendBtn.disabled = input.value.trim() === '';
      hint.innerHTML =
        '<kbd>Enter</kbd> para enviar · <kbd>Shift</kbd>+<kbd>Enter</kbd> para salto de línea';
      input.focus();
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
    var row = sidebarTitle ? sidebarTitle.closest('.thread-row') : null;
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
  function send(text) {
    var opener = document.getElementById('opener');
    if (opener) opener.remove();

    var user = addTurn('user', text);
    var asst = addTurn('assistant', null);
    asst.body.innerHTML =
      '<span class="thinking" role="status" aria-label="Generando respuesta">' +
      '<span></span><span></span><span></span></span>';
    asst.tools.style.display = 'none';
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
      body: JSON.stringify({ message: text }),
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
              if (payload.request_id) requestId = payload.request_id;
              if (payload.error) failure = payload.error;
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
        if (answer) asst.tools.style.display = '';
        if (failure) {
          showNotice(asst, failure);
        } else if (finish === 'cancelled') {
          showNotice(asst, saved ? 'Generación detenida. Se guardó la respuesta parcial.' : 'Generación detenida.');
        } else if (!finish) {
          showNotice(asst, 'La conexión se cortó antes de terminar la respuesta.');
        } else if (!answer) {
          showNotice(asst, 'El modelo no devolvió contenido.');
        }
      })
      .catch(function (err) {
        paint(asst.body, answer);
        if (answer) asst.tools.style.display = '';
        showNotice(asst, err.name === 'AbortError'
          ? 'Generación detenida. Recarga la página para ver lo que se guardó.'
          : err.message);
      })
      .then(function () {
        controller = null;
        requestId = null;
        setStreaming(false);
      });
  }

  /* ------------------------------------------------------------- Listeners */
  form.addEventListener('submit', function (e) {
    e.preventDefault();
    if (streaming) {
      stop();
      return;
    }
    var text = input.value.trim();
    if (!text) return;
    input.value = '';
    autogrow();
    sendBtn.disabled = true;
    send(text);
  });

  input.addEventListener('input', function () {
    autogrow();
    if (!streaming) sendBtn.disabled = input.value.trim() === '';
  });

  input.addEventListener('keydown', function (e) {
    if (e.key === 'Enter' && !e.shiftKey && !e.isComposing) {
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
      window.KronCode.toast(err.message, 'error');
    });
  }

  function listModels() {
    modelList.textContent = 'Buscando modelos…';
    modelRequest({ headers: { Accept: 'application/json' } }).then(function (data) {
      modelList.replaceChildren.apply(modelList, data.models.map(function (entry) {
        var active = entry.provider === data.current.provider && entry.is_local === data.current.is_local &&
          entry.label === data.current.model;
        var option = document.createElement('button');
        option.type = 'button';
        option.className = 'btn model-option';
        option.setAttribute('aria-pressed', String(active));
        var name = document.createElement('span');
        name.textContent = (active ? '✓ ' : '') + entry.label;
        var place = document.createElement('span');
        place.className = 'small faint';
        place.textContent = entry.provider + (entry.is_local ? '' : ' · remoto');
        option.append(name, place);
        option.addEventListener('click', function () { chooseModel(entry); });
        return option;
      }));
    }).catch(function (err) {
      modelList.textContent = err.message;
    });
  }

  if (modelButton && modelList) modelButton.addEventListener('click', listModels);

  /* Enfocar el composer desde cualquier parte con "/" */
  document.addEventListener('keydown', function (e) {
    if (e.key === '/' && document.activeElement === document.body) {
      e.preventDefault();
      input.focus();
    }
  });

  /* ----------------------------------------------------------- Arranque */
  function boot() {
    document.querySelectorAll('[data-md]').forEach(function (el) {
      paint(el, el.dataset.md);
    });
    toBottom(false);
    autogrow();
    setStreaming(false);
    sendBtn.disabled = true;
  }

  boot();
})();
