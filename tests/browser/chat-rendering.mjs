import assert from 'node:assert/strict';
import { execFile } from 'node:child_process';
import { mkdtemp, readFile, realpath, rm } from 'node:fs/promises';
import { createServer } from 'node:http';
import { tmpdir } from 'node:os';
import { dirname, join } from 'node:path';
import { promisify } from 'node:util';

const run = promisify(execFile);
const chrome = process.argv[2] || process.env.KRONCODE_TEST_CHROME || 'chromium';
const fixture = await readFile(new URL('./chat-rendering.html', import.meta.url), 'utf8');
const assets = new Map([
  ['/fixture.js', new URL('./chat-rendering.js', import.meta.url)],
  ...[
    'css/chat.css',
    'js/app.js',
    'js/chat.js',
    'vendor/dompurify/purify.min.js',
    'vendor/marked/marked.umd.js',
    'vendor/highlightjs/highlight.min.js',
  ].map((asset) => ['/static/' + asset, new URL('../../static/' + asset, import.meta.url)]),
]);
const allowLocalOnly = "default-src 'self'; style-src 'self' 'unsafe-inline'; object-src 'none'; frame-src 'none'";
const server = createServer(async (request, response) => {
  const url = new URL(request.url, 'http://127.0.0.1');
  response.setHeader('Content-Security-Policy', allowLocalOnly);
  if (url.pathname === '/') {
    response.setHeader('Content-Type', 'text/html; charset=utf-8');
    const script = url.searchParams.has('plain') ? '' : '<script defer src="/static/vendor/dompurify/purify.min.js"></script>';
    response.end(fixture.replace('<!-- dompurify -->', script));
    return;
  }
  const file = assets.get(url.pathname);
  if (!file) {
    response.writeHead(404).end();
    return;
  }
  try {
    const mime = url.pathname.endsWith('.css') ? 'text/css' : 'text/javascript';
    response.setHeader('Content-Type', mime + '; charset=utf-8');
    response.end(await readFile(file));
  } catch {
    response.writeHead(500).end();
  }
});

const temp = await realpath(tmpdir());
const profile = await mkdtemp(join(temp, 'kroncode-chat-test-'));
assert.equal(dirname(await realpath(profile)), temp);
try {
  await new Promise((resolve, reject) => server.once('error', reject).listen(0, '127.0.0.1', resolve));
  const site = 'http://127.0.0.1:' + server.address().port + '/';
  for (const [label, url] of [['rendering and SSE', site], ['plain text fallback', site + '?plain=1']]) {
    const { stdout } = await run(chrome, [
      '--headless', '--no-first-run', '--disable-background-networking', '--no-proxy-server',
      '--host-resolver-rules=MAP * ~NOTFOUND, EXCLUDE 127.0.0.1',
      '--user-data-dir=' + profile, '--virtual-time-budget=7000', '--dump-dom', url,
    ], { timeout: 20000, windowsHide: true });
    const result = stdout.match(/<pre id="checks" data-result="([^"]+)">(.*?)<\/pre>/s);
    assert.equal(result?.[1], 'pass', label + ': ' + (result?.[2] || result?.[1] || 'no browser result'));
    process.stdout.write(label + ' passed\n');
  }
} finally {
  server.close();
  await rm(profile, { recursive: true, force: true, maxRetries: 3, retryDelay: 250 });
}
