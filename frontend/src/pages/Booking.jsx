import { useEffect, useRef, useState } from 'react';
import api from '../services/api';
import { reasonOf } from '../services/schoolLanguage';
import { MyWaits, TakenHours } from './StudyWaits';

export function endTime(start, minutes) {
  if (!start) return '';
  const [h, m] = start.split(':').map(Number);
  const total = h * 60 + m + minutes;
  return total >= 1440 ? '' : new Date(total * 60000).toISOString().slice(11, 16);
}

export function Openings({ minutes, teacher, day, room, choose }) {
  const [suggestions, setSuggestions] = useState(null);
  const rows = suggestions?.slots;
  const [loading, setLoading] = useState(false);
  const [failed, setFailed] = useState(false);
  async function show() {
    setLoading(true);
    setFailed(false);
    setSuggestions(null);
    try {
      const { data } = await api.get('/availability/openings', { params: { include_settings: true, teacher_id: teacher, day, classroom_id: room || undefined } });
      setSuggestions(data);
    } catch {
      setFailed(true);
    } finally {
      setLoading(false);
    }
  }
  return <div className="flex items-center flex-wrap gap-2 text-sm" aria-live="polite">
    <button type="button" disabled={loading} onClick={show} className="rounded-xl bg-indigo-500/15 px-4 py-2 font-semibold">
      {loading ? 'Kontrol ediliyor…' : 'Müsait Saatleri Göster'}
    </button>
    {failed && 'Saatler alınamadı. Tekrar deneyin.'}
    {suggestions?.working_hours_configured === false && <p className="basis-full text-xs opacity-80">
      Kurum çalışma saatleri henüz belirlenmedi. Uygun saatler tüm gün içinde aranıyor.
    </p>}
    {rows?.length === 0 && 'Seçilen gün için uygun aralık yok.'}
    {rows?.map(s => <button type="button" className="rounded-lg bg-emerald-500/15 px-3 py-2 tabular-nums" key={s.start}
      onClick={() => {
        const finish = endTime(s.start, minutes);
        choose(s.start, finish > s.start && finish < s.end ? finish : s.end);
      }}>{s.start} – {s.end}</button>)}
  </div>;
}

