import assert from 'node:assert/strict';
import { readFile, readdir } from 'node:fs/promises';
import { Buffer } from 'node:buffer';
import test from 'node:test';
import { setTimeout as pause } from 'node:timers/promises';
import { createSession, readToken } from '../src/services/session.js';

const encode = value => Buffer.from(JSON.stringify(value)).toString('base64url');
let serial = 0;
const tokenFor = sub => ['x', encode({ sub, tenant_id: 'kurum', exp: 4102444800, jti: ++serial }), 'imza'].join('.');

// Sekmelerin paylaştığı depo, kilit ve sunucunun tek kullanımlık çerezi.
function browser({ locks = true } = {}) {
  const values = new Map();
  const store = { getItem: key => values.get(key) ?? null, setItem: (key, value) => values.set(key, String(value)), removeItem: key => values.delete(key) };
  const server = { cookie: null, jar: null, owner: null, calls: 0, signedOut: [], offline: false, delay: 1 };
  let queue = Promise.resolve();
  const lock = { request: (_, run) => (queue = queue.then(run, run)) };
  const signIn = owner => {
    Object.assign(server, { owner, cookie: ++serial });
    server.jar = server.cookie;
    return tokenFor(owner);
  };
  const tab = () => createSession({
    store, locks: locks ? lock : undefined, wait: () => pause(10),
    async refresh() {
      server.calls++;
      if (server.offline) throw new Error('bağlantı yok');
      const sent = server.jar;
      if (!sent || sent !== server.cookie) return null;
      server.cookie = ++serial;
      const { cookie, owner } = server;
      await pause(server.delay);
      server.jar = cookie;
      return tokenFor(owner);
    },
    async signOut(token) { server.signedOut.push(readToken(token).account); server.cookie = server.jar = null; },
  });
  return { values, store, server, signIn, tab };
}

test('anahtar depoya yazılmaz, sayfa yenilenince çerezle geri gelir', async () => {
  const { values, server, signIn, tab } = browser();
  const first = tab();
  const token = signIn('a');
  await first.open(() => token);
  const reloaded = tab();
  assert.deepEqual(reloaded.state(), { token: null, active: true });
  const next = await reloaded.renew();
  assert.notEqual(next, token);
  assert.equal(readToken(next).account, 'kurum:a');
  assert.equal(server.calls, 1);
  for (const value of values.values()) assert.ok(!value.includes('.') && value.length < 40, 'depoda anahtar var: ' + value);
});

for (const locks of [true, false]) test('aynı anda yenileyen sekmelerin hiçbiri oturumu kaybetmez, kilit: ' + locks, async () => {
  const { signIn, tab } = browser({ locks });
  await tab().open(() => signIn('a'));
  const tabs = Array.from({ length: locks ? 6 : 2 }, tab);
  const tokens = await Promise.all(tabs.map(one => one.renew()));
  assert.equal(new Set(tokens).size, tabs.length);
  for (const one of tabs) assert.equal(one.state().active, true);
});

test('bir sekmedeki eşzamanlı istekler tek yenileme yapar', async () => {
  const { server, signIn, tab } = browser();
  const one = tab();
  const used = signIn('a');
  await one.open(() => used);
  const tokens = await Promise.all([one.recover(used), one.recover(used), one.renew()]);
  assert.equal(new Set(tokens).size, 1);
  assert.equal(server.calls, 1);
  assert.equal(await one.recover(used), one.state().token);
  assert.equal(server.calls, 1);
});

test('biten oturum sınırlı denemeyle kapanır, açık oturum yoksa sunucuya sorulmaz', async () => {
  const { values, server, signIn, tab } = browser();
  const one = tab();
  await one.open(() => signIn('a'));
  server.cookie = 'iptal';
  assert.equal(await one.renew(), null);
  assert.equal(server.calls, 3);
  assert.deepEqual(one.state(), { token: null, active: false });
  assert.equal(values.size, 0);
  assert.equal(await tab().renew(), null);
  assert.equal(server.calls, 3);
});

test('başarısız giriş oturum açmaz', async () => {
  const { values, tab } = browser();
  const one = tab();
  await one.open(() => null);
  await assert.rejects(one.open(async () => { throw new Error('bağlantı yok'); }));
  assert.deepEqual(one.state(), { token: null, active: false });
  assert.equal(values.size, 0);
});

test('bağlantı hatası oturumu kapatmaz', async () => {
  const { server, signIn, tab } = browser();
  const one = tab();
  await one.open(() => signIn('a'));
  server.offline = true;
  await assert.rejects(one.renew());
  assert.equal(one.state().active, true);
  server.offline = false;
  assert.ok(await one.renew());
});

test('başka sekmedeki hesap değişimi eski hesabı ve isteğini düşürür', async () => {
  const { signIn, tab } = browser();
  const [one, two] = [tab(), tab()];
  const used = signIn('a');
  await one.open(() => used);
  two.sync();
  await two.renew();
  let changes = 0;
  const stop = one.subscribe(() => { changes++; });
  await two.open(() => signIn('b'));
  one.sync();
  assert.deepEqual(one.state(), { token: null, active: true });
  assert.equal(changes, 1);
  stop();
  assert.equal(await one.recover(used), null, 'eski hesabın isteği yeni hesapla yinelenmemeli');
  assert.equal(readToken(one.state().token).account, 'kurum:b');
  two.close();
  one.sync();
  assert.deepEqual(one.state(), { token: null, active: false });
});

test('yenileme sürerken yapılan giriş yeni hesabın çerezini korur', async () => {
  const { server, signIn, tab } = browser();
  const [one, two] = [tab(), tab()];
  await one.open(() => signIn('a'));
  two.sync();
  server.delay = 20;
  const renewing = one.renew();
  await pause(5);
  await two.open(() => signIn('b'));
  await renewing;
  one.sync();
  assert.equal(readToken(await one.renew()).account, 'kurum:b');
  assert.equal(readToken(await tab().renew()).account, 'kurum:b');
});

test('sunucuya ulaşmayan çıkış sonradan veya yeni girişten önce tamamlanır', async () => {
  const { server, signIn, tab } = browser();
  const one = tab();
  await one.open(() => signIn('a'));
  one.close({ unfinished: true });
  server.offline = true;
  await assert.rejects(tab().finish());
  server.offline = false;
  await tab().finish();
  assert.deepEqual(server.signedOut, ['kurum:a']);
  await tab().finish();
  await one.open(() => signIn('b'));
  one.close({ unfinished: true });
  await one.open(() => signIn('c'));
  await one.finish();
  assert.deepEqual(server.signedOut, ['kurum:a', 'kurum:b']);
  assert.equal(one.state().active, true);
});

test('kaynakta anahtarı kalıcı depoya yazan yer yok', async () => {
  const root = new globalThis.URL('../src/', import.meta.url);
  for (const name of await readdir(root, { recursive: true })) {
    if (!/\.jsx?$/.test(name) || name.endsWith('.test.js')) continue;
    const text = await readFile(new globalThis.URL(name.replaceAll('\\', '/'), root), 'utf8');
    assert.doesNotMatch(text, /(local|session)Storage\.setItem\([^)]*token|indexedDB|document\.cookie/i, name);
  }
});
