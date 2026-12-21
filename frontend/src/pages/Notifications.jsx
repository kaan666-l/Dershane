import { useEffect, useState } from 'react';
import api from '../services/api';

const size = 20;

export default function Notifications({ dark }) {
  const [unread, setUnread] = useState(false);
  const [offset, setOffset] = useState(0);
  const [rows, setRows] = useState(null);
  const [error, setError] = useState('');
  const [saving, setSaving] = useState(false);
  const [version, setVersion] = useState(0);

  useEffect(() => {
    const controller = new AbortController();
    const params = { offset, limit: size + 1, unread_only: unread };
    setRows(null);
    setError('');
    api.get('/notifications/', { params, signal: controller.signal }).then(({ data }) => {
      if (controller.signal.aborted) return;
      if (!data.length && offset) setOffset(0);
      else setRows(data);
    }).catch(() => {
      if (!controller.signal.aborted) setError('Bildirimler yüklenemedi.');
    });
    return () => controller.abort();
  }, [offset, unread, version]);

  async function mark(id) {
    setSaving(true);
    try {
      await api.patch(id ? '/notifications/' + id + '/read' : '/notifications/read-all');
      if (!id) setOffset(0);
      setVersion(v => v + 1);
    } catch {
      setError('Bildirim durumu kaydedilemedi.');
    } finally {
      setSaving(false);
    }
  }

  return <fieldset disabled={saving} className="mx-auto max-w-4xl space-y-4">
    <h1 className="text-3xl font-bold">Bildirimler</h1>
    <div className="flex flex-wrap items-center gap-4 text-sm">
      <label className="mr-auto flex items-center gap-2">
        <input type="checkbox" checked={unread} onChange={e => { setOffset(0); setUnread(e.target.checked); }} />
        Yalnızca okunmamışlar
      </label>
      <button onClick={() => setVersion(v => v + 1)}>Yenile</button>
      <button disabled={!rows?.length} className="rounded-xl bg-indigo-600 px-4 py-2 text-white disabled:opacity-50"
        onClick={() => mark()}>Tümünü okundu işaretle</button>
    </div>
    {error && <p role="alert" className="text-rose-700 in-[.scheme-dark]:text-rose-300">{error}</p>}
    {!rows && !error && <p>Bildirimler yükleniyor…</p>}
    {rows?.length === 0 && <p>{unread ? 'Okunmamış bildirim yok.' : 'Henüz bildirim yok.'}</p>}
    {rows?.slice(0, size).map(n => <article key={n.id}
      className={`space-y-2 rounded-2xl border p-5 ${dark ? 'border-slate-700 bg-slate-900' : 'border-slate-200 bg-white'}`}>
      <div className="flex flex-wrap justify-between gap-2">
        <h2 className="font-semibold">{!n.is_read && <span className="text-indigo-700 in-[.scheme-dark]:text-indigo-300">Yeni · </span>}{n.title}</h2>
        <time className="text-sm opacity-70">{new Date(n.created_at).toLocaleString('tr-TR', { timeZone: 'Europe/Istanbul' })}</time>
      </div>
      <p className="whitespace-pre-wrap break-words">{n.message}</p>
      {!n.is_read && <button className="text-sm font-semibold text-indigo-700 in-[.scheme-dark]:text-indigo-300" onClick={() => mark(n.id)}>Okundu işaretle</button>}
    </article>)}
    <div className="flex justify-between">
      {offset > 0 && <button onClick={() => setOffset(offset - size)}>Önceki</button>}
      {rows?.length > size && <button className="ml-auto" onClick={() => setOffset(offset + size)}>Sonraki</button>}
    </div>
  </fieldset>;
}