export default function Booking({ minutes, subject = '' }) {
  const [teachers, setTeachers] = useState(null);
  const [teacher, setTeacher] = useState('');
  const [day, setDay] = useState(() => new Date().toLocaleDateString('sv-SE', { timeZone: 'Europe/Istanbul' }));
  const [start, setStart] = useState('');
  const [end, setEnd] = useState('');
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState('');
  const [waits, setWaits] = useState(0);
  const [news, setNews] = useState('');
  const form = useRef(null);
  function changed(text) {
    setWaits(count => count + 1);
    setNews(text);
  }
  useEffect(() => {
    const controller = new AbortController();
    api.get('/availability/teachers', { signal: controller.signal }).then(({ data }) => setTeachers(data))
      .catch(() => { if (!controller.signal.aborted) setMessage('Öğretmenler alınamadı.'); });
    return () => controller.abort();
  }, []);
  async function book(e) {
    e.preventDefault();
    setBusy(true);
    try {
      await api.post('/study-sessions/book', { teacher_id: teacher, subject: new FormData(e.currentTarget).get('subject').trim(),
        start_datetime: day + 'T' + start + ':00+03:00', end_datetime: day + 'T' + end + ':00+03:00' });
      setMessage('Talep kaydedildi. Koç onayından sonra programınızda görünecek.');
      setWaits(count => count + 1);
      setStart('');
      setEnd('');
    } catch (err) {
      setMessage(reasonOf(err, 'Talep kaydedilemedi. Ders ve saatleri kontrol edin.'));
    } finally {
      setBusy(false);
    }
  }
  const field = 'block w-full mt-1 border border-slate-500/30 bg-transparent rounded-xl p-2.5';
  return <div className="space-y-4">
    {news && <p role="status" className="rounded-control bg-accent-soft p-3 text-sm">{news}</p>}
    <MyWaits version={waits} onChanged={changed} />
    <form ref={form} onSubmit={book} onChange={() => { setMessage(''); setNews(''); }} className="border border-slate-500/25 p-5 rounded-2xl space-y-3">
      <h2 className="font-bold text-lg">Etüt talebi</h2>
      <fieldset disabled={busy} className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3 text-sm">
        <label>Ders<input name="subject" defaultValue={subject} required minLength={2} maxLength={200} className={field} /></label>
        <label>Öğretmen<select required className={field} value={teacher} onChange={e => setTeacher(e.target.value)}>
          <option value="">{teachers?.length === 0 ? 'Aktif öğretmen yok' : 'Öğretmen seçin'}</option>
          {teachers?.map(t => <option key={t.id} value={t.id}>{t.first_name} {t.last_name}</option>)}
        </select></label>
        <label>Tarih<input className={field} type="date" required value={day} onChange={e => setDay(e.target.value)} /></label>
        <label>Başlangıç (TSİ)<input className={field} type="time" required value={start} onChange={e => { setStart(e.target.value); setEnd(endTime(e.target.value, minutes)); }} /></label>
        <label>Bitiş (TSİ)<input className={field} type="time" required value={end} onChange={e => setEnd(e.target.value)} /></label>
        <button disabled={busy || !start || start >= end} className="rounded-xl bg-indigo-600 text-white py-3 self-end disabled:opacity-50">Talep gönder</button>
        {teacher && day && <div className="col-span-full"><Openings minutes={minutes} key={teacher + day + busy + waits} teacher={teacher} day={day}
          choose={(a, b) => { setStart(a); setEnd(b); setMessage(''); }} /></div>}
        {teacher && day && <div className="col-span-full"><TakenHours key={teacher + day} teacher={teacher} day={day} version={waits} subjectOf={() => form.current.elements.subject.value.trim()} onJoined={changed} /></div>}
      </fieldset>
      {start && end && start >= end && <p role="alert">Bitiş başlangıçtan sonra olmalı.</p>}
      {message && <p role="status">{message}</p>}
    </form>
  </div>;
}

export function PendingRequests() {
  const [rows, setRows] = useState([]);
  const [error, setError] = useState('');
  const [saving, setSaving] = useState(false);
  useEffect(() => {
    const controller = new AbortController();
    api.get('/study-sessions/requests', { signal: controller.signal }).then(({ data }) => setRows(data))
      .catch(() => { if (!controller.signal.aborted) setError('Bekleyen talepler alınamadı.'); });
    return () => controller.abort();
  }, []);
  async function approve(id) {
    setSaving(true);
    setError('');
    try {
      await api.patch('/study-sessions/' + id + '/approve');
      setRows(prev => prev.filter(row => row.id !== id));
    } catch {
      setError('Talep onaylanamadı. Takvimi kontrol edin.');
    } finally {
      setSaving(false);
    }
  }
  if (!rows.length && !error) return null;
  return <section className="space-y-3 rounded-xl p-4 bg-indigo-500/10">
    <h2 className="font-semibold">Onay bekleyen etüt talepleri</h2>
    {error && <p role="alert">{error}</p>}
    {rows.map(row => <div key={row.id} className="flex flex-wrap gap-2 text-sm items-center">
      {row.student} · {row.subject} · {row.teacher} · {new Date(row.start_datetime).toLocaleString('tr-TR', { timeZone: 'Europe/Istanbul' })}
      {' – '}{new Date(row.end_datetime).toLocaleTimeString('tr-TR', { timeZone: 'Europe/Istanbul', timeStyle: 'short' })}
      <button className="ml-auto rounded-lg bg-indigo-600 text-white px-3 py-2" disabled={saving} onClick={() => approve(row.id)}>Onayla</button>
    </div>)}
  </section>;
}
