/*
 * Erişim anahtarı yalnız bellekte durur, sayfa kapanınca silinir. Yenisi HttpOnly çerezle alınır, betikler o çerezi okuyamaz.
 * localStorage'da anahtar yoktur. MARK, bu tarayıcıda açık bir oturum olduğunu söyleyen rastgele bir işarettir:
 * sekmeler giriş, çıkış ve hesap değişimini onun değişmesinden anlar. UNFINISHED, sunucuya ulaşmayan çıkışı hatırlatır.
 */
const MARK = 'oturum';
const UNFINISHED = 'oturum-kapanacak';

// Anahtarın içindeki hesap ve bitiş zamanı. İmza sunucuda denetlenir, burada yalnız ekran ve zamanlama için okunur.
export function readToken(token) {
  try {
    const data = JSON.parse(atob(token.split('.')[1].replace(/-/g, '+').replace(/_/g, '/')));
    return { account: data.tenant_id + ':' + data.sub, expires: data.exp * 1000 };
  } catch {
    return { account: null, expires: NaN };
  }
}

/*
 * refresh: çerezle yeni anahtar ister, oturum bitmişse null döner, başka sorunda hata verir.
 * signOut: verilen anahtarla sunucudaki oturumu kapatır.
 */
export function createSession({ refresh, signOut, store, locks, wait = ms => new Promise(done => setTimeout(done, ms)) }) {
  const listeners = new Set();
  let mark = store.getItem(MARK);
  let state = { token: null, active: Boolean(mark) };
  let renewing = null;

  function set(token) {
    state = { token, active: Boolean(mark) };
    for (const run of listeners) run();
  }

  // Başka sekmede giriş veya çıkış yapıldıysa bu sekmedeki anahtar bırakılır.
  function sync() {
    const next = store.getItem(MARK);
    if (next === mark) return;
    mark = next;
    set(null);
  }

  const alone = run => locks ? locks.request(MARK, run) : run();

  // request giriş isteğini yapar, anahtarı veya null döner. Yoldaki bir yenilemenin yanıtı yeni hesabın çerezini ezmesin diye sıraya girer.
  async function open(request) {
    await finish().catch(() => {});
    await alone(async () => {
      const token = await request();
      if (!token) return;
      mark = crypto.randomUUID();
      store.removeItem(UNFINISHED);
      store.setItem(MARK, mark);
      set(token);
    });
  }

  function close({ unfinished = false } = {}) {
    mark = null;
    if (unfinished) store.setItem(UNFINISHED, '1');
    store.removeItem(MARK);
    set(null);
  }

  // Çerez tek kullanımlıktır. Yarıda kesilen bir sayfa onu az önce değiştirmiş olabilir, tarayıcı yenisini alınca istek geçer.
  async function exchange() {
    for (const pause of [0, 600, 1500]) {
      if (pause) await wait(pause);
      const token = await refresh();
      if (token) return token;
    }
    return null;
  }

  // Sekmeler sırayla yeniler, aynı anda gelen istekler tek yenilemeyi bekler. Oturum bitmişse null döner.
  function renew() {
    renewing ??= (async () => {
      while (mark) {
        const started = mark;
        const token = await alone(exchange);
        sync();
        if (mark !== started) continue; // Yenilerken hesap değişti, gelen anahtar hangi hesabın belli değil.
        if (token) set(token);
        else close();
        return token;
      }
      return null;
    })().finally(() => { renewing = null; });
    return renewing;
  }

  // Reddedilen anahtarın yerine yenisini verir. Hesap değiştiyse vermez: eski hesabın isteği yeni hesapla gönderilmez.
  async function recover(used) {
    if (!used) return null;
    const next = state.token && state.token !== used ? state.token : await renew();
    return next && readToken(next).account === readToken(used).account ? next : null;
  }

  // Bağlantı yokken yapılan çıkışı tamamlar. Çerez silinmeden o oturum bu tarayıcıda kapanmış sayılmaz.
  async function finish() {
    if (mark || !store.getItem(UNFINISHED)) return;
    await alone(async () => {
      if (store.getItem(MARK) || !store.getItem(UNFINISHED)) return;
      const token = await refresh();
      if (token) await signOut(token);
      store.removeItem(UNFINISHED);
    });
  }

  return {
    state: () => state,
    subscribe(run) {
      listeners.add(run);
      return () => listeners.delete(run);
    },
    open, close, sync, renew, recover, finish,
  };
}
