// Pantallas, axe, teclado y Lighthouse. Lo inicia tests/smoke/ui_quality.py.
import { mkdir, writeFile } from 'node:fs/promises';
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
  { name: 'workspace-git', path: `/projects/${ids.workspace}/?view=git` },
  { name: 'workspace-agente', path: `/projects/${ids.workspace}/?view=agents` },
  { name: 'workspace-modelos', path: `/projects/${ids.workspace}/?view=models` },
  { name: 'agentes', path: '/agents/' },
  { name: 'agentes-vacio', path: '/agents/', user: 'cuenta-nueva' },
  { name: 'agentes-dialogo', path: '/agents/', open: 'new-session-dialog' },
  { name: 'agente-aprobacion', path: `/agents/${ids.waiting}/` },
  { name: 'agente-en-curso', path: `/agents/${ids.running}/` },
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
    if (response.status() >= 400 && !(screen.name === '404' && response.request().isNavigationRequest())) errors.push(`${response.status()} ${new URL(response.url()).pathname}`);
  });
  page.on('pageerror', (error) => errors.push(String(error)));
  page.on('console', (message) => {
    if (message.type() === 'error' && !message.text().startsWith('Failed to load resource')) errors.push(message.text());
  });
  await page.goto(origin + screen.path, { waitUntil: 'networkidle' });
  if (screen.click) await page.click(screen.click);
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
          const el = document.activeElement;
          if (!el || el === document.body) return null;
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
  if (!config.only || config.only === 'flujos') {
    for (const [name, flow] of Object.entries(flows)) {
      const ctx = await context('dev-local', { viewport: { width: 1280, height: 800 } });
      const page = await ctx.newPage();
      page.setDefaultTimeout(10000);
      let error = null;
      try {
        await flow(page);
      } catch (reason) {
        error = String(reason.message || reason).split('\n')[0];
        failures.push(`flujo «${name}»: ${error}`);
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
