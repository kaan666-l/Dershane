import { useEffect, useRef, useState } from 'react';
import { Copy, LogOut, Printer } from 'lucide-react';
import Badge from '../components/Badge';
import Button from '../components/Button';
import Input from '../components/Input';
import api, { session } from '../services/api';
import { reasonOf } from '../services/schoolLanguage';

const base = '/auth/second-step';
const CODE_HELP = 'Telefonunuzdaki uygulamanın gösterdiği 6 haneli kod.';

function RecoveryCodes({ codes, onDone }) {
  const title = useRef(null);
  const [copied, setCopied] = useState('');
  useEffect(() => title.current.focus(), []);

  async function copy() {
    try {
      await navigator.clipboard.writeText(codes.join('\n'));
      setCopied('Kodlar kopyalandı.');
    } catch {
      setCopied('Kopyalanamadı. Kodları yazdırın veya bir yere yazın.');
    }
  }

  return <div className="space-y-4">
    <h3 ref={title} tabIndex={-1} className="focus-ring font-semibold">Kurtarma kodlarınızı saklayın</h3>
    <p>Telefonunuz kaybolursa girişte bu kodlardan birini yazın. Her kod bir kez kullanılır. Kodlar bir daha gösterilmez.</p>
    <ul className="grid max-w-sm grid-cols-2 gap-x-6 gap-y-2 font-mono text-base tabular-nums">{codes.map(code => <li key={code}>{code}</li>)}</ul>
    <div className="flex flex-wrap gap-2 print:hidden">
      <Button icon={Copy} onClick={copy}>Kopyala</Button>
      <Button icon={Printer} onClick={() => window.print()}>Yazdır</Button>
      <Button variant="primary" onClick={onDone}>Kodları sakladım</Button>
    </div>
    <p role="status">{copied}</p>
  </div>;
}

