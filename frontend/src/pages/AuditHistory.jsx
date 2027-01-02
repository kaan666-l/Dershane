import { useEffect, useState } from 'react';
import api from '../services/api';

const methods = { GET: 'İndirme', POST: 'Gönderme', PUT: 'Kaydetme', PATCH: 'Güncelleme', DELETE: 'Kaldırma',
  ACCEPT: 'Metni okuma', WITHDRAW: 'Okuma kaydını geri alma', CONSENT: 'İzin verme', REFUSE: 'İzin vermeme' };
const roles = { MUDUR: 'Müdür', OGRETMEN: 'Öğretmen', OGRENCI: 'Öğrenci', VELI: 'Veli',
  REHBERLIKCI: 'Rehberlikçi', OGRENCI_KOCU: 'Koç' };
const field = 'mt-1 block w-full rounded-lg border border-slate-400/60 bg-transparent p-2';

export default function AuditHistory() {
  const [params, setParams] = useState({});
  const [rows, setRows] = useState(null);
  const [error, setError] = useState('');
  useEffect(() => {
    const controller = new AbortController();
    api.get('/users/audit', { params, signal: controller.signal }).then(res => setRows(res.data))
      .catch(() => { if (!controller.signal.aborted) setError('İşlem geçmişi alınamadı.'); });
    return () => controller.abort();
  }, [params]);

  async function download() {
    try {
      const { data } = await api.get('/users/audit', { params: { ...params, download: true }, responseType: 'blob' });
      const link = document.createElement('a');
      link.href = URL.createObjectURL(data);
      link.download = 'islem-gecmisi.csv';
      link.click();
      setTimeout(() => URL.revokeObjectURL(link.href), 1000);
    } catch { setError('Dosya indirilemedi.'); }
  }
  return <>
    <h2 className="text-lg font-bold">İşlem Geçmişi (Kim Ne Yaptı?)</h2>
    <form className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4" onSubmit={e => {
      e.preventDefault();
      setError('');
      setRows(null);
      setParams(Object.fromEntries([...new FormData(e.currentTarget)].filter(([, value]) => value)));
    }}>
      <label>Tarih<input className={field} name="day" type="date" /><small>Türkiye saatine göre gün seçin.</small></label>
      <label>İşlem türü<select className={field} name="method"><option value="">Tümü</option>
        {Object.entries(methods).map(([k, v]) => <option key={k} value={k}>{v}</option>)}
      </select><small>Değişikliğin türünü seçin.</small></label>
      <label>Rol<select className={field} name="role"><option value="">Tümü</option>
        {Object.entries(roles).map(([k, v]) => <option key={k} value={k}>{v}</option>)}
      </select><small>İşlemi yapanın görevini seçin.</small></label>
      <label>Kullanıcı<input className={field} name="person" /><small>Ad veya soyad ile arayın.</small></label>
      <button className="rounded-lg bg-indigo-600 px-3 py-2 text-white">Filtrele</button>
      <button type="button" disabled={!rows?.length} onClick={download} className="rounded-lg bg-slate-500/10 p-2 disabled:opacity-50">Listeyi indir (CSV)</button>
    </form>
    {error && <p role="alert">{error}</p>}
    <p>{rows ? (rows.length ? 'Seçiminize uyan son 100 işlem gösterilir.' : 'Eşleşen işlem yok.') : !error && 'Yükleniyor…'}</p>
    <ul className="divide-y divide-slate-500/20">{rows?.map((row, i) =>
      <li key={i} className="grid gap-1 break-words py-3 sm:grid-cols-3">
        <span>{new Date(row.created_at).toLocaleString('tr-TR', { timeZone: 'Europe/Istanbul' })}</span>
        <strong>{row.first_name} {row.last_name} · {row.role_name}</strong>
        <span>{row.label} · {row.method}</span>
      </li>)}</ul>
  </>;
}
