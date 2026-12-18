// Pantallas, axe, teclado y Lighthouse. Lo inicia tests/smoke/ui_quality.py.
import { access, mkdir, readFile, writeFile } from 'node:fs/promises';
import { createRequire } from 'node:module';
import { join } from 'node:path';
import { pathToFileURL } from 'node:url';

const config = JSON.parse(process.env.KRON_UI_CONFIG);
const password = process.env.KRON_SMOKE_PASSWORD;
const load = createRequire(join(config.modules, 'kron-ui-quality.cjs'));
const { chromium } = load('playwright');
const { AxeBuilder } = load('@axe-core/playwright');
const { ids, origin } = config;
const TAGS = ['wcag2a', 'wcag2aa', 'wcag21a', 'wcag21aa', 'wcag22aa', 'best-practice'];
const WORKERS = 6;
const failures = [];
const report = { screens: [], flows: [], lighthouse: [], failures };

const screens = [
  { name: 'login', path: '/accounts/login/', user: null },
  { name: 'register', path: '/accounts/register/', user: null },
  { name: 'panel', path: '/accounts/profile/' },
  { name: 'panel-vacio', path: '/accounts/profile/', user: 'cuenta-nueva' },
  { name: 'chats', path: '/chat/' },
  { name: 'chats-vacio', path: '/chat/', user: 'cuenta-nueva' },
  { name: 'chats-dialogo', path: '/chat/', open: 'new-chat-dialog' },
  { name: 'chat', path: `/chat/${ids.thread}/` },
  { name: 'chat-contexto', path: `/chat/${ids.contextThread}/`, act: async (page) => {
    await page.locator('.chat-context summary').click();
    const input = page.locator('#composer-input');
    await input.fill('@file:orders');
    await page.waitForSelector('#chat-mentions [aria-selected="true"]');
    await input.press('Enter');
    await page.waitForFunction(() => document.querySelector('#composer-input').value.includes('orders.py'));
    await page.locator('#chat-context').getByText(/orders\.py/).first().waitFor();
  } },
  { name: 'chat-inicio', path: `/chat/${ids.emptyThread}/` },
  { name: 'chat-modelos', path: `/chat/${ids.thread}/`, open: 'model-dialog' },
  { name: 'chat-ajustes', path: `/chat/${ids.thread}/`, open: 'thread-settings-dialog' },
  { name: 'workspaces', path: '/projects/' },
  { name: 'workspaces-vacio', path: '/projects/', user: 'cuenta-nueva' },
  { name: 'workspaces-dialogo', path: '/projects/', open: 'new-workspace-dialog' },
  { name: 'workspace', path: `/projects/${ids.workspace}/` },
  { name: 'workspace-paneles', path: `/projects/${ids.openPanels}/` },
  { name: 'workspace-asistente', path: `/projects/${ids.workspace}/`, click: '[data-ide-toggle="side"]' },
  { name: 'workspace-atajos', path: `/projects/${ids.workspace}/`, open: 'shortcuts-dialog' },
  { name: 'workspace-busqueda', path: `/projects/${ids.workspace}/?view=search&q=total` },
  { name: 'workspace-sin-coincidencias', path: `/projects/${ids.workspace}/?view=search&q=inexistente` },
  { name: 'workspace-reemplazo', path: `/projects/${ids.workspace}/?view=search&q=total`, act: async (page) => {
    await page.click('[data-search-mode="replace"]');
    await page.fill('#ide-replace-input', 'subtotal');
    await page.click('[data-replace-preview]');
    await page.waitForSelector('.ide__replace-item');
  } },
  { name: 'workspace-problemas', path: `/projects/${ids.editor}/?view=explorer`, act: async (page) => {
    await page.evaluate(() => {
      window.KronCode.ide.openPanelView('problems');
      window.KronCode.ide.problems.ingest('app.py:2:5: F401 variable sin usar\napp.py:1:1: warning: revisar tipo', 'linter');
    });
    await page.waitForSelector('.ide__problem');
  } },
  { name: 'workspace-archivo', path: `/projects/${ids.editor}/?view=explorer`, act: (page) => openFile(page, 'app.py') },
  { name: 'workspace-credenciales', path: `/projects/${ids.editor}/?view=explorer`, act: openSecret, expected: /^403 .*\/fs\/file\/$/ },
  { name: 'workspace-eliminar', path: `/projects/${ids.editor}/?view=explorer`, act: async (page) => {
    await page.locator('#ide-tree [data-path="datos.json"]').focus();
    await page.keyboard.press('F2');
    await page.keyboard.press('Escape');
    await page.keyboard.press('Delete');
    await page.waitForSelector('#ide-ask[open]');
  } },
  { name: 'workspace-nuevo', path: `/projects/${ids.editor}/?view=explorer`, act: async (page) => {
    await page.click('[data-explorer="file"]');
    await page.keyboard.press('Enter');
    await page.waitForSelector('#ide-name-error:not([hidden])');
  } },
  { name: 'workspace-abrir', path: `/projects/${ids.editor}/?view=explorer`, act: async (page) => {
    await page.keyboard.press('Control+p');
    await page.keyboard.type('ap');
    await page.waitForSelector('#ide-quick-list [aria-selected="true"]');
  } },
  { name: 'workspace-comparar', path: `/projects/${ids.editor}/?view=explorer`, act: async (page) => {
    await openFile(page, 'app.py');
    await page.locator('#ide-monaco .view-line').nth(3).click();
    await page.keyboard.press('End');
    await page.keyboard.type('  # cambio');
    await page.click('[data-file="compare"]');
    await page.waitForFunction(() => document.querySelector('[data-diff="count"]').textContent === '1 cambio');
  } },
  { name: 'workspace-terminal', path: `/projects/${ids.editor}/?view=explorer`, act: openTerminal },
  { name: 'workspace-git', path: `/projects/${ids.workspace}/?view=git` },
  { name: 'workspace-agente', path: `/projects/${ids.workspace}/?view=agents` },
  { name: 'workspace-modelos', path: `/projects/${ids.workspace}/?view=models` },
  { name: 'workspace-panel-agente', path: `/projects/${ids.workspace}/?session=${ids.waiting}`, act: async (page) => {
    await showAgentPanel(page);
    await page.locator('[data-agent="session"]:not([hidden])').waitFor();
    await page.getByRole('button', { name: 'Ver el cambio en el editor' }).click();
    await page.locator('#ide-diff:not([hidden])').waitFor();
    await page.getByRole('tab', { name: /propuesta del agente/ }).waitFor();
  } },
  { name: 'workspace-plan', path: `/projects/${ids.workspace}/?session=${ids.planned}`, act: async (page) => {
    await showAgentPanel(page);
    await page.locator('#agent-plan-objective').waitFor();
    await page.getByRole('button', { name: 'Ejecutar con Agent' }).waitFor();
  } },
  { name: 'agentes', path: '/agents/' },
  { name: 'agentes-vacio', path: '/agents/', user: 'cuenta-nueva' },
  { name: 'agentes-dialogo', path: '/agents/', open: 'new-session-dialog' },
  { name: 'agente-aprobacion', path: `/agents/${ids.waiting}/` },
  { name: 'agente-en-curso', path: `/agents/${ids.running}/` },
  { name: 'agente-en-pausa', path: `/agents/${ids.paused}/` },
  { name: 'agente-limite', path: `/agents/${ids.limited}/` },
  { name: 'agente-detenido', path: `/agents/${ids.failed}/` },
  { name: 'agente-completado', path: `/agents/${ids.completed}/` },
  { name: 'modelos', path: '/models/' },
  { name: 'modelos-vacio', path: '/models/', user: 'cuenta-nueva' },
  { name: 'modelos-dialogo', path: '/models/', open: 'link-model-dialog' },
  { name: 'modelos-ficha', path: `/models/${ids.model}/` },
  { name: 'modelos-borrar', path: `/models/${ids.model}/`, open: 'delete-files-dialog' },
  { name: 'modelos-explorar', path: '/models/explore/' },
  { name: 'modelos-tareas', path: '/models/tasks/' },
  { name: 'modelos-proveedores', path: '/models/providers/' },
  { name: 'modelos-proveedores-vacio', path: '/models/providers/', user: 'cuenta-nueva' },
  { name: 'modelos-proveedor', path: `/models/providers/${ids.provider}/` },
  { name: 'modelos-proveedor-nuevo', path: '/models/providers/new/' },
  { name: 'auditoria', path: '/audit/' },
  { name: 'auditoria-vacia', path: '/audit/?start=2001-01-01&end=2001-01-02' },
  { name: 'auditoria-error', path: '/audit/?start=2002-01-01&end=2001-01-02' },
  { name: 'ajustes', path: '/accounts/settings/' },
  { name: 'contrasena', path: '/accounts/settings/password/' },
  { name: 'atajos', path: '/accounts/profile/', open: 'shortcuts-dialog' },
  { name: 'catalogo', path: '/api/core/design-system/' },
  { name: '404', path: '/no-existe/' },
];
const viewports = [
  { name: 'escritorio', width: 1440, height: 900 },
  { name: 'compacto', width: 1024, height: 700 },
  { name: 'movil', width: 390, height: 844 },
  { name: 'ampliado', width: 320, height: 640 }, // WCAG 1.4.10: 1280 px al 400 %
];

