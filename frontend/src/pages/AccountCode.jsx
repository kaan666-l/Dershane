import { useState } from 'react';
import api from '../services/api';

export default function AccountCode() {
  const [stage, setStage] = useState('start');
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState('');
  const [code, setCode] = useState('');

  async function submit(event) {
    event.preventDefault();
    setBusy(true);
    setMessage('');
    try {
      if (stage === 'start') {
        await api.post('/auth/request-verification');
        setStage('code');
      } else {
        await api.post('/auth/verify-email', { code: code.trim() });
        setCode('');
        setStage('done');
      }
    } catch (error) {
      const detail = error.response?.data?.detail;
      setMessage(typeof detail === 'string' ? detail : 'Bilgilerinizi ve bağlantınızı kontrol edin.');
    } finally {
      setBusy(false);
    }
  }

  if (stage === 'done') return <p role="status" className="mt-4 text-sm">
    E-posta doğrulandı.
  </p>;

  return <form onSubmit={submit} className="mt-4 space-y-3 text-sm">
    {stage === 'code' && <>
      <p>E-postanızdaki kodu girin. Kod 15 dakika geçerlidir.</p>
      <label className="block">E-posta kodu
        <input className="mt-1 w-full rounded-lg border border-slate-500 p-2" required autoComplete="one-time-code"
          value={code} onChange={e => setCode(e.target.value)} />
      </label>
    </>}
    <button className="font-medium text-indigo-700 in-[.scheme-dark]:text-indigo-300 disabled:opacity-60" disabled={busy}>
      {stage === 'code' ? 'Kodu doğrula' : 'E-postamı doğrula'}
    </button>
    {stage === 'code' && <button type="button" disabled={busy} className="ml-4"
      onClick={() => { setStage('start'); setCode(''); setMessage(''); }}>Vazgeç</button>}
    {message && <p role="alert">{message}</p>}
  </form>;
}
