import assert from 'node:assert/strict';
import { spawn } from 'node:child_process';
import { once } from 'node:events';
import { mkdtemp, readFile, realpath, rm } from 'node:fs/promises';
import { tmpdir } from 'node:os';
import { dirname, join } from 'node:path';
import { setTimeout as delay } from 'node:timers/promises';

const [chrome, origin] = process.argv.slice(2);
const password = process.env.KRON_SMOKE_PASSWORD;
assert(chrome && /^http:\/\/127\.0\.0\.1:\d+$/.test(origin) && password);

async function waitFor(callback, message) {
  for (let attempt = 0; attempt < 120; attempt += 1) {
    const result = await callback();
    if (result) return result;
    await delay(100);
  }
  throw new Error(message);
}

const temp = await realpath(tmpdir());
const profile = await mkdtemp(join(temp, 'kroncode-security-'));
assert.equal(dirname(await realpath(profile)), temp);
const browser = spawn(chrome, [
  '--headless', '--no-first-run', '--disable-background-networking', '--no-proxy-server',
  '--host-resolver-rules=MAP * ~NOTFOUND, EXCLUDE 127.0.0.1',
  '--user-data-dir=' + profile, '--remote-debugging-address=127.0.0.1',
  '--remote-debugging-port=0', 'about:blank',
], { windowsHide: true, stdio: 'ignore' });
const exited = once(browser, 'close').catch(() => {});
let socket;
try {
  const port = await waitFor(async () => {
    if (browser.exitCode !== null) throw new Error('Chrome exited before opening its test port.');
    try {
      return (await readFile(join(profile, 'DevToolsActivePort'), 'utf8')).split('\n')[0];
    } catch (error) {
      if (error.code !== 'ENOENT') throw error;
      return '';
    }
  }, 'Chrome DevTools port was not available.');
  const targets = await (await fetch('http://127.0.0.1:' + port + '/json/list')).json();
  const page = targets.find((target) => target.type === 'page');
  socket = new WebSocket(page.webSocketDebuggerUrl);
  await once(socket, 'open', { signal: AbortSignal.timeout(5000) });

  const pending = new Map();
  let nextId = 0;
  socket.addEventListener('message', ({ data }) => {
    const reply = JSON.parse(data);
    const command = pending.get(reply.id);
    if (!command) return;
    pending.delete(reply.id);
    clearTimeout(command.timer);
    if (reply.error) command.reject(new Error('Chrome rejected ' + command.method));
    else command.resolve(reply.result);
  });

  function command(method, params) {
    const id = ++nextId;
    return new Promise((resolve, reject) => {
      const timer = setTimeout(() => {
        pending.delete(id);
        reject(new Error('Timeout in ' + method));
      }, 5000);
      pending.set(id, { method, resolve, reject, timer });
      socket.send(JSON.stringify({ id, method, params }));
    });
  }

  async function value(expression) {
    const evaluation = await command('Runtime.evaluate', { expression, returnByValue: true });
    return evaluation.exceptionDetails ? undefined : evaluation.result.value;
  }

  await command('Emulation.setDeviceMetricsOverride', { width: 1200, height: 900, deviceScaleFactor: 1, mobile: false });
  await command('Emulation.setEmulatedMedia', { features: [{ name: 'prefers-color-scheme', value: 'dark' }] });
  await command('Page.navigate', { url: origin + '/accounts/login/' });
  await waitFor(() => value(
    'location.pathname === "/accounts/login/" && document.readyState === "complete"'
  ), 'Login page did not load under CSP.');
  assert.equal(await value('document.documentElement.dataset.theme'), 'dark');
  assert.equal(await value('document.title'), 'Iniciar sesión · KronCode');
  assert.equal(await value('document.querySelector(\'link[rel="icon"]\').getAttribute("href")'), '/static/img/kroncode-icon.svg');
  const manifest = await command('Page.getAppManifest');
  assert.equal(manifest.url, origin + '/static/manifest.webmanifest');
  assert.equal(JSON.parse(manifest.data).name, 'KronCode');
  await value('localStorage.setItem("blandskron.theme", "light"); localStorage.setItem("blandskron.sidebar", "collapsed")');
  await command('Page.reload');
  await waitFor(() => value('document.readyState === "complete" && document.documentElement.dataset.theme === "light"'),
    'The previous browser theme was lost.');
  assert(await value('Array.from(document.querySelectorAll("[data-theme-color]")).every((meta) => meta.content === "#ffffff")'));
  await value('localStorage.setItem("kroncode.theme", "dark")');
  await command('Page.reload');
  await waitFor(() => value('document.readyState === "complete" && document.documentElement.dataset.theme === "dark"'),
    'The new browser key did not take precedence over the old key.');
  assert(await value(`(() => {
    const form = document.querySelector('input[name="username"]').form;
    form.elements.username.value = 'smoke-user';
    form.elements.password.value = ${JSON.stringify(password)};
    form.requestSubmit();
    return true;
  })()`));
  await waitFor(() => value('!!document.querySelector("[data-health-url]")'), 'Browser login did not reach the panel.');
  assert(await value('window.KronCode === window.Blandskron && window.KronCode.theme === window.BlandskronTheme'));
  assert.equal(await value('document.getElementById("app").dataset.sidebar'), 'collapsed');
  await value('document.querySelector("[data-sidebar-toggle]").click()');
  assert.equal(await value('localStorage.getItem("kroncode.sidebar")'), 'expanded');

  await value('document.querySelector(\'[data-theme-set="light"]\').click()');
  await waitFor(() => value('document.documentElement.dataset.accountTheme === "light"'),
    'The theme switch did not save the account preference.');
  assert.equal(await value('localStorage.getItem("kroncode.theme")'), 'light');
  await value('localStorage.setItem("kroncode.theme", "dark")');
  await command('Page.navigate', { url: origin + '/accounts/settings/' });
  await waitFor(() => value(
    'document.querySelector("#id_theme")?.value === "light" && document.documentElement.dataset.theme === "light"'
  ), 'The account preference did not take precedence over browser storage.');
  await value('document.querySelector(\'[data-theme-set="system"]\').click()');
  await waitFor(() => value(
    'document.documentElement.dataset.accountTheme === "system" && document.documentElement.dataset.theme === "dark"'
  ), 'The system theme did not follow the emulated color scheme.');
  assert(await value('Array.from(document.querySelectorAll("[data-theme-color]")).every((meta) => meta.content === "#0d0d0d")'));
  await command('Emulation.setEmulatedMedia', { features: [{ name: 'prefers-color-scheme', value: 'light' }] });
  await waitFor(() => value(
    'document.documentElement.dataset.theme === "light" && ' +
    'Array.from(document.querySelectorAll("[data-theme-color]")).every((meta) => meta.content === "#ffffff")'
  ), 'The browser color did not follow the live system theme change.');

  await command('Page.navigate', { url: origin + '/chat/1/' });
  await waitFor(() => value(
    'document.querySelector(".turn__body strong")?.textContent === "Chat con CSP"'
  ), 'Chat Markdown did not render under CSP.');
  assert(await value(`(() => {
    document.querySelector('[data-dialog-open="thread-settings-dialog"]').click();
    const dialog = document.getElementById('thread-settings-dialog');
    if (!dialog.open) return false;
    const form = dialog.querySelector('form');
    form.elements.title.value = 'Conversación editada';
    form.elements.system_prompt.value = 'Responde brevemente.';
    form.requestSubmit();
    return true;
  })()`));
  await waitFor(() => value(
    'document.querySelector("#topbar-thread-title")?.textContent === "Conversación editada"'
  ), 'The conversation edit did not persist.');
  await value(`(() => {
    const input = document.getElementById('composer-input');
    input.value = 'Mensaje para borrar';
    input.dispatchEvent(new Event('input'));
    document.getElementById('composer').requestSubmit();
  })()`);
  await waitFor(() => value(
    'document.querySelector(".turn--assistant:last-child form [name=message_id]")?.value'
  ), 'The live assistant message did not get a deletion form.');
  await value('document.querySelector(".turn--assistant:last-child form button").click()');
  assert(await value('document.querySelector("#confirm-dialog").open'));
  await value('document.querySelector("#confirm-dialog [data-confirm-ok]").click()');
  await waitFor(() => value(
    'document.querySelector("#toasts")?.textContent.includes("Mensaje eliminado.")'
  ), 'Deleting a streamed message did not return to the conversation.');

  await command('Page.navigate', { url: origin + '/projects/' });
  await waitFor(() => value('!!document.querySelector("#new-workspace-dialog")'), 'Projects page did not load.');
  await value(`(() => {
    const form = document.querySelector('#new-workspace-dialog form');
    form.elements.name.value = 'Datos conservados';
    form.elements.root_path.value = 'ruta-relativa';
    form.requestSubmit();
  })()`);
  await waitFor(() => value(
    'document.querySelector("#new-workspace-dialog")?.matches(":modal") && ' +
    'document.querySelector("#id_name")?.value === "Datos conservados" && ' +
    'document.querySelector("#id_root_path")?.value === "ruta-relativa"'
  ), 'The invalid workspace form did not reopen with its original input.');

  await command('Page.navigate', { url: origin + '/projects/1/?path=nested/deep' });
  await waitFor(() => value(
    'document.querySelector(".crumbs__current")?.textContent === "deep"'
  ), 'Project breadcrumbs did not render under CSP.');
  assert(await value('Array.from(document.querySelectorAll("[data-crumbs] a")).some((link) => link.textContent === "nested")'));
  process.stdout.write('Chrome: KronCode identity, manifest, compatible themes and sidebar, chat and workspaces passed under CSP.\n');
} finally {
  socket?.close();
  if (browser.exitCode === null) browser.kill();
  await exited;
  await rm(profile, { recursive: true, force: true, maxRetries: 3, retryDelay: 250 });
}