const browser = await chromium.launch(config.channel === 'chromium' ? {} : { channel: config.channel });
const sessions = new Map();

async function signIn(user) {
  const login = await browser.newContext();
  const page = await login.newPage();
  await page.goto(origin + '/accounts/login/');
  await page.fill('input[name="username"]', user);
  await page.fill('input[name="password"]', password);
  await page.press('input[name="password"]', 'Enter');
  await page.waitForURL((url) => !url.pathname.includes('login'));
  sessions.set(user, await login.storageState());
  await login.close();
}

function context(user, options) {
  return browser.newContext({ locale: 'es-CL', storageState: user ? sessions.get(user) : undefined, reducedMotion: 'reduce', ...options });
}

const row = (page, path) => page.locator(`#ide-tree [data-path="${path}"] > .tree__row`);

/* En una ventana estrecha se ve un solo panel: como haría una persona, se abre el del asistente. */
async function showAgentPanel(page) {
  await page.locator('#agent-panel').waitFor({ state: 'attached' });
  if (await page.locator('#agent-panel').isVisible()) return;
  await page.locator('.ide__toggles [data-ide-toggle="aside"]').click();
  await page.locator('#agent-panel').waitFor();
}

async function openFile(page, path) {
  await row(page, path).click();
  await page.waitForFunction((name) => document.querySelector('#ide-file [data-file="path"]').textContent === name, path);
  await page.waitForSelector('#ide-monaco .view-line');
}

async function openSecret(page) {
  await row(page, '.env').click();
  await page.click('#ide-ask [data-ask-actions] button');
  await page.waitForSelector('#ide-monaco .view-line');
}

const TERMINAL = '#ide-view-terminal .ide__xterm:not([hidden])';

/* Texto de la pantalla de xterm.js, con espacios normales. */
const screenText = (page, scope = TERMINAL) => page.evaluate((selector) =>
  (document.querySelector(selector + ' .xterm-rows')?.textContent || '').replace(/ /g, ' '), scope);

async function seen(page, text, times = 1, scope = TERMINAL) {
  await page.waitForFunction(([selector, wanted, count]) => {
    const rows = (document.querySelector(selector + ' .xterm-rows')?.textContent || '').replace(/ /g, ' ');
    return rows.split(wanted).length - 1 >= count;
  }, [scope, text, times], { timeout: 20000 });
}

async function openTerminal(page) {
  await page.keyboard.press('Control+Backquote');
  await page.waitForFunction((selector) => /\S/.test(document.querySelector(selector + ' .xterm-rows')?.textContent || ''), TERMINAL, { timeout: 20000 });
}

/* Centro de un carácter de `text` en la última fila que lo muestra. */
async function textPoint(page, text, scope = TERMINAL) {
  const point = await page.evaluate(([selector, wanted]) => {
    for (const row of [...document.querySelectorAll(selector + ' .xterm-rows > div')].reverse()) {
      const walker = document.createTreeWalker(row, NodeFilter.SHOW_TEXT);
      const nodes = [];
      let all = '';
      while (walker.nextNode()) {
        nodes.push([walker.currentNode, all.length]);
        all += walker.currentNode.data;
      }
      const at = all.replace(/ /g, ' ').lastIndexOf(wanted);
      if (at < 0) continue;
      const target = at + 1;
      const [node, start] = nodes.filter(([, offset]) => offset <= target).pop();
      const range = document.createRange();
      range.setStart(node, target - start);
      range.setEnd(node, target - start + 1);
      const box = range.getBoundingClientRect();
      return { x: box.x + box.width / 2, y: box.y + box.height / 2 };
    }
    return null;
  }, [scope, text]);
  check(point, `No aparece «${text}» en la terminal`);
  return point;
}

async function clickText(page, text, scope) {
  const point = await textPoint(page, text, scope);
  await page.mouse.move(point.x, point.y);
  await page.waitForTimeout(150);
  await page.mouse.click(point.x, point.y);
}

