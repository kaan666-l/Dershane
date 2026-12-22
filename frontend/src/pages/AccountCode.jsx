import { useState } from 'react';
import api from '../services/api';

export default function AccountCode({ email, subdomain, verify = false, onDone }) {
  const [stage, setStage] = useState('start');
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState('');
  const [code, setCode] = useState('');
  const [password, setPassword] = useState('');

  async function submit(event) {
    event.preventDefault();
    setBusy(true);
    setMessage('');
    try {
      if (stage === 'start') {
        if (!verify && !email.trim()) {
          setMessage('Yukarıdaki e-posta alanını doldurun. Birden fazla kurumda kayıtlıysanız kurum kodunu da girin.');
          return;
        }
        if (verify) await api.post('/auth/request-verification');
        else await api.post('/auth/forgot-password', { email, subdomain });
        setStage('code');
      } else {
        if (verify) await api.post('/auth/verify-email', { code: code.trim() });
        else await api.post('/auth/reset-password', { code: code.trim(), password });
        setPassword('');
        setCode('');
        setStage('done');
        onDone?.();
      }
    } catch (error) {
      const detail = error.response?.data?.detail;
      setMessage(typeof detail === 'string' ? detail : 'Bilgilerinizi ve bağlantınızı kontrol edin.');
    } finally {
      setBusy(false);
    }
  }

  if (stage === 'done') return <p role="status" className="mt-4 text-sm">
    {verify ? 'E-posta doğrulandı.' : 'Parolanız yenilendi. Yeni parolanızla giriş yapın.'}
  </p>;

  return <form onSubmit={submit} className="mt-4 space-y-3 text-sm">
    {stage === 'code' && <>
      <p>{verify ? 'E-postanızdaki kodu girin.' : 'Hesap eşleşir ve posta hizmeti açıksa kod gönderilir.'} Kod 15 dakika geçerlidir.</p>
      <label className="block">E-posta kodu
        <input className="mt-1 w-full rounded-lg border border-slate-500 p-2" required autoComplete="one-time-code"
          value={code} onChange={e => setCode(e.target.value)} />
      </label>
      {!verify && <label className="block">Yeni parola (en az 12 karakter)
        <input type="password" className="mt-1 w-full rounded-lg border border-slate-500 p-2" required
          minLength={12} maxLength={128} autoComplete="new-password" value={password} onChange={e => setPassword(e.target.value)} />
      </label>}
    </>}
    <button className="font-medium text-indigo-700 in-[.scheme-dark]:text-indigo-300 disabled:opacity-60" disabled={busy}>
      {stage === 'code' ? (verify ? 'Kodu doğrula' : 'Parolayı yenile') : (verify ? 'E-postamı doğrula' : 'Parolamı unuttum')}
    </button>
    {stage === 'code' && <button type="button" disabled={busy} className="ml-4"
      onClick={() => { setStage('start'); setCode(''); setPassword(''); setMessage(''); }}>Vazgeç</button>}
    {message && <p role="alert">{message}</p>}
  </form>;
}
