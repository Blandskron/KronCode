/* ==========================================================================
   Blandskron AI — Superficie conversacional
   Render de Markdown, streaming SSE, autocrecimiento del composer y
   herramientas por mensaje. Degrada a texto plano si marked no está presente.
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

  /* ------------------------------------------------------------- Utilidades */
  function csrfToken() {
    var m = document.cookie.match(/(?:^|;\s*)csrftoken=([^;]*)/);
    return m ? decodeURIComponent(m[1]) : '';
  }

  function escapeHtml(s) {
    var div = document.createElement('div');
    div.textContent = s;
    return div.innerHTML;
  }

  var hasMarked = function () {
    return typeof window.marked !== 'undefined';
  };

  /* Respaldo mínimo si la librería de Markdown no está disponible: se respeta
     el texto tal cual, con bloques de código en <pre>. Nunca se inyecta HTML. */
  function plainRender(md) {
    var out = '';
    var parts = String(md).split(/```/);
    for (var i = 0; i < parts.length; i++) {
      if (i % 2 === 1) {
        var body = parts[i].replace(/^[^\n]*\n/, '');
        out += '<pre><code>' + escapeHtml(body) + '</code></pre>';
      } else if (parts[i].trim()) {
        out +=
          '<p>' +
          escapeHtml(parts[i]).replace(/\n{2,}/g, '</p><p>').replace(/\n/g, '<br>') +
          '</p>';
      }
    }
    return out;
  }

  function renderMarkdown(md) {
    if (!hasMarked()) return plainRender(md);
    try {
      return window.marked.parse(String(md));
    } catch (e) {
      return plainRender(md);
    }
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
          if (lang && window.hljs.getLanguage(lang)) {
            code.innerHTML = window.hljs.highlight(code.textContent, {
              language: lang
            }).value;
          } else {
            var auto = window.hljs.highlightAuto(code.textContent);
            code.innerHTML = auto.value;
            lang = lang || auto.language || '';
          }
          code.classList.add('hljs');
        } catch (e) {
          /* sin resaltado: el texto sigue legible */
        }
      }

      var wrap = document.createElement('div');
      wrap.className = 'code-block';
      var head = document.createElement('div');
      head.className = 'code-block__head';
      head.innerHTML =
        '<span>' + escapeHtml(lang || 'texto') + '</span>' +
        '<div class="code-block__head-actions">' +
        '<button type="button" class="icon-btn" data-copy="closest-pre" ' +
        'aria-label="Copiar código" title="Copiar código">' +
        '<svg class="icon icon--sm" aria-hidden="true"><use href="#i-copy"></use></svg>' +
        '</button></div>';

      pre.replaceWith(wrap);
      wrap.appendChild(head);
      wrap.appendChild(pre);
    });
  }

  function paint(el, md) {
    el.innerHTML = renderMarkdown(md);
    decorateCode(el);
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
        '<span>Blandskron</span>';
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
    document.title = title + ' · Blandskron AI';
  }

  /* ----------------------------------------------------------------- Envío */
  function send(text) {
    var opener = document.getElementById('opener');
    if (opener) opener.remove();

    addTurn('user', text);
    var asst = addTurn('assistant', null);
    asst.body.innerHTML =
      '<span class="thinking" role="status" aria-label="Generando respuesta">' +
      '<span></span><span></span><span></span></span>';
    asst.tools.style.display = 'none';
    toBottom(false);
    setStreaming(true);

    controller = new AbortController();
    var answer = '';
    var stopped = false;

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
              if (payload.error) throw new Error(payload.error);
              if (payload.token) {
                var stick = nearBottom();
                answer += payload.token;
                asst.body.innerHTML = renderMarkdown(answer) +
                  '<span class="caret" aria-hidden="true"></span>';
                if (stick) toBottom(false);
              }
              if (payload.done) {
                paint(asst.body, answer);
                asst.tools.style.display = '';
              }
            });

            return pump();
          });
        };
        return pump();
      })
      .then(function () {
        if (answer) {
          paint(asst.body, answer);
          asst.tools.style.display = '';
        } else if (!stopped) {
          asst.body.innerHTML =
            '<div class="turn__error"><svg class="icon icon--sm">' +
            '<use href="#i-alert"></use></svg><div>El modelo no devolvió contenido.</div></div>';
        }
      })
      .catch(function (err) {
        if (err.name === 'AbortError') {
          stopped = true;
          paint(asst.body, answer);
          var note = document.createElement('div');
          note.className = 'turn__error mt-4';
          note.innerHTML =
            '<svg class="icon icon--sm" aria-hidden="true"><use href="#i-alert"></use></svg>' +
            '<div>Generación detenida en el navegador. La respuesta parcial no se guardó ' +
            'en el historial.</div>';
          asst.body.appendChild(note);
          return;
        }
        asst.body.innerHTML =
          '<div class="turn__error"><svg class="icon icon--sm" aria-hidden="true">' +
          '<use href="#i-alert"></use></svg><div></div></div>';
        asst.body.querySelector('.turn__error div').textContent = err.message;
      })
      .then(function () {
        controller = null;
        setStreaming(false);
      });
  }

  /* ------------------------------------------------------------- Listeners */
  form.addEventListener('submit', function (e) {
    e.preventDefault();
    if (streaming) {
      if (controller) controller.abort();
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
    window.Blandskron.copyText(body.dataset.md || body.innerText, btn);
  });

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

  if (hasMarked() && window.marked.setOptions) {
    window.marked.setOptions({ breaks: true, gfm: true });
  }

  boot();
})();
