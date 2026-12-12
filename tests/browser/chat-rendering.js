(() => {
  const history = document.getElementById('history');
  const output = document.getElementById('checks');
  const plain = new URLSearchParams(window.location.search).has('plain');
  const code = 'const ejemplo = "<i>literal</i>";';
  const untrusted = '<strong style="color: red" onfocus="" data-copy="closest-pre">Visible</strong>'
    + '\n\n<iframe title="Descartar"></iframe>'
    + '\n\n![Imagen](https://example.invalid/image.png)'
    + '\n\n<a href="data:text/html,ejemplo">Etiqueta</a>'
    + '\n\n<a href="javascript:">Enlace vacío</a>';
  const markdown = [
    '# Historial', untrusted, '[Sitio](https://example.invalid/)',
    '- [x] Lista', '| A | B |\n| - | - |\n| 1 | 2 |',
    ['\x60\x60\x60javascript', code, '\x60\x60\x60'].join('\n'),
  ].join('\n\n');
  history.dataset.md = markdown;

  const blocked = [];
  document.addEventListener('securitypolicyviolation', (event) => {
    if (/^https?:\/\//i.test(event.blockedURI)) blocked.push(event.blockedURI);
  });
  let copied;
  Object.defineProperty(navigator, 'clipboard', {
    value: { writeText: async (text) => { copied = text; } },
  });

  let stream;
  window.fetch = async (url, options) => {
    if (url === '/cancel/abc/') {
      frame({ metrics: { summary: 'modelo · Detenida', omitted_messages: 2 } });
      frame({ done: true, finish_reason: 'cancelled', assistant_message_id: 9 });
      stream.close();
      return new Response('{"cancelled": true}');
    }
    if (url !== '/stream' || options.method !== 'POST') throw new Error('Unexpected request');
    return new Response(new ReadableStream({
      start(controller) {
        stream = controller;
        options.signal.addEventListener('abort', () => controller.error(new DOMException('Stopped', 'AbortError')));
      },
    }), { headers: { 'Content-Type': 'text/event-stream' } });
  };
  const frame = (value) => stream.enqueue(new TextEncoder().encode('data: ' + JSON.stringify(value) + '\n\n'));

  function check(condition, message) {
    if (!condition) throw new Error(message);
  }

  async function waitFor(predicate, message) {
    for (let attempt = 0; attempt < 80; attempt += 1) {
      if (predicate()) return;
      await new Promise((resolve) => setTimeout(resolve, 20));
    }
    throw new Error(message);
  }

  function checkClean(container) {
    check(!container.querySelector('iframe, img, [style], [onfocus]'),
      'Unexpected element or attribute');
    check(!container.querySelector('strong[data-copy], a[href^="data:"], a[href^="javascript:"]'),
      'Unexpected attribute or link');
    check(container.textContent.includes('Visible'), 'Expected safe text');
  }

  async function verify() {
    if (plain) {
      check(history.classList.contains('prose--plain') && history.textContent === markdown, 'Plain text fallback');
      check(history.childElementCount === 0, 'Fallback created HTML nodes');
      check(getComputedStyle(history).whiteSpace === 'pre-wrap', 'Fallback preserves line breaks');
      return;
    }

    checkClean(history);
    check(history.querySelector('h1').textContent === 'Historial', 'Heading');
    check(history.querySelector('table td').textContent === '1', 'Table');
    check(history.querySelector('input[type="checkbox"]:checked:disabled'), 'Read-only task list');
    check(history.querySelector('a[href^="https:"]'), 'Explicit link');
    const highlighted = history.querySelector('code.language-javascript.hljs');
    check(highlighted && highlighted.querySelector('span') && highlighted.textContent.trim() === code, 'Code highlight');
    history.querySelector('[data-copy="closest-pre"]').click();
    await waitFor(() => copied && copied.trim() === code, 'Code copy');

    const form = document.getElementById('composer');
    const input = document.getElementById('composer-input');
    input.value = '**Nuevo turno**';
    form.requestSubmit();
    check(document.querySelector('.turn--user strong').textContent === 'Nuevo turno', 'New user turn');
    frame({ token: untrusted });
    const answer = document.querySelector('#turns .turn:last-child .turn__body');
    await waitFor(() => answer.querySelector('.caret'), 'Streaming indicator');
    checkClean(answer);
    frame({ token: '\n\n**Listo**' });
    frame({ done: true, finish_reason: 'stop' });
    stream.close();
    await waitFor(() => answer.querySelector('p:last-child strong')?.textContent === 'Listo'
      && !answer.querySelector('.caret'), 'Completed stream');
    checkClean(answer);

    input.value = 'Detener';
    form.requestSubmit();
    const stopped = document.querySelector('#turns .turn:last-child .turn__body');
    frame({ request_id: 'abc' });
    frame({ token: untrusted });
    await waitFor(() => stopped.querySelector('.caret'), 'Partial streaming indicator');
    form.requestSubmit();
    await waitFor(() => stopped.querySelector('.turn__error'), 'Stopped stream');
    checkClean(stopped);
    check(stopped.querySelector('.turn__error').textContent.includes('Se guardó'), 'Saved partial notice');
    check(stopped.parentElement.querySelector('.turn__metrics').textContent.includes('2 mensajes'), 'Metrics');

    input.value = 'Fallo';
    form.requestSubmit();
    const failed = document.querySelector('#turns .turn:last-child .turn__body');
    frame({ token: 'Texto parcial' });
    frame({ error: '<b>Sin memoria</b>' });
    frame({ done: true, finish_reason: 'error' });
    stream.close();
    await waitFor(() => failed.querySelector('.turn__error'), 'Failed stream');
    check(failed.textContent.includes('Texto parcial') && failed.textContent.includes('<b>Sin memoria</b>'), 'Error text');
    check(!blocked.length, 'Content requested a blocked resource: ' + blocked.join(', '));
  }

  document.addEventListener('DOMContentLoaded', async () => {
    try {
      await verify();
      output.dataset.result = 'pass';
    } catch (error) {
      output.dataset.result = 'fail';
      output.textContent = error.message;
    }
  });
})();
