import { useEffect, useRef, useState } from 'react';
import Badge from '../components/Badge';
import Button from '../components/Button';
import ConfirmDialog from '../components/ConfirmDialog';
import Input from '../components/Input';
import Segments from '../components/Segments';
import api from '../services/api';
import { DEMO_NAME, demoLessons } from '../services/demoSchedule';
import { reasonOf } from '../services/schoolLanguage';
import { getAssignmentOptions } from '../services/studySessionService';
import LessonWeek from './LessonWeek';

const weekdays = ['Pazartesi', 'Salı', 'Çarşamba', 'Perşembe', 'Cuma', 'Cumartesi', 'Pazar'];
const field = 'mt-1 w-full min-w-0 rounded-xl border border-slate-500/30 px-3 py-2 bg-transparent';
const lessonMessages = {
  subject: 'Dersin adını yazın.',
  start_time: 'Başlangıç saatini kontrol edin.',
  end_time: 'Ders bitişi başlangıçtan sonra olmalı.',
};
const iso = d => d.toISOString().slice(0, 10);

function weekOf(date) {
  const d = new Date(date + 'T00:00:00Z');
  d.setUTCDate(d.getUTCDate() - (d.getUTCDay() + 6) % 7);
  return weekdays.map((_, i) => iso(new Date(d.getTime() + i * 86400000)));
}

// Öğrenci ve veli yalnız tarihli haftayı görür. Müdür ve öğretmen her hafta tekrar eden programı da düzenler.
export default function Weekly({ me, childId, dark, openCalendar }) {
  const staff = ['MUDUR', 'OGRETMEN'].includes(me.role);
  const [view, setView] = useState('week');
  return <section className="space-y-5">
    <header className="space-y-3">
      <div><h1 className="text-2xl font-bold">{me.role === 'OGRETMEN' ? 'Programım' : 'Ders Programı'}</h1>
        <p className="text-sm text-ink-muted">{view === 'week' ? 'Haftanın gerçekte yapılacak dersleri. Saatler Türkiye saatidir.'
          : 'Bu dersler her hafta tekrar eder. Tek bir günü değiştirmek için Haftanın dersleri bölümünü kullanın.'}</p></div>
      {staff && <Segments label="Program görünümü" value={view} options={[['week', 'Haftanın dersleri'], ['plan', 'Sabit program']]} onChange={setView} />}
    </header>
    {view === 'week' ? <LessonWeek me={me} childId={childId} openCalendar={openCalendar} /> : <Plan me={me} dark={dark} />}
  </section>;
}