async function inspect({ screen, viewport, colorScheme }) {
  const user = screen.user === undefined ? 'dev-local' : screen.user;
  const ctx = await context(user, { colorScheme, viewport: { width: viewport.width, height: viewport.height } });
  const page = await ctx.newPage();
  const label = `${screen.name}-${viewport.name}-${colorScheme}`;
  const external = [];
  const errors = [];
  page.on('request', (request) => {
    if (!request.url().startsWith(origin) && !/^(data|blob):/.test(request.url())) external.push(request.url());
  });
  page.on('response', (response) => {
    const line = `${response.status()} ${new URL(response.url()).pathname}`;
    if (response.status() >= 400 && !(screen.name === '404' && response.request().isNavigationRequest()) && !screen.expected?.test(line)) errors.push(line);
  });
  page.on('pageerror', (error) => errors.push(String(error)));
  page.on('console', (message) => {
    if (message.type() === 'error' && !message.text().startsWith('Failed to load resource')) errors.push(message.text());
  });
  await page.goto(origin + screen.path, { waitUntil: 'networkidle' });
  if (screen.click) await page.click(screen.click);
  if (screen.act) await screen.act(page);
  if (screen.open) {
    await page.evaluate((id) => document.querySelector(`[data-dialog-open="${id}"]`).click(), screen.open);
    await page.waitForSelector(`#${screen.open}[open]`);
    await page.waitForLoadState('networkidle');
  }
  await page.evaluate(() => document.fonts.ready);
  const facts = await page.evaluate(() => {
    const visible = (el) => el.checkVisibility({ visibilityProperty: true, opacityProperty: false }) && el.getClientRects().length > 0;
    const scope = document.querySelector('dialog[open]') || document;
    const controls = [...scope.querySelectorAll('button, select, input:not([type=hidden])')].filter(visible);
    return {
      overflow: document.documentElement.scrollWidth - document.documentElement.clientWidth,
      small: controls.filter((el) => { const r = el.getBoundingClientRect(); return r.width < 24 || r.height < 24; })
        .filter((el) => !el.closest('.sr-only')).map((el) => el.outerHTML.slice(0, 90)),
      fonts: ['Inter Variable', 'JetBrains Mono Variable'].filter((name) => [...document.fonts].some((font) => font.family.replace(/["']/g, '') === name && font.status === 'error')),
      body: getComputedStyle(document.body).fontFamily,
    };
  });
  const axe = await new AxeBuilder({ page }).withTags(TAGS).analyze();
  const violations = axe.violations.map((item) => ({
    id: item.id, impact: item.impact, nodes: item.nodes.length,
    targets: item.nodes.slice(0, 4).map((node) => `${node.target.join(' ')} — ${(node.any[0] || node.all[0] || node.none[0] || {}).message || ''}`),
  }));
  if (config.shots) await page.screenshot({ path: join(config.shots, label + '.png') });
  report.screens.push({ label, violations, external, errors, ...facts });
  for (const item of violations) failures.push(`${label}: axe ${item.id} (${item.impact}, ${item.nodes}) ${item.targets[0]}`);
  if (facts.overflow > 0) failures.push(`${label}: desborde horizontal de ${facts.overflow}px`);
  for (const html of facts.small) failures.push(`${label}: objetivo menor de 24 px ${html}`);
  for (const font of facts.fonts) failures.push(`${label}: no cargó la fuente ${font}`);
  if (!facts.body.includes('Inter Variable')) failures.push(`${label}: la interfaz no usa Inter`);
  for (const url of external) failures.push(`${label}: petición externa ${url}`);
  for (const error of errors) failures.push(`${label}: consola ${error}`);
  await ctx.close();
}

const onDisk = (path) => readFile(join(ids.editorFolder, path), 'utf8');
const exists = (path) => access(join(ids.editorFolder, path)).then(() => true, () => false);

function check(condition, message) {
  if (!condition) throw new Error(message);
}

const focused = (page) => page.evaluate(() => {
  const el = document.activeElement;
  return { id: el.id, label: el.getAttribute('aria-label') || el.textContent.trim().slice(0, 40), sidebar: Boolean(el.closest('#sidebar')), dialog: el.closest('dialog')?.id || null };
});

const flows = {
  async 'enlace para saltar al contenido'(page) {
    await page.goto(origin + '/accounts/profile/');
    await page.keyboard.press('Tab');
    check((await focused(page)).label === 'Ir al contenido', 'El primer foco no es el enlace de salto');
    await page.keyboard.press('Enter');
    check((await focused(page)).id === 'content', 'El enlace no lleva el foco al contenido');
  },
  async 'cada control enfocado por teclado muestra un indicador'(page) {
    for (const path of ['/accounts/profile/', '/chat/', '/audit/', `/agents/${ids.waiting}/`, '/models/', '/models/tasks/', '/accounts/settings/', `/projects/${ids.openPanels}/`]) {
      await page.goto(origin + path, { waitUntil: 'networkidle' });
      await page.evaluate(() => { document.activeElement.blur(); });
      for (let step = 0; step < 45; step++) {
        await page.keyboard.press('Tab');
        const state = await page.evaluate(() => {
          let el = document.activeElement;
          if (!el || el === document.body) return null;
          // xterm.js recibe el teclado en una entrada invisible; el indicador está en su pantalla.
          if (el.matches('.xterm-helper-textarea')) el = el.closest('.ide__xterm-screen');
          const style = getComputedStyle(el);
          const box = el.getBoundingClientRect();
          return { html: el.outerHTML.slice(0, 80), ring: style.outlineStyle !== 'none' && parseFloat(style.outlineWidth) >= 1, seen: box.width > 0 && box.bottom > 0 && box.top < innerHeight };
        });
        if (!state) break;
        check(state.ring, `Sin indicador de foco en ${path}: ${state.html}`);
        check(state.seen, `Foco fuera de la vista en ${path}: ${state.html}`);
      }
    }
  },
  async 'la barra lateral contraída sale del orden de foco y recuerda su estado'(page) {
    await page.goto(origin + '/chat/');
    await page.keyboard.press('Control+b');
    check(await page.getAttribute('#app', 'data-sidebar') === 'collapsed', 'Ctrl+B no contrae la barra');
    check(!(await page.isVisible('#sidebar')), 'La barra contraída sigue visible');
    check(await page.getAttribute('#main [data-sidebar-toggle]', 'aria-expanded') === 'false', 'aria-expanded no se actualiza');
    await page.reload();
    check(await page.getAttribute('#app', 'data-sidebar') === 'collapsed', 'No recuerda el estado');
    await page.keyboard.press('Control+b');
    check(await page.isVisible('#sidebar'), 'Ctrl+B no restaura la barra');
  },
  async 'el cajón móvil retiene el foco y Escape lo devuelve'(page) {
    await page.setViewportSize({ width: 390, height: 844 });
    await page.goto(origin + '/accounts/profile/');
    await page.click('#main [data-sidebar-toggle]');
    check((await focused(page)).sidebar, 'El foco no entra en el cajón');
    check(await page.evaluate(() => document.getElementById('main').inert), 'El contenido sigue activo detrás del cajón');
    await page.keyboard.press('Escape');
    check(await page.getAttribute('#app', 'data-sidebar') === 'closed', 'Escape no cierra el cajón');
    check((await focused(page)).label === 'Barra lateral', 'El foco no vuelve al botón');
  },
  async 'los diálogos toman el foco, cierran con Escape y lo devuelven'(page) {
    await page.goto(origin + '/projects/');
    await page.focus('[data-dialog-open="new-workspace-dialog"]');
    await page.keyboard.press('Enter');
    check((await focused(page)).dialog === 'new-workspace-dialog', 'El foco no entra en el diálogo');
    await page.keyboard.press('Escape');
    check((await focused(page)).label === 'Registrar workspace', 'El foco no vuelve a quien lo abrió');
    await page.keyboard.press('Control+/');
    check(await page.isVisible('#shortcuts-dialog'), 'Ctrl+/ no abre los atajos');
  },
  async 'eliminar pide confirmación y cancelar no borra'(page) {
    await page.goto(origin + '/chat/');
    const before = await page.locator('#thread-table .list__item').count();
    await page.locator('#thread-table .icon-btn--danger').first().click();
    check((await focused(page)).label === 'Cancelar', 'La opción segura no recibe el foco');
    await page.keyboard.press('Enter');
    check(await page.locator('#thread-table .list__item').count() === before, 'Cancelar eliminó la conversación');
    await page.locator('#thread-table .icon-btn--danger').first().click();
    await Promise.all([page.waitForNavigation(), page.click('#confirm-dialog [data-confirm-ok]')]);
    await page.goto(origin + '/chat/');
    check(await page.locator('#thread-table .list__item').count() === before - 1, 'Confirmar no eliminó la conversación');
  },
  async 'el envío queda ocupado y no se duplica'(page) {
    await page.goto(origin + '/accounts/settings/');
    let posts = 0;
    const form = 'form[data-busy]:has(#id_theme)';
    const url = await page.getAttribute(form, 'action');
    await page.route('**' + url, async (route) => { posts += 1; await new Promise((done) => setTimeout(done, 700)); await route.continue(); });
    const busy = await page.evaluate((selector) => {
      const el = document.querySelector(selector);
      el.requestSubmit();
      el.requestSubmit();
      return el.querySelector('button[type=submit]').getAttribute('aria-busy');
    }, form);
    check(busy === 'true', 'El botón no indica el envío en curso');
    await page.waitForLoadState('networkidle');
    await page.waitForTimeout(900);
    check(posts === 1, `Se enviaron ${posts} peticiones`);
  },
  async 'los errores de formulario quedan asociados a su campo'(page) {
    await page.goto(origin + '/audit/?start=2002-01-01&end=2001-01-02');
    const end = page.locator('#id_end');
    check(await end.getAttribute('aria-invalid') === 'true', 'El campo no se marca como no válido');
    const described = (await end.getAttribute('aria-describedby') || '').split(' ');
    const texts = await Promise.all(described.filter(Boolean).map((id) => page.locator('#' + id).innerText()));
    check(texts.join(' ').includes('fecha final'), 'El error no está en aria-describedby');
  },
  async 'el tema cambia al instante y se guarda en la cuenta'(page) {
    await page.goto(origin + '/accounts/profile/');
    for (const theme of ['dark', 'light', 'system']) {
      await Promise.all([page.waitForResponse((response) => response.request().method() === 'POST'), page.click(`[data-theme-set="${theme}"]`)]);
      await page.waitForFunction((value) => document.querySelector(`[data-theme-set="${value}"]`).getAttribute('aria-pressed') === 'true', theme);
      await page.reload();
      check(await page.evaluate(() => document.documentElement.dataset.themePref) === theme, `No se guardó ${theme}`);
    }
  },
  async 'los campos de un proveedor aparecen sólo al elegirlo'(page) {
    await page.goto(origin + '/models/tasks/');
    const source = page.locator('#id_chat-source');
    const model = page.locator('#id_chat-model');
    check(!(await model.isVisible()), 'El identificador se ve sin elegir un proveedor');
    await source.selectOption(`remote:${ids.provider}`);
    check(await model.isVisible(), 'El identificador no aparece al elegir un proveedor');
    check(await page.locator('#id_fast-model').inputValue() === 'gpt-ejemplo', 'No se muestra el modelo ya asignado');
    await source.selectOption('default');
    check(!(await model.isVisible()), 'El identificador sigue visible');
  },
  async 'comprobar un proveedor responde en su fila sin recargar'(page) {
    await page.route('**/models/providers/*/check/', (route) => route.fulfill({ json: { ok: true, message: 'Conexión correcta.', models: ['a', 'b'] } }));
    await page.goto(origin + '/models/providers/');
    const row = page.locator('.list__item', { hasText: 'OpenAI del equipo' });
    await row.getByRole('button', { name: /Comprobar conexión/ }).click();
    await row.getByText('Conexión correcta. Modelos disponibles: 2.').waitFor();
    check(await row.locator('button[aria-busy]').count() === 0, 'El botón sigue ocupado');
  },
  async 'el avance de una descarga se actualiza en la página'(page) {
    const item = { id: 0, status: 'downloading', status_label: 'Descargando', error: '', total_bytes: 4294967296, downloaded_bytes: 1073741824, bytes_per_second: 10485760, seconds_remaining: 307 };
    await page.route('**/runtime/downloads/events/', async (route) => {
      const id = Number(await page.locator('[data-download]').first().getAttribute('data-download'));
      const name = 'modelo.gguf';
      const frames = [{ ...item, id }, { ...item, id, status: 'completed', status_label: 'Completada', downloaded_bytes: item.total_bytes }]
        .map((value) => `event: downloads\ndata: ${JSON.stringify({ downloads: [{ ...value, file_name: name }] })}\n\n`);
      await route.fulfill({ contentType: 'text/event-stream', body: frames.join('') + 'event: done\ndata: {}\n\n' });
    });
    await page.goto(origin + '/models/explore/');
    const row = page.locator('[data-download]').first();
    await row.getByText('Completada').waitFor();
    check((await row.innerText()).includes('4,0 GB de 4,0 GB'), 'El tamaño no se actualiza');
    check(await row.getByRole('button').count() === 0, 'Una descarga terminada conserva sus acciones');
    await page.getByText('Descarga completada: modelo.gguf').waitFor();
  },
  async 'los paneles del IDE cambian de tamaño con ratón y teclado y lo recuerdan'(page) {
    const path = origin + `/projects/${ids.workspace}/`;
    const saved = () => page.waitForResponse((response) => response.url().endsWith('/layout/') && response.status() === 204);
    const size = (id, side) => page.evaluate(([name, key]) => Math.round(document.getElementById(name).getBoundingClientRect()[key]), [id, side]);
    await page.goto(path);
    await Promise.all([saved(), page.keyboard.press('Control+Shift+E')]);
    const before = await size('ide-side', 'width');
    const box = await page.locator('[data-ide-splitter="side"]').boundingBox();
    await page.mouse.move(box.x + box.width / 2, box.y + 200);
    await page.mouse.down();
    await page.mouse.move(box.x + box.width / 2 + 30, box.y + 200);
    await page.mouse.move(box.x + box.width / 2 + 60, box.y + 200);
    await Promise.all([saved(), page.mouse.up()]);
    check(await size('ide-side', 'width') === before + 60, 'Arrastrar no cambia el ancho');
    await page.focus('[data-ide-splitter="side"]');
    await Promise.all([saved(), page.keyboard.press('ArrowLeft')]);
    check(await size('ide-side', 'width') === before + 44, 'Las flechas no cambian el ancho');
    check(await page.getAttribute('[data-ide-splitter="side"]', 'aria-valuenow') === String(before + 44), 'aria-valuenow no se actualiza');
    await page.focus('[data-ide-splitter="aside"]');
    const aside = await size('ide-aside', 'width');
    await page.keyboard.press('ArrowLeft');
    check(await size('ide-aside', 'width') === aside + 16, 'La flecha izquierda no agranda el panel derecho');
    await page.keyboard.press('End');
    check(await size('ide-center', 'width') >= 240, 'El tamaño máximo deja al editor sin sitio');
    await Promise.all([saved(), page.keyboard.press('Home')]);
    await Promise.all([saved(), page.keyboard.press('Control+j')]);
    await page.focus('[data-ide-splitter="panel"]');
    const height = await size('ide-panel', 'height');
    await Promise.all([saved(), page.keyboard.press('ArrowUp')]);
    await Promise.all([saved(), page.click('[data-ide-panel-view="problems"]')]);
    await page.reload();
    check(await size('ide-side', 'width') === before + 44, 'No recuerda el ancho');
    check(await size('ide-panel', 'height') === height + 16, 'No recuerda el alto del panel inferior');
    check(await page.isVisible('#ide-view-problems'), 'No recuerda la vista del panel inferior');
    await Promise.all([saved(), page.click('[aria-label="Cerrar el panel inferior"]')]);
    check((await focused(page)).label === 'Panel inferior', 'Cerrar el panel pierde el foco');
    await page.reload();
    check(!(await page.isVisible('#ide-panel')), 'No recuerda que el panel estaba cerrado');
  },
  async 'los atajos y la barra de actividad del IDE funcionan con teclado'(page) {
    await page.goto(origin + `/projects/${ids.workspace}/?view=explorer`);
    check(!page.url().includes('view='), 'La vista sigue fijada en la dirección');
    await page.keyboard.press('Control+b');
    check(!(await page.isVisible('#ide-side')), 'Ctrl+B no cierra el panel lateral');
    check(!(await page.isVisible('#sidebar')), 'Ctrl+B abre el menú general');
    check(await page.locator('.ide__activity[aria-selected="true"]').count() === 0, 'Una vista oculta sigue seleccionada');
    await page.keyboard.press('Control+Shift+F');
    check((await focused(page)).id === 'q', 'Ctrl+Mayús+F no lleva al buscador');
    await page.keyboard.press('Control+Shift+G');
    check((await focused(page)).id === 'ide-view-git', 'Ctrl+Mayús+G no abre Git');
    await page.keyboard.press('Control+Shift+E');
    check(await page.isVisible('#ide-view-explorer'), 'Ctrl+Mayús+E no abre el explorador');
    await page.focus('#ide-tab-explorer');
    await page.keyboard.press('End');
    check((await focused(page)).id === 'ide-tab-audit', 'Fin no lleva a la última vista');
    await page.keyboard.press('ArrowDown');
    await page.keyboard.press('ArrowDown');
    await page.keyboard.press('Space');
    check(await page.isVisible('#ide-view-search'), 'Espacio no abre la vista enfocada');
    await page.keyboard.press('Enter');
    check(!(await page.isVisible('#ide-side')), 'Activar la vista abierta no la cierra');
    await page.keyboard.press('Enter');
    await page.click('[aria-label="Menú de KronCode"]');
    check(await page.isVisible('#sidebar'), 'El menú general no se abre');
    await page.goto(origin + '/projects/');
    check(await page.isVisible('#sidebar'), 'El IDE cambió el estado guardado de la barra lateral');
  },
  async 'en una ventana estrecha el IDE muestra un panel cada vez'(page) {
    await page.setViewportSize({ width: 390, height: 844 });
    await page.goto(origin + `/projects/${ids.workspace}/?view=explorer`);
    check(await page.isVisible('#ide-side') && !(await page.isVisible('#ide-center')), 'El explorador no ocupa la ventana');
    await page.click('[data-ide-toggle="aside"]');
    check(await page.isVisible('#ide-aside') && !(await page.isVisible('#ide-side')), 'El asistente no sustituye al explorador');
    await page.click('[data-ide-toggle="aside"]');
    check(await page.isVisible('#ide-home'), 'Cerrar el panel no devuelve el editor');
    await page.click('[data-ide-toggle="side"]');
    await page.click('[data-ide-toggle="panel"]');
    check(await page.isVisible('#ide-panel') && await page.isVisible('#ide-home'), 'El panel inferior no aparece');
    await page.setViewportSize({ width: 1280, height: 800 });
    await page.waitForFunction(() => document.getElementById('ide-aside').getClientRects().length > 0);
    check(await page.isVisible('#ide-side'), 'Al ensanchar no vuelven los paneles');
  },
  async 'el editor abre, edita y guarda varios lenguajes sin conexión'(page) {
    const problems = [];
    await page.route((url) => url.origin !== origin, (route) => { problems.push(`petición externa ${route.request().url()}`); return route.abort(); });
    page.on('pageerror', (error) => problems.push(String(error)));
    page.on('console', (message) => { if (message.type() === 'error') problems.push(message.text()); });
    const workers = [];
    page.on('worker', (worker) => workers.push(worker.url()));
    await page.goto(origin + `/projects/${ids.editor}/?view=explorer`);
    await row(page, 'web').click();
    for (const path of ['app.py', 'main.js', 'tipos.ts', 'datos.json', 'web/estilo.css', 'web/index.html']) {
      await openFile(page, path);
      await page.waitForFunction(() => new Set([...document.querySelectorAll('#ide-monaco .view-line span span')].map((el) => getComputedStyle(el).color)).size > 1);
    }
    check(await page.locator('#ide-editor-tabs .ide__tab').count() === 6, 'Faltan pestañas');
    await page.waitForFunction(() => document.querySelector('#ide-file-status [data-file="language"]').textContent === 'HTML');
    await page.click('#ide-editor-tabs [title="main.js"]');
    await page.keyboard.press('Control+End');
    await page.keyboard.type('tot');
    await page.keyboard.press('Control+Space');
    await page.locator('.suggest-widget.visible .monaco-list-row', { hasText: 'total' }).first().waitFor();
    await page.keyboard.press('Escape');
    const tab = page.locator('#ide-editor-tabs [title="main.js"]');
    check((await tab.innerText()).includes('sin guardar'), 'No marca los cambios sin guardar');
    await page.keyboard.press('Control+z');
    await page.waitForFunction(() => !document.querySelector('#ide-editor-tabs [title="main.js"]').textContent.includes('sin guardar'));
    await page.keyboard.type('// fin');
    await page.keyboard.press('Control+s');
    await page.waitForFunction(() => !document.querySelector('#ide-editor-tabs [title="main.js"]').textContent.includes('sin guardar'));
    check((await onDisk('main.js')) === 'const total = 1;\n// fin', 'No guarda en el disco');
    await page.keyboard.press('Control+f');
    await page.waitForSelector('.find-widget.visible');
    check(await page.getAttribute('.find-widget textarea', 'placeholder') === 'Buscar', 'La interfaz del editor no está en español');
    await page.keyboard.press('Escape');
    const background = () => page.evaluate(() => getComputedStyle(document.querySelector('#ide-monaco .monaco-editor')).backgroundColor);
    const light = await background();
    await page.evaluate(() => window.KronCode.theme.apply('dark'));
    await page.waitForFunction((before) => getComputedStyle(document.querySelector('#ide-monaco .monaco-editor')).backgroundColor !== before, light);
    check(await background() === await page.evaluate(() => getComputedStyle(document.getElementById('ide-file')).backgroundColor), 'El editor no usa el fondo del tema');
    check(workers.length >= 2, `Sólo arrancaron ${workers.length} procesos del editor`);
    check(!problems.length, problems.join(' | '));
  },
  async 'el editor conserva cursor, pestañas, codificación y finales de línea'(page) {
    await page.goto(origin + `/projects/${ids.editor}/?view=explorer`);
    await openFile(page, 'app.py');
    await page.keyboard.press('Control+End');
    const position = () => page.innerText('#ide-file-status [data-file="position"]');
    const last = await position();
    check(last.startsWith('Línea 7'), `El cursor no baja: ${last}`);
    await openFile(page, 'windows.txt');
    check(await page.innerText('#ide-file-status [data-file="ending"]') === 'CRLF', 'No indica CRLF');
    await page.keyboard.press('Control+End');
    await page.keyboard.type('tres\ncuatro');
    await page.click('#ide-file [data-file="save"]');
    await page.waitForFunction(() => !document.querySelector('#ide-editor-tabs [aria-selected="true"]').textContent.includes('sin guardar'));
    check((await onDisk('windows.txt')) === 'uno\r\ndos\r\ntres\r\ncuatro', 'No conserva CRLF');
    await page.click('#ide-editor-tabs [title="app.py"]');
    check(await position() === last, 'No recuerda el cursor');
    await openFile(page, 'mezcla.txt');
    await page.locator('#toasts', { hasText: 'mezcla finales de línea' }).waitFor();
    await openFile(page, 'antiguo.txt');
    check(await page.innerText('#ide-file-status [data-file="encoding"]') === 'Windows-1252', 'No indica la codificación');
    await page.keyboard.type('日');
    await page.keyboard.press('Control+s');
    await page.getByRole('button', { name: 'Guardar como UTF-8' }).click();
    await page.waitForFunction(() => document.querySelector('#ide-file-status [data-file="encoding"]').textContent === 'UTF-8');
    check((await onDisk('antiguo.txt')) === '日año\n', 'No guarda como UTF-8');
    await page.reload();
    await page.waitForSelector('#ide-editor-tabs [title="antiguo.txt"][aria-selected="true"]');
    check(await page.locator('#ide-editor-tabs .ide__tab').count() === 4, 'No recupera las pestañas');
    await row(page, 'imagen.bin').click();
    await page.locator('#toasts', { hasText: 'binario' }).waitFor();
  },
  async 'el editor avisa de conflictos y de cambios sin guardar'(page) {
    const file = join(ids.editorFolder, 'datos.json');
    await page.goto(origin + `/projects/${ids.editor}/?view=explorer`);
    await openFile(page, 'datos.json');
    const edit = async (text) => { await page.locator('#ide-monaco .monaco-editor').first().click(); await page.keyboard.press('Control+End'); await page.keyboard.type(text); };
    const clean = () => page.waitForFunction(() => !document.querySelector('#ide-editor-tabs [aria-selected="true"]').textContent.includes('sin guardar'));
    await edit('1');
    await writeFile(file, '{"otro": 1}\n');
    await page.keyboard.press('Control+s');
    await page.getByRole('button', { name: 'Cancelar' }).click();
    check((await onDisk('datos.json')) === '{"otro": 1}\n', 'Sobrescribió sin permiso');
    await page.keyboard.press('Control+s');
    await page.getByRole('button', { name: 'Cargar la del disco' }).click();
    await clean();
    check((await page.innerText('#ide-monaco .view-lines')).includes('otro'), 'No carga la versión del disco');
    await edit('2');
    await writeFile(file, '{"otro": 3}\n');
    await page.keyboard.press('Control+s');
    await page.getByRole('button', { name: 'Sobrescribir' }).click();
    await clean();
    check((await onDisk('datos.json')) === '{"otro": 1}\n2', 'No sobrescribe');
    await edit('3');
    await page.keyboard.press('Alt+w');
    await page.waitForSelector('#ide-ask[open]');
    check((await focused(page)).label === 'Cancelar', 'El foco no empieza en Cancelar');
    await page.keyboard.press('Escape');
    check(await page.locator('#ide-editor-tabs .ide__tab').count() === 1, 'Cancelar cierra la pestaña');
    const dialogs = [];
    page.on('dialog', (dialog) => { dialogs.push(dialog.type()); return dialog.dismiss(); });
    await page.evaluate(() => { location.href = '/chat/'; });
    await page.waitForTimeout(500);
    check(dialogs[0] === 'beforeunload' && page.url().includes('/projects/'), 'Salir descarta los cambios sin avisar');
    await page.fill('#ide-task', 'Revisa los datos');
    await page.click('#ide-aside button[type="submit"]');
    await page.getByText('Hay cambios sin guardar en: datos.json').waitFor();
    await page.getByRole('button', { name: 'Cancelar' }).click();
    await page.keyboard.press('Alt+w');
    await page.getByRole('button', { name: 'Guardar y cerrar' }).click();
    await page.waitForFunction(() => !document.querySelector('#ide-editor-tabs .ide__tab'));
    check((await onDisk('datos.json')) === '{"otro": 1}\n23', 'No guarda al cerrar');
    check((await focused(page)).id === 'ide-tab-home', 'Cerrar la última pestaña pierde el foco');
  },
  async 'Ctrl+P abre archivos por nombre y Ctrl+G va a una línea'(page) {
    await page.goto(origin + `/projects/${ids.editor}/?view=explorer`);
    const options = () => page.$$eval('#ide-quick-list [role="option"]', (items) => items.map((item) => item.dataset.path));
    await page.keyboard.press('Control+p');
    await page.waitForSelector('#ide-quick-list [role="option"]');
    check((await focused(page)).id === 'ide-quick-input', 'Ctrl+P no lleva el foco al campo');
    const all = await options();
    check(all.includes('web/pages/app.py') && all.includes('.env'), 'Faltan archivos en la lista');
    check(!all.some((path) => path.endsWith('.log') || path.startsWith('build/')), 'Muestra archivos de .gitignore');
    const elapsed = await page.evaluate(() => {
      const input = document.getElementById('ide-quick-input');
      const start = performance.now();
      input.value = 'estilo';
      input.dispatchEvent(new Event('input'));
      return performance.now() - start;
    });
    check(elapsed < 100, `Filtrar tarda ${elapsed} ms`);
    check((await options())[0] === 'web/estilo.css', 'La mejor coincidencia no va primero');
    await page.fill('#ide-quick-input', 'pgsapp');
    check((await options())[0] === 'web/pages/app.py', 'No encuentra por letras sueltas de la ruta');
    await page.fill('#ide-quick-input', 'registro');
    await page.getByText('Ningún archivo coincide con «registro».').waitFor();
    await page.fill('#ide-quick-input', 'app');
    await page.keyboard.press('ArrowDown');
    const second = await page.$eval('#ide-quick-list [aria-selected="true"]', (item) => item.dataset.path);
    check(await page.getAttribute('#ide-quick-input', 'aria-activedescendant') !== null, 'El campo no indica la opción activa');
    await page.keyboard.press('Escape');
    check(await page.locator('#ide-tab-home[aria-selected="true"]').count() === 1, 'Escape abre un archivo');
    await page.keyboard.press('Control+p');
    await page.keyboard.type('app.py:5');
    await page.keyboard.press('Enter');
    await page.waitForFunction(() => document.querySelector('[data-file="position"]').textContent === 'Línea 5, columna 1');
    check(await page.textContent('#ide-file [data-file="path"]') === 'app.py', 'No abre el primero de la lista');
    check((await focused(page)).dialog === null && await page.evaluate(() => document.activeElement.closest('#ide-monaco') !== null), 'El foco no vuelve al editor');
    await page.keyboard.press('Control+g');
    check(await page.inputValue('#ide-quick-input') === ':', 'Ctrl+G no prepara el número de línea');
    await page.keyboard.type('2');
    await page.keyboard.press('Enter');
    await page.waitForFunction(() => document.querySelector('[data-file="position"]').textContent === 'Línea 2, columna 1');
    await page.keyboard.press('Control+p');
    await page.waitForSelector('#ide-quick-list [role="option"]');
    check((await options())[0] !== 'app.py', 'Propone el archivo que ya está abierto');
    await page.fill('#ide-quick-input', 'app');
    await page.locator(`#ide-quick-list [data-path="${second}"]`).click();
    await page.waitForFunction((name) => document.querySelector('#ide-file [data-file="path"]').textContent === name, second);
  },
  async 'el visor de diferencias compara lado a lado y en línea'(page) {
    await page.goto(origin + `/projects/${ids.editor}/?view=explorer`);
    await openFile(page, 'main.js');
    await page.locator('#ide-monaco .monaco-editor').first().click();
    await page.keyboard.press('Control+End');
    await page.keyboard.type('const extra = 2;');
    await page.click('[data-file="compare"]');
    const count = (text) => page.waitForFunction((value) => document.querySelector('[data-diff="count"]').textContent === value, text);
    await count('1 cambio');
    check(await page.$eval('#ide-diff .editor.original', (el) => el.getBoundingClientRect().width) > 200, 'No muestra dos columnas');
    check(await page.locator('#ide-diff .line-insert, #ide-diff .char-insert').count() > 0, 'No marca lo añadido');
    const background = await page.$eval('#ide-diff .line-insert', (el) => getComputedStyle(el).backgroundColor);
    check(!/rgba\(0, 0, 0, 0\)|transparent/.test(background), 'Lo añadido no tiene color');
    await page.getByRole('button', { name: 'En línea' }).click();
    // En línea, del lado original sólo queda el margen con sus números de línea.
    await page.waitForFunction(() => document.querySelector('#ide-diff .editor.original').getBoundingClientRect().width < 80);
    check(await page.getAttribute('[data-diff-mode="inline"]', 'aria-pressed') === 'true', 'El selector no indica la vista');
    await page.getByRole('button', { name: 'Cambio siguiente' }).click();
    check(await page.evaluate(() => document.activeElement.closest('#ide-diff-host') !== null), 'Ir al cambio no lleva el foco al texto');
    await page.keyboard.press('End');
    await page.keyboard.type(' // desde la comparación');
    await page.keyboard.press('Control+s');
    await count('Sin diferencias');
    check((await onDisk('main.js')).endsWith('const extra = 2; // desde la comparación'), 'Ctrl+S en la comparación no guarda el archivo');
    await writeFile(join(ids.editorFolder, 'main.js'), 'const total = 9;\n');
    await page.locator('#ide-editor-tabs [title="main.js"]').click();
    await page.keyboard.press('End');
    await page.keyboard.type(';');
    await page.keyboard.press('Control+s');
    await page.locator('#ide-ask').getByRole('button', { name: 'Comparar', exact: true }).click();
    await page.waitForFunction(() => !document.getElementById('ide-diff').hidden);
    check(await page.locator('#ide-editor-tabs .ide__tab').count() === 2, 'Abre otra comparación del mismo archivo');
    await page.waitForFunction(() => document.getElementById('ide-diff-host').innerText.replace(/\u00a0/g, ' ').includes('const total = 9;'));
    check((await onDisk('main.js')) === 'const total = 9;\n', 'Comparar guardó el archivo');
    await page.locator('#ide-editor-tabs [title="main.js"]').click();
    await page.keyboard.press('Alt+w');
    await page.getByRole('button', { name: 'Cerrar sin guardar' }).click();
    await page.waitForFunction(() => !document.querySelector('#ide-editor-tabs .ide__tab'));
    check(await page.locator('#ide-tab-home[aria-selected="true"]').count() === 1, 'La comparación sigue abierta sin su archivo');
  },
  async 'el explorador crea, renombra y elimina con teclado'(page) {
    await page.goto(origin + `/projects/${ids.editor}/?view=explorer`);
    await page.locator('#ide-tree [data-path="web"]').focus();
    await page.keyboard.press('ArrowRight');
    await page.waitForSelector('#ide-tree [data-path="web/pages"]');
    await page.keyboard.press('ArrowRight');
    check((await focused(page)).label === 'pages', 'La flecha derecha no entra en la carpeta');
    await page.click('[data-explorer="file"]');
    check(await page.inputValue('#ide-name-path') === 'web/pages/', 'No propone la carpeta elegida');
    await page.keyboard.press('End');
    await page.keyboard.type('app.py');
    await page.keyboard.press('Enter');
    await page.waitForSelector('#ide-name-error:not([hidden])');
    await page.fill('#ide-name-path', 'web/pages/nuevo.py');
    await page.keyboard.press('Enter');
    await page.waitForSelector('#ide-editor-tabs [title="web/pages/nuevo.py"]');
    await page.waitForSelector('#ide-monaco .view-line');
    await page.locator('#ide-monaco .monaco-editor').first().click();
    await page.keyboard.type('x = 1');
    await page.locator('#ide-tree [data-path="web/pages"]').focus();
    await row(page, 'web/pages/nuevo.py').click();
    await page.locator('#ide-tree [data-path="web/pages/nuevo.py"]').focus();
    await page.keyboard.press('F2');
    check(await page.evaluate(() => getSelection().toString()) === 'nuevo', 'No selecciona el nombre');
    await page.keyboard.type('hecho');
    await page.keyboard.press('Enter');
    await page.waitForSelector('#ide-editor-tabs [title="web/pages/hecho.py"]');
    await page.waitForFunction(() => document.activeElement.dataset.path === 'web/pages/hecho.py');
    check((await page.innerText('#ide-editor-tabs [title="web/pages/hecho.py"]')).includes('sin guardar'), 'Renombrar pierde los cambios');
    await page.keyboard.press('Control+s');
    await page.waitForFunction(() => !document.querySelector('#ide-editor-tabs [aria-selected="true"]').textContent.includes('sin guardar'));
    check((await onDisk('web/pages/hecho.py')) === 'x = 1', 'No guarda en la ruta nueva');
    await page.locator('#ide-tree [data-path="web/pages"]').focus();
    await page.keyboard.press('ArrowLeft');
    await page.keyboard.press('Delete');
    await page.getByRole('button', { name: 'Eliminar', exact: true }).last().click();
    await page.getByText('contiene 2 elementos').waitFor();
    await page.getByRole('button', { name: 'Eliminar todo' }).click();
    await page.waitForFunction(() => !document.querySelector('#ide-editor-tabs .ide__tab'));
    check(!(await exists('web/pages')), 'No elimina la carpeta');
    await page.waitForFunction(() => document.activeElement.dataset.path === 'web');
    await openSecret(page);
    check(await page.isVisible('#ide-file [data-file="sensitive"]'), 'No avisa de que el archivo está excluido');
    await page.reload();
    await page.waitForSelector('#ide-tree [data-path=".env"]');
    check(await page.locator('#ide-editor-tabs .ide__tab').count() === 0, 'Reabre un archivo con credenciales sin preguntar');
  },
  async 'buscar abre el resultado y conserva las pestañas'(page) {
    await page.goto(origin + `/projects/${ids.editor}/?view=explorer`);
    await openFile(page, 'windows.txt');
    await page.keyboard.type('sin guardar ');
    await page.keyboard.press('Control+Shift+F');
    await page.keyboard.type('return sum');
    await page.keyboard.press('Enter');
    await page.click('[data-open="app.py"]');
    await page.waitForFunction(() => document.querySelector('#ide-file-status [data-file="position"]').textContent.startsWith('Línea 6,'));
    check(await page.locator('#ide-editor-tabs .ide__tab').count() === 2, 'La búsqueda pierde las pestañas');
    await page.click('[data-search-clear]');
    await page.waitForFunction(() => !document.querySelector('[data-open]'));
  },
  async 'la búsqueda filtra con regex y glob, previsualiza el diff y reemplaza en varios archivos'(page) {
    await page.goto(origin + `/projects/${ids.workspace}/?view=explorer`);
    await row(page, 'src').click();
    await page.waitForSelector('#ide-tree [data-path="src/orders.py"]');
    await openFile(page, 'src/orders.py');
    await page.keyboard.press('Control+Shift+F');
    await page.click('[data-search-opt="regex"]');
    await page.fill('#q', '(sin_cerrar');
    await page.keyboard.press('Enter');
    await page.waitForSelector('#ide-search-error:not([hidden])');
    check(await page.getAttribute('#q', 'aria-invalid') === 'true', 'No marca la regex inválida');

    await page.fill('#q', 'total\\(');
    await page.fill('#ide-search-glob', '*.py');
    await page.keyboard.press('Enter');
    await page.waitForSelector('.ide__result[data-open="src/orders.py"]');
    check(await page.locator('.ide__result').count() === 1, 'El filtro glob no excluyó README.md');

    await page.click('[data-search-opt="regex"]');
    await page.fill('#ide-search-glob', '');
    await page.fill('#q', 'total');
    await page.click('[data-search-mode="replace"]');
    await page.fill('#ide-replace-input', 'importe_total');
    await page.click('[data-replace-preview]');
    await page.waitForSelector('.ide__replace-item');
    check(await page.locator('.ide__replace-item').count() === 2, 'La vista previa no lista los 2 archivos');

    await page.click('[data-replace-diff="src/orders.py"]');
    await page.waitForFunction(() => !document.getElementById('ide-diff').hidden);
    await page.waitForFunction(() => document.getElementById('ide-diff-host').innerText.replace(/\u00a0/g, ' ').includes('importe_total'));

    await page.click('[data-replace-apply]');
    await page.waitForSelector('#ide-ask[open]');
    check((await focused(page)).label === 'Cancelar', 'El foco del reemplazo no empieza en Cancelar');
    await page.click('#ide-ask [data-ask-actions] button');
    await page.locator('#toasts', { hasText: 'Reemplazados' }).waitFor();
    await page.click('#ide-editor-tabs [title="src/orders.py"]');
    await page.waitForFunction(() => document.querySelector('#ide-monaco .view-lines').innerText.includes('importe_total'));
  },
  async 'el panel de problemas recoge errores del editor y de pruebas y salta a la línea'(page) {
    await page.goto(origin + `/projects/${ids.editor}/?view=explorer`);
    await page.evaluate(() => window.KronCode.ide.openPanelView('problems'));
    await openFile(page, 'datos.json');
    await page.locator('#ide-monaco .monaco-editor').first().click();
    await page.keyboard.press('Control+End');
    await page.keyboard.type('{invalido');
    await page.waitForSelector('#ide-tab-problems [data-problems-badge]');

    await page.click('#ide-tab-problems');
    await page.waitForSelector('.ide__problem[data-problem-path="datos.json"]');
    await page.evaluate(() => {
      window.KronCode.ide.console.write('Traceback (most recent call last):\n  File "app.py", line 4, in total\n    return sum(items)\nTypeError: fallo simulado\n');
    });
    await page.waitForSelector('.ide__problem[data-problem-path="app.py"]');
    await page.click('[data-problems-filter="error"]');
    await page.click('.ide__problem[data-problem-path="app.py"]');
    await page.waitForFunction(() => document.querySelector('#ide-file [data-file="path"]').textContent === 'app.py');
    await page.waitForFunction(() => document.querySelector('#ide-file-status [data-file="position"]').textContent.startsWith('Línea 4,'));

    await page.click('[data-problems="clear"]');
    await page.waitForFunction(() => !document.querySelector('.ide__problem[data-problem-path="app.py"]'));
    await page.click('#ide-editor-tabs [title="datos.json"]');
    await page.keyboard.press('Alt+w');
    await page.getByRole('button', { name: 'Cerrar sin guardar' }).click();
    await page.waitForFunction(() => !document.querySelector('#ide-tab-problems [data-problems-badge]'));
  },
  async 'la terminal ejecuta comandos, se ajusta al panel y abre rutas en el editor'(page) {
    await page.goto(origin + `/projects/${ids.editor}/?view=explorer`, { waitUntil: 'networkidle' });
    await openTerminal(page);
    check(await page.evaluate(() => Boolean(document.activeElement.closest('.ide__xterm'))), 'Ctrl+` no enfoca la terminal');
    await page.keyboard.type('echo kron-uno');
    await page.keyboard.press('Enter');
    await seen(page, 'kron-uno', 2);

    const rows = () => page.locator(TERMINAL + ' .xterm-rows > div').count();
    await page.focus('[data-ide-splitter="panel"]');
    await page.keyboard.press('Home');
    await page.waitForTimeout(300);
    const small = await rows();
    await page.keyboard.press('End');
    await page.waitForFunction(([selector, before]) => document.querySelectorAll(selector + ' .xterm-rows > div').length > before, [TERMINAL, small]);
    check((await screenText(page)).includes('kron-uno'), 'Cambiar el tamaño perdió la salida');

    await page.locator(TERMINAL + ' .xterm-screen').click();
    await page.keyboard.type('echo app.py:4');
    await page.keyboard.press('Enter');
    await seen(page, 'app.py:4', 2);
    await clickText(page, 'app.py:4');
    await page.waitForFunction(() => document.querySelector('#ide-file [data-file="path"]').textContent === 'app.py');
    await page.waitForFunction(() => document.querySelector('#ide-file-status [data-file="position"]').textContent.startsWith('Línea 4,'));
  },
  async 'la terminal abre varias sesiones, copia, pega, busca y se reinicia'(page) {
    await page.context().grantPermissions(['clipboard-read', 'clipboard-write'], { origin });
    await page.goto(origin + `/projects/${ids.editor}/?view=explorer`, { waitUntil: 'networkidle' });
    await openTerminal(page);
    await page.keyboard.type('echo kron-primera');
    await page.keyboard.press('Enter');
    await seen(page, 'kron-primera', 2);

    await page.click('[data-terminal="new"]');
    await page.waitForFunction(() => document.querySelector('#ide-term-tab-2')?.getAttribute('aria-selected') === 'true');
    await page.waitForFunction((selector) => /\S/.test(document.querySelector(selector + ' .xterm-rows')?.textContent || ''), TERMINAL, { timeout: 20000 });
    await page.keyboard.type('echo kron-segunda');
    await page.keyboard.press('Enter');
    await seen(page, 'kron-segunda', 2);
    await page.click('#ide-term-tab-1');
    const first = await screenText(page);
    check(first.includes('kron-primera') && !first.includes('kron-segunda'), 'Las terminales comparten la salida');

    const point = await textPoint(page, 'kron-primera');
    await page.mouse.dblclick(point.x, point.y);
    await page.keyboard.press('Control+c');
    await page.waitForFunction(async () => (await navigator.clipboard.readText()).includes('kron-primera'));
    await page.evaluate(() => navigator.clipboard.writeText('echo kron-pegado'));
    await page.keyboard.press('Control+v');
    await page.keyboard.press('Enter');
    await seen(page, 'kron-pegado', 2);

    await page.keyboard.press('Control+f');
    check(await page.isVisible('[data-terminal="search"]'), 'Ctrl+F no abre la búsqueda');
    await page.keyboard.type('kron-primera');
    await page.keyboard.press('Enter');
    check(await page.textContent('[data-terminal="search-status"]') === '', 'No encuentra un texto visible');
    await page.fill('[data-terminal="search"] input', 'texto-que-no-esta');
    await page.keyboard.press('Enter');
    check(await page.textContent('[data-terminal="search-status"]') === 'Sin coincidencias', 'No avisa de que no hay coincidencias');
    await page.keyboard.press('Escape');
    check(!(await page.isVisible('[data-terminal="search"]')), 'Escape no cierra la búsqueda');
    check(await page.evaluate(() => Boolean(document.activeElement.closest('.ide__xterm'))), 'El foco no vuelve a la terminal');

    await page.keyboard.press('Control+p');
    await page.waitForSelector('#ide-quick[open]');
    await page.keyboard.press('Escape');

    await page.locator(TERMINAL + ' .xterm-screen').click();
    await page.keyboard.type('exit');
    await page.keyboard.press('Enter');
    await page.waitForSelector(TERMINAL + ' .ide__term-notice:not([hidden])', { timeout: 20000 });
    check((await page.textContent(TERMINAL + ' .ide__term-notice')).includes('La shell terminó'), 'No avisa de que la shell terminó');
    await page.click(TERMINAL + ' .ide__term-notice button');
    await page.waitForSelector(TERMINAL + ' .ide__term-notice', { state: 'hidden' });
    await page.keyboard.type('echo kron-otra-vez');
    await page.keyboard.press('Enter');
    await seen(page, 'kron-otra-vez', 2);

    await page.click('[data-terminal="close"]');
    check(await page.locator('#ide-view-terminal [role="tab"]').count() === 1, 'No se cierra la terminal');
    await page.click('[data-terminal="close"]');
    await page.waitForSelector('[data-terminal="empty"]:not([hidden])');
    check(await page.evaluate(() => document.activeElement.dataset.terminal === 'new'), 'El foco no queda en «Nueva terminal»');
  },
  async 'la consola de ejecución es de sólo lectura y abre rutas de un traceback'(page) {
    await page.goto(origin + `/projects/${ids.editor}/?view=explorer`, { waitUntil: 'networkidle' });
    await page.evaluate(() => window.KronCode.ide.openPanelView('output'));
    await page.evaluate(() => window.KronCode.ide.console.write('Traceback (most recent call last):\n  File "app.py", line 2, in <module>\n'));
    const scope = '#ide-view-output';
    // Los flujos del explorador ya movieron otros archivos: app.py sigue en su sitio.
    await seen(page, 'File "app.py"', 1, scope);
    await clickText(page, 'app.py', scope);
    await page.waitForFunction(() => document.querySelector('#ide-file [data-file="path"]').textContent === 'app.py');
    await page.waitForFunction(() => document.querySelector('#ide-file-status [data-file="position"]').textContent.startsWith('Línea 2,'));
  },
  async 'una conversación completa se envía y se puede copiar'(page) {
    await page.goto(origin + `/chat/${ids.emptyThread}/`, { waitUntil: 'networkidle' });
    await page.keyboard.type('Hola desde el teclado');
    await page.keyboard.press('Enter');
    await page.waitForSelector('.turn--assistant .turn__metrics, .turn--assistant .turn__error');
    await page.waitForFunction(() => document.getElementById('send-btn').getAttribute('aria-label') === 'Enviar mensaje');
    check(await page.locator('.turn').count() === 2, 'No aparecen los dos turnos');
    check((await focused(page)).id === 'composer-input', 'El foco no vuelve a la redacción');
  },
};

async function lighthouse() {
  const { default: run } = await import(pathToFileURL(join(config.modules, 'lighthouse', 'core', 'index.js')).href);
  const port = 9400 + Math.floor(Math.random() * 400);
  const own = await chromium.launch({ ...(config.channel === 'chromium' ? {} : { channel: config.channel }), args: [`--remote-debugging-port=${port}`] });
  const cookies = sessions.get('dev-local').cookies.map(({ name, value, domain, path }) => ({ name, value, domain, path }));
  const cdp = await own.newBrowserCDPSession();
  try {
    for (const [name, path, signedIn] of [
      ['login', '/accounts/login/', false], ['panel', '/accounts/profile/', true], ['chat', `/chat/${ids.thread}/`, true],
    ]) {
      if (signedIn) await cdp.send('Storage.setCookies', { cookies });
      const { lhr } = await run(origin + path, {
        port, logLevel: 'error', disableStorageReset: true, formFactor: 'desktop',
        onlyCategories: ['performance', 'accessibility', 'best-practices'],
        screenEmulation: { mobile: false, width: 1440, height: 900, deviceScaleFactor: 1, disabled: false },
        throttling: { rttMs: 40, throughputKbps: 10240, cpuSlowdownMultiplier: 1, requestLatencyMs: 0, downloadThroughputKbps: 0, uploadThroughputKbps: 0 },
      });
      if (lhr.runtimeError) failures.push(`lighthouse ${name}: ${lhr.runtimeError.message}`);
      const scores = Object.fromEntries(Object.entries(lhr.categories).map(([key, item]) => [key, Math.round(item.score * 100)]));
      const pending = Object.values(lhr.audits).filter((audit) => audit.score !== null && audit.score < 0.9 && audit.scoreDisplayMode === 'binary').map((audit) => audit.id);
      report.lighthouse.push({ name, url: new URL(lhr.finalDisplayedUrl).pathname, scores, pending });
      if (new URL(lhr.finalDisplayedUrl).pathname !== path) failures.push(`lighthouse ${name}: acabó en ${lhr.finalDisplayedUrl}`);
      for (const [key, score] of Object.entries(scores)) if (score < 90) failures.push(`lighthouse ${name}: ${key} ${score} (${pending.join(', ')})`);
    }
  } finally {
    await own.close();
  }
}

try {
  if (config.shots) await mkdir(config.shots, { recursive: true });
  for (const user of ['dev-local', 'cuenta-nueva']) await signIn(user);
  const queue = ['light', 'dark'].flatMap((colorScheme) => viewports.flatMap((viewport) => screens
    .filter((screen) => !config.only || screen.name.startsWith(config.only))
    .map((screen) => ({ screen, viewport, colorScheme }))));
  await Promise.all(Array.from({ length: WORKERS }, async () => {
    for (let job = queue.shift(); job; job = queue.shift()) {
      try {
        await inspect(job);
      } catch (error) {
        failures.push(`${job.screen.name}-${job.viewport.name}-${job.colorScheme}: ${String(error).split('\n')[0]}`);
      }
    }
  }));
  if (!config.only || config.only.startsWith('flujos')) {
    const wanted = (config.only || '').split(':')[1] || '';
    for (const [name, flow] of Object.entries(flows).filter(([title]) => title.includes(wanted))) {
      const ctx = await context('dev-local', { viewport: { width: 1280, height: 800 } });
      const page = await ctx.newPage();
      page.setDefaultTimeout(10000);
      let error = null;
      try {
        await flow(page);
      } catch (reason) {
        error = String(reason.message || reason).split('\n')[0];
        failures.push(`flujo «${name}»: ${error}`);
        if (config.shots) await page.screenshot({ path: join(config.shots, `flujo-${report.flows.length + 1}.png`) });
      }
      report.flows.push({ name, ok: !error, error });
      await ctx.close();
    }
    if (config.lighthouse) await lighthouse();
  }
} finally {
  await browser.close();
  failures.sort();
  report.screens.sort((a, b) => a.label.localeCompare(b.label));
  if (config.report) await writeFile(config.report, JSON.stringify(report, null, 2) + '\n');
}

const rules = {};
for (const screen of report.screens) for (const item of screen.violations) rules[item.id] = (rules[item.id] || 0) + 1;
console.log(`${report.screens.length} combinaciones; ${report.flows.filter((flow) => flow.ok).length}/${report.flows.length} flujos; ${failures.length} fallos. Reglas axe: ${JSON.stringify(rules)}`);
for (const item of report.lighthouse) console.log(`lighthouse ${item.name}: ${JSON.stringify(item.scores)}`);
for (const failure of failures.slice(0, 60)) console.log('- ' + failure.slice(0, 300));
process.exitCode = failures.length ? 1 : 0;
