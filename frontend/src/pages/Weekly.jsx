import { useEffect, useState } from 'react';
import api from '../services/api';
import { getAssignmentOptions } from '../services/studySessionService';

const weekdays = ['Pazartesi', 'Salı', 'Çarşamba', 'Perşembe', 'Cuma', 'Cumartesi', 'Pazar'];
const field = 'mt-1 w-full min-w-0 rounded-xl border border-slate-500/30 px-3 py-2 bg-transparent';
const iso = d => d.toISOString().slice(0, 10);

function weekOf(date) {
  const d = new Date(date + 'T00:00:00Z');
  d.setUTCDate(d.getUTCDate() - (d.getUTCDay() + 6) % 7);
  return weekdays.map((_, i) => iso(new Date(d.getTime() + i * 86400000)));
}

export default function Weekly({ me, childId, dark }) {
  const teaching = me.role === 'OGRETMEN';
  const manage = teaching || me.role === 'MUDUR';
  const [date, setDate] = useState(() => new Date().toLocaleDateString('sv-SE', { timeZone: 'Europe/Istanbul' }));
  const week = weekOf(date);
  const monday = week[0];
  const [data, setData] = useState(null);
  const [version, setVersion] = useState(0);
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState('');
  const [room, setRoom] = useState('');
  const card = dark ? 'bg-slate-900 border-slate-800' : 'bg-white border-slate-200';

  useEffect(() => {
    const controller = new AbortController();
    const signal = controller.signal;
    setData(null);
    Promise.all([
      api.get('/class-schedules/', { signal, params: { student_id: childId || undefined } }),
      teaching && api.get('/availability/openings', { signal, params: { teacher_id: me.id, day: monday, days: 7 } }),
      manage && getAssignmentOptions(signal),
    ]).then(([lessons, openings, options]) => {
      if (!signal.aborted) setData({ lessons: lessons.data, openings: openings?.data, ...options });
    }).catch(() => { if (!signal.aborted) setData({ error: true }); });
    return () => controller.abort();
  }, [me.id, teaching, manage, childId, monday, version]);

  async function update(event, id) {
    event.preventDefault();
    if (busy || (id && !window.confirm('Bu ders haftalık programdan kaldırılsın mı?'))) return;
    setBusy(true);
    setMessage('');
    try {
      if (id) await api.delete('/class-schedules/' + id);
      else await api.post('/class-schedules/', Object.fromEntries(new FormData(event.currentTarget)));
      setMessage(id ? 'Ders kaldırıldı.' : 'Haftalık ders kaydedildi.');
      setRoom('');
      setVersion(v => v + 1);
    } catch (err) {
      const reason = err.response?.data?.detail;
      setMessage(typeof reason === 'string' ? reason : 'Program kaydedilemedi. Alanları kontrol edin.');
    } finally {
      setBusy(false);
    }
  }

  return <section className="space-y-5">
    <header className="flex flex-wrap items-center justify-between gap-3">
      <div><h1 className="text-2xl font-bold">{teaching ? 'Programım' : 'Haftalık Ders Programı'}</h1>
        <p className="text-sm opacity-75">Dersler her hafta tekrar eder. Saatler Türkiye saatidir.</p></div>
      {teaching && <label className="text-sm">Boş saatler için hafta seçin
        <input type="date" className={field} value={date} onChange={e => e.target.value && setDate(e.target.value)} />
      </label>}
    </header>
    {message && <p role="status" className="rounded-xl p-3 bg-indigo-500/10">{message}</p>}
    {!data ? <p>Program yükleniyor…</p> : data.error ?
      <button onClick={() => setVersion(v => v + 1)}>Program alınamadı. Tekrar dene</button> : <>
      {manage && <div className="flex flex-col sm:flex-row gap-3 items-stretch sm:items-start">
        <select aria-label="Sınıf filtresi" className="rounded-xl p-3 bg-slate-500/10 text-sm" value={room} onChange={e => setRoom(e.target.value)}>
          <option value="">Tüm sınıflar</option>
          {data.rooms.map(r => <option key={r.id} value={r.id}>{r.name}</option>)}
        </select>
        <details className={'flex-1 min-w-0 rounded-xl border p-3 ' + card}>
          <summary className="cursor-pointer font-semibold text-sm">Haftalık ders ekle</summary>
          {!data.rooms.length || !data.teachers.length ? <p className="pt-3 text-sm">Önce kurumda bir öğretmen ve derslik tanımlanmalı.</p> :
            <form className="mt-4 grid gap-3 sm:grid-cols-2 xl:grid-cols-3 text-sm" onSubmit={e => update(e)}>
              <label>Ders<input name="subject" className={field} maxLength={200} required /></label>
              <label>Sınıf<select name="classroom_id" required className={field}>
                {data.rooms.map(r => <option key={r.id} value={r.id}>{r.name}</option>)}
              </select></label>
              <label>Öğretmen<select name="teacher_id" required className={field}>
                {data.teachers.map(t => <option key={t.id} value={t.id}>{t.first_name} {t.last_name}</option>)}
              </select></label>
              <label>Gün<select name="day_of_week" className={field}>
                {weekdays.map((label, i) => <option key={label} value={i}>{label}</option>)}
              </select></label>
              <label>Başlangıç<input name="start_time" type="time" required className={field} /></label>
              <label>Bitiş<input name="end_time" type="time" required className={field} /></label>
              <button disabled={busy} className="rounded-xl bg-indigo-600 px-4 py-2 text-white">Dersi kaydet</button>
            </form>}
        </details>
      </div>}
      <div className={'rounded-2xl border divide-y divide-slate-500/15 ' + card}>
        {weekdays.map((label, i) => {
          const rows = data.lessons.filter(r => r.day_of_week === i && (!room || r.classroom_id === room));
          const slots = data.openings?.filter(s => s.day === week[i]);
          return <div key={label} className="grid gap-3 p-4 md:grid-cols-[8rem_1fr]">
            <div><h2 className="font-semibold">{label}</h2>
              {teaching && <small>{week[i].split('-').reverse().join('.')}</small>}</div>
            <div className="space-y-3">
              {!rows.length && <p className="text-sm opacity-65">Programda ders yok.</p>}
              {rows.map(r => <div key={r.id} className="flex flex-wrap gap-x-4 gap-y-1 text-sm items-center">
                <span className="tabular-nums font-semibold">{r.start_time.slice(0, 5)} – {r.end_time.slice(0, 5)}</span>
                <strong>{r.subject}</strong><span>{r.classroom} · {r.teacher}</span>
                {manage && <button className="ml-auto text-rose-700 in-[.scheme-dark]:text-rose-300 text-xs" disabled={busy} onClick={e => update(e, r.id)}>Kaldır</button>}
              </div>)}
              {teaching && <div className="flex flex-wrap items-center gap-2 text-xs font-medium">
                Boş saatler {slots.length ? slots.map(s => <span key={s.start} className="rounded-lg bg-emerald-500/15 px-2.5 py-1.5 tabular-nums">{s.start} – {s.end}</span>) : 'yok'}
              </div>}
            </div>
          </div>;
        })}
      </div>
    </>}
  </section>;
}
