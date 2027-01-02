import assert from 'node:assert/strict';
import { mkdtemp, readFile, readdir, rm } from 'node:fs/promises';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import process from 'node:process';
import test from 'node:test';
import { fileURLToPath } from 'node:url';
import { build, createServer, preview } from 'vite';
import { apiOrigin, contentPolicy } from '../vite.config.js';

const root = fileURLToPath(new globalThis.URL('..', import.meta.url));
const API = 'https://api.okul.example:8443';

// Gerçek yapılandırma dosyası kullanılır. Ortam değişkeni .env dosyasındaki değerin önüne geçer.
async function withApi(value, run) {
  const saved = { api: process.env.VITE_API_BASE_URL, node: process.env.NODE_ENV };
  const folder = await mkdtemp(join(tmpdir(), 'dershane-headers-'));
  process.env.VITE_API_BASE_URL = value;
  delete process.env.NODE_ENV; // Vite her komutta kendi değerini seçer.
  try {
    await run(folder, { root, configFile: join(root, 'vite.config.js'), logLevel: 'warn' });
  } finally {
    for (const [name, old] of [['VITE_API_BASE_URL', saved.api], ['NODE_ENV', saved.node]]) {
      if (old === undefined) delete process.env[name];
      else process.env[name] = old;
    }
    await rm(folder, { recursive: true, force: true, maxRetries: 10, retryDelay: 200 });
  }
}

const directives = policy => Object.fromEntries(policy.split(';').map(part => {
  const [name, ...sources] = part.trim().split(/\s+/);
  return [name, sources];
}));

async function open(server, path = '/') {
  const { port } = server.httpServer.address();
  const response = await globalThis.fetch(`http://127.0.0.1:${port}${path}`, { headers: { Accept: 'text/html' } });
  return { response, text: await response.text() };
}

function checkHeaders(response) {
  assert.equal(response.status, 200);
  assert.equal(response.headers.get('referrer-policy'), 'same-origin');
  assert.equal(response.headers.get('x-content-type-options'), 'nosniff');
  assert.equal(response.headers.get('x-frame-options'), 'DENY');
  const policy = directives(response.headers.get('content-security-policy'));
  assert.deepEqual(policy['frame-ancestors'], ["'none'"]);
  assert.deepEqual(policy['frame-src'], ['blob:']);
  assert.deepEqual(policy['img-src'], ["'self'", 'blob:']);
  for (const source of Object.values(policy).flat()) {
    assert.doesNotMatch(source, /\*|^https?:$|unsafe-/);
  }
  return policy;
}

test('API adresinin yalnız kökeni kullanılır', () => {
  for (const [value, expected] of [
    [undefined, ''], ['  ', ''], ['/arka-uc', ''],
    ['http://localhost:8000', 'http://localhost:8000'],
    [' https://API.okul.example/alt/yol/ ', 'https://api.okul.example'],
    [API + '/', API],
  ]) assert.equal(apiOrigin(value), expected);
});

test('CSP yapısını bozabilecek API adresi değeri gösterilmeden reddedilir', () => {
  for (const value of [
    '*', 'https:', 'https://*', 'https://*.okul.example', 'https://a.example;script-src', "https://a'b.example",
    'https://a.example,b.example', 'https://a.example https://b.example', 'https://kisi:gizli@a.example',
    '//a.example', '/\\a.example', 'api.okul.example', 'javascript:alert(1)', 'data:text/html,x', 'ws://a.example',
  ]) {
    assert.throws(() => apiOrigin(value), error => !error.message.includes(value));
  }
});

test('Üretim politikasında satır içi izin ve nonce yok', () => {
  const policy = directives(contentPolicy(API));
  assert.deepEqual(policy['script-src'], ["'self'"]);
  assert.deepEqual(policy['style-src'], ["'self'"]);
  assert.deepEqual(policy['connect-src'], ["'self'", API]);
  assert.deepEqual(policy['worker-src'], ["'none'"]);
  assert.deepEqual(directives(contentPolicy(''))['connect-src'], ["'self'"]);
});

test('Geliştirme sunucusu başlıkları gönderir ve kendi betiklerine izin verir', async () => {
  await withApi('', async (folder, options) => {
    const server = await createServer({
      ...options, cacheDir: join(folder, 'cache'),
      server: { host: '127.0.0.1', port: 15173, preTransformRequests: false },
    });
    try {
      await server.listen();
      const { response, text } = await open(server);
      const policy = checkHeaders(response);
      assert.deepEqual(policy['connect-src'], ["'self'", 'http://localhost:8000']);
      const nonce = policy['script-src'].find(source => source.startsWith("'nonce-")).slice(7, -1);
      assert.ok(policy['style-src'].includes(`'nonce-${nonce}'`));
      assert.match(text, /injectIntoGlobalHook/);
      assert.match(text, /\/@vite\/client/);
      const scripts = text.match(/<script\b[^>]*>/g);
      assert.ok(scripts.length >= 3 && scripts.every(tag => tag.includes(`nonce="${nonce}"`)));
      assert.ok(text.includes(`property="csp-nonce" nonce="${nonce}"`)); // HMR stilleri bunu okur.
      assert.equal((await open(server, '/@vite/client')).response.status, 200);
    } finally {
      await server.close();
    }
  });
});

test('Üretim HTML dosyası yedek politikayı taşır, önizleme gerçek başlıkları gönderir', async () => {
  await withApi(API + '/', async (folder, options) => {
    const outDir = join(folder, 'dist');
    await build({ ...options, build: { outDir, emptyOutDir: true } });
    const html = await readFile(join(outDir, 'index.html'), 'utf8');
    const meta = html.match(/<meta http-equiv="Content-Security-Policy" content="([^"]+)"/);
    assert.equal(meta[1].replaceAll('&#39;', "'"), contentPolicy(API));
    assert.doesNotMatch(meta[1], /frame-ancestors/);
    assert.ok(meta.index < html.search(/<(script|link)\b/));
    assert.ok(html.indexOf('charset') < 1024);
    assert.match(html, /<meta name="referrer" content="same-origin"/);
    assert.doesNotMatch(html, /nonce|<style|\sstyle=/);
    for (const tag of html.match(/<script\b[^>]*>/g)) assert.match(tag, /\ssrc="\/assets\//);
    const assets = join(outDir, 'assets');
    const code = await Promise.all((await readdir(assets)).filter(name => name.endsWith('.js'))
      .map(name => readFile(join(assets, name), 'utf8')));
    assert.ok(code.some(text => text.includes(API)));

    const server = await preview({
      ...options, build: { outDir }, preview: { host: '127.0.0.1', port: 14173 },
    });
    try {
      for (const path of ['/', '/login']) {
        const { response, text } = await open(server, path);
        const policy = checkHeaders(response);
        assert.deepEqual(policy['script-src'], ["'self'"]);
        assert.deepEqual(policy['connect-src'], ["'self'", API]);
        assert.equal(text, html);
      }
    } finally {
      await server.close();
    }
  });
});