// Önce şifre, sonra uygulamaya ekleme ve ilk kod, en son kurtarma kodları.
function Setup({ onDone, onCancel }) {
  const [password, setPassword] = useState('');
  const [key, setKey] = useState(null);
  const [code, setCode] = useState('');
  const [codes, setCodes] = useState(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');

  async function submit(event) {
    event.preventDefault();
    if (busy) return;
    setBusy(true);
    setError('');
    try {
      if (key) setCodes((await api.post(base + '/confirm', { code: code.trim() })).data.recovery_codes);
      else {
        setKey((await api.post(base + '/start', { password })).data);
        setPassword('');
      }
    } catch (err) {
      setError(reasonOf(err, 'Bilgilerinizi ve bağlantınızı kontrol edin.'));
    } finally {
      setBusy(false);
    }
  }

  if (codes) return <RecoveryCodes codes={codes} onDone={onDone} />;
  return <form onSubmit={submit} className="space-y-4">
    {key ? <>
      <ol className="list-decimal space-y-2 pl-5">
        <li>Telefonunuza bir doğrulama uygulaması kurun. Google Authenticator veya Microsoft Authenticator olur.</li>
        <li>Uygulamada hesap ekleyip aşağıdaki kareyi okutun.</li>
        <li>Uygulamanın gösterdiği 6 haneli kodu yazın.</li>
      </ol>
      {/* Kare kod her temada beyaz zeminde siyah kalır, yoksa telefonlar okuyamaz. */}
      <svg role="img" aria-label="Doğrulama uygulamasıyla okutulacak kare kod" viewBox={`-4 -4 ${key.size + 8} ${key.size + 8}`}
        shapeRendering="crispEdges" className="size-52 rounded-control bg-white"><path d={key.drawing} fill="#000" /></svg>
      <p>Kareyi okutamıyorsanız uygulamaya bu anahtarı yazın: <span className="font-mono font-semibold wrap-anywhere">{key.key}</span></p>
      <p><a className="focus-ring rounded-control font-medium text-accent-text underline" href={key.address}>Uygulama bu cihazdaysa burada açın</a></p>
      <Input key="code" label="Doğrulama kodu" help={CODE_HELP} required inputMode="numeric" autoComplete="one-time-code" maxLength={10} autoFocus
        value={code} onChange={event => setCode(event.target.value)} />
    </> : <Input key="password" label="Şifreniz" type="password" help="Kurulumu başlatmak için giriş şifrenizi yazın." required autoComplete="current-password"
      value={password} onChange={event => setPassword(event.target.value)} />}
    {error && <p role="alert" className="font-medium text-danger">{error}</p>}
    <div className="flex flex-wrap gap-2">
      <Button type="submit" variant="primary" aria-disabled={busy}>{key ? 'Kodu doğrula' : 'Devam et'}</Button>
      {onCancel && <Button onClick={onCancel}>Vazgeç</Button>}
    </div>
  </form>;
}

// Açık doğrulamada şifre ve yeni bir kod isteyen iki işlem: kurtarma kodlarını yenileme ve kapatma.
function Change({ action, onCodes, onDone, onCancel }) {
  const closing = action === 'disable';
  const [password, setPassword] = useState('');
  const [code, setCode] = useState('');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');

  async function submit(event) {
    event.preventDefault();
    if (busy) return;
    setBusy(true);
    setError('');
    try {
      const { data } = await api.post(base + '/' + action, { password, code: code.trim() });
      if (closing) onDone();
      else onCodes(data.recovery_codes);
    } catch (err) {
      setError(reasonOf(err, 'Bilgilerinizi ve bağlantınızı kontrol edin.'));
      setBusy(false);
    }
  }

  return <form onSubmit={submit} className="space-y-4">
    <p>{closing ? 'Kapatırsanız hesabınıza yalnız şifreyle girilebilir.' : 'Yeni kodlar oluşunca eski kurtarma kodlarınız geçersiz olur.'}</p>
    <Input label="Şifreniz" type="password" required autoComplete="current-password" autoFocus value={password} onChange={event => setPassword(event.target.value)} />
    <Input label="Doğrulama kodu" help={CODE_HELP + ' Kurtarma kodu da olur.'} required autoComplete="one-time-code" maxLength={20}
      value={code} onChange={event => setCode(event.target.value)} />
    {error && <p role="alert" className="font-medium text-danger">{error}</p>}
    <div className="flex flex-wrap gap-2">
      <Button type="submit" variant="primary" aria-disabled={busy}>{closing ? 'Doğrulamayı kapat' : 'Yeni kodları oluştur'}</Button>
      <Button onClick={onCancel}>Vazgeç</Button>
    </div>
  </form>;
}

export default function SecondStep() {
  const [state, setState] = useState(null);
  const [failed, setFailed] = useState(false);
  const [view, setView] = useState('');
  const [codes, setCodes] = useState(null);
  const [attempt, setAttempt] = useState(0);

  useEffect(() => {
    const controller = new AbortController();
    api.get(base, { signal: controller.signal })
      .then(({ data }) => { setState(data); setFailed(false); })
      .catch(() => { if (!controller.signal.aborted) setFailed(true); });
    return () => controller.abort();
  }, [attempt]);

  const finish = () => { setView(''); setCodes(null); setAttempt(count => count + 1); };
  const body = () => {
    if (codes) return <RecoveryCodes codes={codes} onDone={finish} />;
    if (view === 'setup') return <Setup onDone={finish} onCancel={finish} />;
    if (view) return <Change key={view} action={view} onCodes={setCodes} onDone={finish} onCancel={finish} />;
    if (!state.enabled) return <Button variant="primary" onClick={() => setView('setup')}>İki adımlı doğrulamayı aç</Button>;
    return <>
      <p>{state.recovery_left ? `${state.recovery_left} kurtarma kodunuz kaldı.` : 'Kurtarma kodunuz kalmadı. Yeni kod oluşturun.'}</p>
      <div className="flex flex-wrap gap-2">
        <Button onClick={() => setView('recovery-codes')}>Yeni kurtarma kodları</Button>
        {state.required ? <p className="self-center">Kurumunuz bu doğrulamayı zorunlu tuttuğu için kapatılamaz.</p>
          : <Button onClick={() => setView('disable')}>Kapat</Button>}
      </div>
    </>;
  };

  return <section className="space-y-3 border-t border-slate-500/30 pt-4 text-sm">
    <h2 className="text-base font-semibold">İki adımlı doğrulama {state && <Badge tone={state.enabled ? 'good' : 'plain'}>{state.enabled ? 'Açık' : 'Kapalı'}</Badge>}</h2>
    <p>Girişte şifrenizden sonra telefonunuzdaki bir kod da istenir. Şifreniz başkasının eline geçse bile hesabınız açılmaz.</p>
    {failed && <p role="alert">Doğrulama bilgisi alınamadı. <Button variant="quiet" onClick={() => setAttempt(count => count + 1)}>Tekrar dene</Button></p>}
    {state && body()}
  </section>;
}

// Kurum zorunlu tutuyorsa müdür, kurulum bitene kadar yalnız bu sayfayı görür.
export function RequiredSecondStep({ dark, onDone }) {
  async function leave() {
    session.close({ unfinished: true });
    await session.finish().catch(() => {});
  }

  return <main className={'grid min-h-dvh place-items-center bg-canvas px-4 py-8 text-ink ' + (dark ? 'scheme-dark' : '')}>
    <section className="w-full max-w-lg space-y-4 rounded-panel border border-line bg-surface p-6 text-sm">
    <h1 className="text-xl font-bold">İki adımlı doğrulamayı kurun</h1>
    <p>Kurumunuz müdür hesaplarında bu doğrulamayı istiyor. Kurulum birkaç dakika sürer, sonra çalışmaya devam edersiniz.</p>
    <Setup onDone={onDone} />
    <div className="border-t border-line pt-4"><Button icon={LogOut} onClick={leave}>Çıkış yap</Button></div>
  </section></main>;
}