function Plan({ me, dark }) {
  const teaching = me.role === 'OGRETMEN';
  const [date, setDate] = useState(() => new Date().toLocaleDateString('sv-SE', { timeZone: 'Europe/Istanbul' }));
  const week = weekOf(date);
  const monday = week[0];
  const [data, setData] = useState(null);
  const [version, setVersion] = useState(0);
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState('');
  const [error, setError] = useState('');
  const [invalid, setInvalid] = useState('');
  const [removing, setRemoving] = useState(null);
  const heading = useRef(null);
  const [room, setRoom] = useState('');
  const [sample, setSample] = useState(false);
  const card = dark ? 'bg-slate-900 border-slate-800' : 'bg-white border-slate-200';

  useEffect(() => {
    const controller = new AbortController();
    const signal = controller.signal;
    setData(null);
    Promise.all([
      api.get('/class-schedules/', { signal }),
      teaching && api.get('/availability/openings', { signal, params: { teacher_id: me.id, day: monday, days: 7 } }),
      getAssignmentOptions(signal),
    ]).then(([lessons, openings, options]) => {
      if (!signal.aborted) setData({ lessons: lessons.data, openings: openings?.data, ...options });
    }).catch(() => { if (!signal.aborted) setData({ error: true }); });
    return () => controller.abort();
  }, [me.id, teaching, monday, version]);

  // Kaydedilen form veya kaldırılan ders ekrandan çıkar, odak başlığa geçer.
  function finish(text) {
    setMessage(text);
    setRoom('');
    setVersion(v => v + 1);
    heading.current?.focus();
  }

  function reject(form, name) {
    setInvalid(name);
    setTimeout(() => form.elements[name]?.focus());
  }

  async function add(event) {
    event.preventDefault();
    if (busy) return;
    const form = event.currentTarget;
    const values = Object.fromEntries(new FormData(form));
    setMessage('');
    setError('');
    setInvalid('');
    if (!values.subject.trim()) return reject(form, 'subject');
    if (values.start_time >= values.end_time) return reject(form, 'end_time');
    setBusy(true);
    try {
      await api.post('/class-schedules/', values);
      finish('Haftalık ders kaydedildi.');
    } catch (err) {
      const reason = err.response?.data?.detail;
      const name = Array.isArray(reason) && reason.map(({ loc }) => loc?.at(-1)).find(key => Object.hasOwn(lessonMessages, key));
      if (name) reject(form, name);
      else setError(reasonOf(err, 'Program kaydedilemedi. Alanları kontrol edin.'));
    } finally {
      setBusy(false);
    }
  }

  async function remove(id) {
    try {
      await api.delete('/class-schedules/' + id, { timeout: 10000 });
    } catch (err) {
      // Yanıt yoksa veya sunucu hata verdiyse sonuç belirsizdir, pencere yeniden göndermez.
      if (!(err.response?.status < 500)) throw err;
      return reasonOf(err, 'Ders kaldırılamadı. Sayfayı yenileyip tekrar deneyin.');
    }
  }

  const fieldError = name => invalid === name && lessonMessages[name];
  // Örnek yalnız gerçek program tamamen boşken seçilebilir ve kayıt oluşturmaz.
  const canSample = data?.lessons?.length === 0;
  const demo = canSample && sample;
  const lessons = demo ? demoLessons(me.tenant_id) : data?.lessons;

  return <div className="space-y-5">
    {removing && <ConfirmDialog title="Dersi kaldır" confirmLabel="Dersi kaldır" onConfirm={() => remove(removing.id)}
      onClose={() => setRemoving(null)} onDone={() => finish('Ders kaldırıldı.')}>
      {`${weekdays[removing.day_of_week]} ${removing.start_time.slice(0, 5)} – ${removing.end_time.slice(0, 5)} ${removing.subject} dersi (${removing.classroom}) haftalık programdan kaldırılsın mı?`}
    </ConfirmDialog>}
    <header className="flex flex-wrap items-center justify-between gap-3">
      <h2 ref={heading} tabIndex={-1} className="focus-ring text-lg font-semibold">Her hafta tekrar eden dersler</h2>
      {teaching && <label className="text-sm">Boş saatler için hafta seçin
        <input type="date" className={field} value={date} onChange={e => e.target.value && setDate(e.target.value)} />
      </label>}
    </header>
    {message && <p role="status" className="rounded-xl p-3 bg-indigo-500/10">{message}</p>}
    {!data ? <p>Program yükleniyor…</p> : data.error ?
      <button onClick={() => setVersion(v => v + 1)}>Program alınamadı. Tekrar dene</button> : <>
      {room && <p className="hidden print:block">Sınıf: <strong>{data.rooms.find(r => r.id === room)?.name}</strong></p>}
      <div className="flex flex-col sm:flex-row gap-3 items-stretch sm:items-start print:hidden">
        <select aria-label="Sınıf filtresi" className="rounded-xl p-3 bg-slate-500/10 text-sm" value={demo ? 'demo' : room}
          onChange={e => { setSample(e.target.value === 'demo'); setRoom(e.target.value === 'demo' ? '' : e.target.value); }}>
          <option value="">Tüm sınıflar</option>
          {canSample && <option value="demo">{DEMO_NAME}</option>}
          {data.rooms.map(r => <option key={r.id} value={r.id}>{r.name}</option>)}
        </select>
        <details className={'flex-1 min-w-0 rounded-xl border p-3 ' + card}>
          <summary className="cursor-pointer font-semibold text-sm">Haftalık ders ekle</summary>
          {!data.rooms.length || !data.teachers.length ? <p className="pt-3 text-sm">Önce kurumda bir öğretmen ve derslik tanımlanmalı.</p> :
            <form className="mt-4 grid items-start gap-3 sm:grid-cols-2 xl:grid-cols-3 text-sm" onSubmit={add}
              onChange={() => { setInvalid(''); setError(''); }}>
              <Input label="Ders" name="subject" maxLength={200} required error={fieldError('subject')} />
              <Input label="Sınıf" name="classroom_id" required>
                {data.rooms.map(r => <option key={r.id} value={r.id}>{r.name}</option>)}
              </Input>
              <Input label="Öğretmen" name="teacher_id" required>
                {data.teachers.map(t => <option key={t.id} value={t.id}>{t.first_name} {t.last_name}</option>)}
              </Input>
              <Input label="Gün" name="day_of_week">
                {weekdays.map((label, i) => <option key={label} value={i}>{label}</option>)}
              </Input>
              <Input label="Başlangıç" name="start_time" type="time" required error={fieldError('start_time')} />
              <Input label="Bitiş" name="end_time" type="time" required error={fieldError('end_time')} />
              {error && <p role="alert" className="col-span-full font-medium text-danger">{error}</p>}
              <div className="col-span-full flex justify-end">
                <Button type="submit" variant="primary" aria-disabled={busy}>{busy ? 'Kaydediliyor…' : 'Dersi kaydet'}</Button>
              </div>
            </form>}
        </details>
      </div>
      {canSample && <p role="status" className="text-sm opacity-80">{demo
        ? <><Badge>Örnek</Badge> Bu dersler gerçek değildir. Kayda geçmez, yoklamaya ve sayımlara katılmaz.</>
        : `Kayıtlı ders yok. Düzeni görmek için sınıf listesinden “${DEMO_NAME}” seçebilirsiniz.`}</p>}
      <div className={'rounded-2xl border divide-y divide-slate-500/15 ' + card}>
        {weekdays.map((label, i) => {
          const rows = lessons.filter(r => r.day_of_week === i && (!room || r.classroom_id === room));
          const slots = data.openings?.filter(s => s.day === week[i]);
          return <div key={label} className="grid gap-3 p-4 md:grid-cols-[8rem_1fr]">
            <div><h2 className="font-semibold">{label}</h2>
              {teaching && <small>{week[i].split('-').reverse().join('.')}</small>}</div>
            <div className="space-y-3">
              {!rows.length && <p className="text-sm opacity-65">Programda ders yok.</p>}
              {rows.map(r => <div key={r.id} className="flex flex-wrap gap-x-4 gap-y-1 text-sm items-center">
                <span className="tabular-nums font-semibold">{r.start_time.slice(0, 5)} – {r.end_time.slice(0, 5)}</span>
                <strong>{r.subject}</strong><span>{r.classroom} · {r.teacher}</span>
                {!demo && <button type="button" className="focus-ring ml-auto text-rose-700 in-[.scheme-dark]:text-rose-300 text-xs" disabled={busy}
                  aria-label={`Kaldır · ${r.subject}, ${label} ${r.start_time.slice(0, 5)}`} onClick={() => { setMessage(''); setRemoving(r); }}>Kaldır</button>}
              </div>)}
              {teaching && <div className="flex flex-wrap items-center gap-2 text-xs font-medium">
                Boş saatler {slots.length ? slots.map(s => <span key={s.start} className="rounded-lg bg-emerald-500/15 px-2.5 py-1.5 tabular-nums">{s.start} – {s.end}</span>) : 'yok'}
              </div>}
            </div>
          </div>;
        })}
      </div>
    </>}
  </div>;
}
