import assert from 'node:assert/strict';
import { mkdtemp, readFile, readdir, rm } from 'node:fs/promises';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import process from 'node:process';
import test from 'node:test';
import { fileURLToPath } from 'node:url';
import { gzipSync } from 'node:zlib';
import { build } from 'vite';

const root = fileURLToPath(new globalThis.URL('..', import.meta.url));
const BEFORE = 151287; // Sayfalar ayrılmadan önceki tek JS dosyasının gzipSync boyutu, bayt.
const BUDGET = Math.floor(BEFORE * 0.75);
const FIRST_SCREEN = ['InstitutionLogo.jsx', 'InstitutionSearch.jsx']; // Menüdeki logo ve giriş formu.

test('İlk yükleme yalnız giriş ve menüyü getirir, sayfalar istenince iner', async t => {
  const outDir = await mkdtemp(join(tmpdir(), 'dershane-pages-'));
  t.after(() => rm(outDir, { recursive: true, force: true, maxRetries: 10, retryDelay: 200 }));
  // Bu dosya kendi sürecinde çalışır. Yerel ayarlar ve test kipi ölçümü değiştirmesin.
  process.env.VITE_API_BASE_URL = '';
  process.env.NODE_ENV = 'production';
  const result = await build({
    root, configFile: join(root, 'vite.config.js'), logLevel: 'warn',
    build: { outDir, emptyOutDir: true, manifest: true },
  });
  const manifest = JSON.parse(await readFile(join(outDir, '.vite', 'manifest.json'), 'utf8'));

  // Giriş dosyası ve onun dolaylı statik importları.
  const keys = new Set(Object.keys(manifest).filter(key => manifest[key].isEntry));
  assert.equal(keys.size, 1);
  for (const key of keys) for (const next of manifest[key].imports ?? []) keys.add(next);
  const initial = new Set([...keys].map(key => manifest[key].file));

  const html = await readFile(join(outDir, 'index.html'), 'utf8');
  const linked = [...html.matchAll(/(?:src|href)="\/([^"]+\.js)"/g)].map(match => match[1]);
  assert.ok(linked.length > 0);
  for (const file of linked) assert.ok(initial.has(file), 'HTML ilk yüklemede fazladan dosya istiyor: ' + file);

  // Manifest dosya grafiğini, derleme çıktısı her dosyadaki modülleri verir.
  const chunks = [result].flat().flatMap(({ output }) => output).filter(({ type }) => type === 'chunk');
  const modulesOf = eager => new Set(chunks.filter(({ fileName }) => initial.has(fileName) === eager)
    .flatMap(({ moduleIds }) => moduleIds).map(id => id.replaceAll('\\', '/').split('/src/')[1]).filter(Boolean));
  const eager = modulesOf(true);
  const later = modulesOf(false);
  assert.ok(eager.has('App.jsx') && eager.has('components/Shell.jsx'));

  // Klasöre eklenen yeni sayfalar da kendiliğinden denetlenir.
  const pages = (await readdir(join(root, 'src', 'pages'))).filter(name => name.endsWith('.jsx') && !FIRST_SCREEN.includes(name));
  assert.ok(pages.length > 0);
  for (const name of pages) {
    assert.ok(!eager.has('pages/' + name), name + ' ilk yüklemeye girmiş');
    assert.ok(later.has('pages/' + name), name + ' ayrı dosyalarda bulunamadı');
  }

  const sizes = await Promise.all([...initial].map(async file => gzipSync(await readFile(join(outDir, file))).length));
  const total = sizes.reduce((sum, size) => sum + size, 0);
  t.diagnostic(`İlk JS gzip: ${total} bayt, ${initial.size} dosya. Önce: ${BEFORE}, bütçe: ${BUDGET}.`);
  assert.ok(total <= BUDGET, `İlk JS gzip ${total} bayt, bütçe ${BUDGET} bayt`);
});
