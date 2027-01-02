import { useEffect, useState } from 'react';
import { ArrowLeft, Check, KeyRound, Mail, ShieldCheck } from 'lucide-react';
import api from '../services/api';
import { reasonOf } from '../services/schoolLanguage';
import InstitutionSearch from './InstitutionSearch';

const steps = ['E-posta', 'Kod doğrulama', 'Yeni parola'];
const actions = ['Doğrulama Kodu Gönder', 'Kodu Doğrula', 'Parolayı Güncelle'];
const input = 'mt-1.5 block w-full min-w-0 rounded-xl border border-slate-500/40 bg-transparent px-4 py-3 font-normal focus:outline-indigo-500 read-only:bg-slate-500/5';
const link = 'font-semibold text-indigo-700 in-[.scheme-dark]:text-indigo-300 disabled:opacity-60';

export default function PasswordReset({ dark, onExit }) {
  const [email, setEmail] = useState('');
  const [subdomain, setSubdomain] = useState('');
  const [code, setCode] = useState('');
  const [token, setToken] = useState('');
  const [notice, setNotice] = useState('');
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);
  const [wait, setWait] = useState(0);
  const [given, setGiven] = useState(false); // Kodu kurum müdürü verdi, e-posta beklenmiyor.
  const step = token ? 2 : notice ? 1 : 0;
  const Icon = [Mail, ShieldCheck, KeyRound][step];

  useEffect(() => {
    if (!wait || step !== 1) return;
    const timer = setTimeout(() => setWait(wait - 1), 1000);
    return () => clearTimeout(timer);
  }, [wait, step]);

  function editEmail() {
    setToken('');
    setCode('');
    setSubdomain('');
    setNotice('');
    setError('');
    setGiven(false);
  }

  function enterGiven(event) {
    if (!event.currentTarget.form.reportValidity()) return;
    setError('');
    setGiven(true);
    setNotice('Kurum müdürünüzün verdiği kodu yazın. Kod 24 saat geçerlidir ve bir kez kullanılır.');
  }

  async function submit(event, resend = false) {
    event.preventDefault();
    if (busy) return;
    setBusy(true);
    setError('');
    const account = { email: email.trim(), subdomain: subdomain.trim() || null };
    try {
      if (step === 0 || resend) {
        const { data } = await api.post('/auth/forgot-password', account);
        setNotice(data.message);
        setCode('');
        setWait(60);
      } else if (step === 1) {
        const { data } = await api.post('/auth/password-reset/verify', { ...account, code });
        if (!data.reset_token) throw new Error();
        setToken(data.reset_token);
        setCode('');
      } else {
        const form = new FormData(event.currentTarget);
        const password = form.get('password');
        if (password !== form.get('repeat')) {
          setError('Parolalar eşleşmiyor. İki alana da aynı parolayı yazın.');
          return;
        }
        await api.post('/auth/reset-password', { reset_token: token, password }, { withCredentials: true });
        onExit(true);
      }
    } catch (err) {
      if (step === 2 && err.response?.status === 400) {
        editEmail();
        setError('Yenileme süresi dolmuş olabilir. Lütfen yeni bir kod isteyin.');
      } else {
        setError(reasonOf(err, 'Bilgilerinizi ve bağlantınızı kontrol edip tekrar deneyin.'));
      }
    } finally {
      setBusy(false);
    }
  }

  return <main className={'grid min-h-dvh place-items-center px-4 py-8 text-sm ' +
    (dark ? 'scheme-dark bg-slate-950 text-slate-100' : 'bg-slate-100 text-slate-900')}>
    <section className={'w-full min-w-0 max-w-md rounded-3xl border p-5 shadow-xl sm:p-8 ' +
      (dark ? 'border-slate-800 bg-slate-900' : 'border-slate-200 bg-white')}>
      <button type="button" disabled={busy} onClick={() => onExit(false)} className={'flex items-center gap-2 ' + link}>
        <ArrowLeft size={16} />Giriş ekranına dön
      </button>
      <header className="my-6 flex items-center gap-3">
        <span className="rounded-2xl bg-indigo-600 p-3 text-white"><Icon size={22} /></span>
        <div>
          <p className="text-xs font-semibold opacity-70">Dershane · Adım {step + 1} / 3</p>
          <h1 className="mt-1 text-2xl font-bold tracking-tight">Parola yenileme</h1>
        </div>
      </header>
      <ol className="mb-6 grid grid-cols-3 gap-2 text-xs">
        {steps.map((name, i) => <li key={name} aria-current={step === i ? 'step' : undefined}
          className={'border-t-4 pt-2 ' + (i <= step ? 'border-indigo-500 font-semibold' : 'border-slate-500/25 opacity-70')}>
          {name}
        </li>)}
      </ol>
      <form onSubmit={submit}>
        <fieldset disabled={busy} className="min-w-0 space-y-4">
          {step === 0 && <InstitutionSearch dark={dark} code={subdomain} onChange={setSubdomain} />}
          <div>
            <div className="flex flex-wrap items-center justify-between gap-2">
              <label className="font-semibold" htmlFor="reset-email">E-posta</label>
              {step > 0 && <button type="button" className={link} onClick={editEmail}>E-postayı değiştir</button>}
            </div>
            <input id="reset-email" type="email" required autoComplete="username" className={input}
              value={email} readOnly={step !== 0} onChange={e => setEmail(e.target.value)} />
          </div>
          {step === 1 && <>
            <label className="block font-semibold">{given ? 'Giriş kodu' : 'E-posta kodu'}
              <input className={input + ' text-center text-xl tracking-[0.35em] tabular-nums'} value={code}
                inputMode="numeric" autoComplete="one-time-code" autoFocus required pattern="[0-9]{6}"
                maxLength={6} placeholder="000000" onChange={e => setCode(e.target.value.trim())} />
            </label>
            <p role="status" className="text-sm leading-5 opacity-80">{notice}</p>
          </>}
          {step === 2 && <>
            <p role="status" className="flex items-center gap-2 rounded-xl bg-emerald-500/10 p-3 text-emerald-800 in-[.scheme-dark]:text-emerald-300">
              <Check size={17} />Kod doğrulandı. Parolanızı 5 dakika içinde yenileyin.
            </p>
            <label className="block font-semibold">Yeni parola (en az 12 karakter)
              <input autoFocus className={input} type="password" name="password" minLength={12}
                maxLength={128} autoComplete="new-password" required />
            </label>
            <label className="block font-semibold">Yeni parola (tekrar)
              <input className={input} type="password" name="repeat" minLength={12}
                maxLength={128} autoComplete="new-password" required />
            </label>
          </>}
          {error && <p role="alert" className="rounded-xl bg-rose-500/10 p-3 text-rose-800 in-[.scheme-dark]:text-rose-300">{error}</p>}
          <button type="submit" className="w-full rounded-xl bg-indigo-600 py-3 font-semibold text-white hover:bg-indigo-500 disabled:opacity-60">
            {busy ? 'İşlem sürüyor…' : actions[step]}
          </button>
          {step === 0 && <button type="button" className={'w-full py-1 ' + link} onClick={enterGiven}>Kurumdan giriş kodu aldım</button>}
          {step === 1 && !given && <button type="button" disabled={wait > 0} className={'w-full py-1 ' + link}
            onClick={e => submit(e, true)}>Kodu tekrar gönder{wait ? ' (' + wait + ' sn)' : ''}</button>}
        </fieldset>
      </form>
    </section>
  </main>;
}
