import { endTime, Openings, PendingRequests } from './Booking';
import { useEffect, useState } from 'react';
import { CalendarPlus, UserCheck } from 'lucide-react';
import { reasonOf } from '../services/schoolLanguage';
import { assignStudy, checkAvailability, getAssignmentOptions } from '../services/studySessionService';

const fullName = person => [person.first_name, person.last_name].join(' ');
const modes = [['single', 'Birebir'], ['group', 'Grup'], ['class', 'Sınıf']];
const today = () => new Date().toLocaleDateString('sv-SE', { timeZone: 'Europe/Istanbul' });

// initial takvimden seçilen gün, saat, öğretmen ve dersliği ya da onaylanan çalışmanın öğrencisini ve konusunu doldurur. embedded yalnız formu gösterir.
export default function StudyAssignment({ minutes, dark, coach, schedule = [], initial = {}, embedded = false, onCreated, openAttendance }) {
  const [options, setOptions] = useState(null);
  const [mode, setMode] = useState('single');
  const [ids, setIds] = useState(initial.student ? [initial.student] : []);
  const [target, setTarget] = useState('');
  const [search, setSearch] = useState(initial.name || '');
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState('');
  const [created, setCreated] = useState(null);

  useEffect(() => {
    const controller = new AbortController();
    getAssignmentOptions(controller.signal)
      .then(data => { if (!controller.signal.aborted) setOptions(data); })
      .catch(() => { if (!controller.signal.aborted) setError('Atama seçenekleri yüklenemedi.'); });
    return () => controller.abort();
  }, []);

  const { teachers = [], students = [], rooms = [] } = options || {};
  const [teacher, setTeacher] = useState(initial.teacher || '');
  const [room, setRoom] = useState(initial.room || '');
  const [day, setDay] = useState(() => initial.day || today());
  const [start, setStart] = useState(initial.start || '');
  const [end, setEnd] = useState(() => endTime(initial.start, minutes));
  const [checked, setChecked] = useState(null);
  const teacherId = teacher || (teachers.length === 1 ? teachers[0].id : '');
  const from = day + 'T' + start + ':00+03:00';
  const to = day + 'T' + end + ':00+03:00';
  const slot = teacherId && day && start && end && start < end ? [teacherId, from, to].join('/') : '';
  const [retry, setRetry] = useState(0);

  useEffect(() => {
    setChecked(null);
    if (!slot) return;
    const controller = new AbortController();
    const params = { teacher_id: teacherId, start_datetime: from, end_datetime: to };
    checkAvailability(params, controller.signal).then(reason => {
      if (!controller.signal.aborted) setChecked({ slot, reason });
    }).catch(() => {
      if (!controller.signal.aborted) setChecked({ slot, failed: true });
    });
    return () => controller.abort();
  }, [slot, teacherId, from, to, retry]);

  const branches = [...new Set(students.map(s => s.class_branch).filter(Boolean))].sort();
  const classes = [
    ...branches.map(name => ({ key: 'branch:' + name, name, data: { class_branch: name },
      members: students.filter(s => s.class_branch === name) })),
    ...rooms.map(room => ({ key: room.id, name: room.name + ' (kayıtlı sınıf)', data: { target_classroom_id: room.id },
      members: students.filter(s => s.classroom_id === room.id) })).filter(c => c.members.length),
  ];
  const selected = classes.find(c => c.key === target);
  const list = mode === 'class' ? selected?.members || [] : students;
  const count = mode === 'class' ? list.length : ids.length;
  const ready = Boolean(slot) && checked?.slot === slot && !checked.failed && !checked.reason && count > 0 && count <= 500 && (mode !== 'group' || count >= 2);
  const surface = dark ? 'bg-slate-900 border-slate-700' : 'bg-white border-slate-200';
  const field = `block mt-1 w-full rounded-xl border p-3 text-sm ${surface}`;

  async function submit(event) {
    event.preventDefault();
    if (saving || !ready) return;
    const form = new FormData(event.currentTarget);
    setError('');
    setCreated(null);
    const recipients = mode === 'class' ? selected.data :
      mode === 'group' ? { student_ids: ids } : { student_id: ids[0] };
    setSaving(true);
    try {
      const result = await assignStudy({
        ...recipients, teacher_id: teacherId, classroom_id: form.get('room') || null,
        subject: form.get('subject').trim(), notes: form.get('topic').trim() || null,
        start_datetime: from, end_datetime: to,
      });
      setCreated({ ...result, day });
      setTarget('');
      setSearch('');
      setIds([]);
      setRetry(v => v + 1);
      onCreated(result);
    } catch (err) {
      setError(reasonOf(err, 'Atama kaydedilemedi. Alanları ve bağlantınızı kontrol edin.'));
    } finally {
      setSaving(false);
    }
  }

  return (
    <section className="mx-auto max-w-5xl space-y-6">
      {!embedded && <h1 className="text-3xl font-bold">{coach ? 'Görüşme Planla' : 'Etüt & Derslik Yönetimi'}</h1>}
      {coach && <PendingRequests />}
      {!options && !error && <p>Seçenekler yükleniyor…</p>}
      {options && <form onChange={() => { setError(''); setCreated(null); }} onSubmit={submit} className={embedded ? '' : `rounded-2xl border p-6 ${surface}`}>
        <fieldset disabled={saving} className="grid gap-5">
          <div className="grid gap-4 md:grid-cols-2">
            <label>{coach ? 'Görüşme başlığı' : 'Ders'}<input className={field} name="subject" defaultValue={initial.subject} required minLength={2} maxLength={200} placeholder={coach ? 'Çalışma planı' : 'Matematik'} /></label>
            <label>Konu<input className={field} name="topic" maxLength={500} placeholder={coach ? 'Öğrenciyle paylaşılacak konu' : 'Türev soru çözümü'} /></label>
            <label>{coach ? 'Öğrenci koçu' : 'Öğretmen'}<select className={field} name="teacher" required value={teacherId} onChange={e => setTeacher(e.target.value)}>
              {teachers.length !== 1 && <option value="">Öğretmen seçin</option>}
              {teachers.map(t => <option key={t.id} value={t.id}>{fullName(t)}</option>)}
            </select></label>
            <label>Derslik<select className={field} name="room" value={room} onChange={e => setRoom(e.target.value)}>
              <option value="">Derslik belirtilmedi</option>
              {rooms.map(r => <option value={r.id} key={r.id}>{r.name} · {r.capacity} kişilik</option>)}
            </select></label>
          </div>
          <div className="grid gap-4 md:grid-cols-3">
            <label>Tarih<input className={field} name="day" type="date" value={day} onChange={e => setDay(e.target.value)} required /></label>
            <label>Başlangıç (TSİ)<input className={field} name="start" type="time" value={start} onChange={e => { setStart(e.target.value); setEnd(endTime(e.target.value, minutes)); }} required /></label>
            <label>Bitiş (TSİ)<input className={field} name="end" type="time" value={end} onChange={e => setEnd(e.target.value)} required /></label>
          </div>
          {teacherId && day && <Openings minutes={minutes} teacher={teacherId} room={room} day={day} key={teacherId + day + room + retry}
            choose={(a, b) => { setStart(a); setEnd(b); setError(''); setCreated(null); }} />}
          {start && end && start >= end && <p role="alert">Bitiş başlangıçtan sonra olmalı.</p>}
          {slot && <div aria-live="polite" className="rounded-xl bg-slate-500/10 p-3 text-sm">
            {checked?.slot !== slot ? 'Takvim kontrol ediliyor…' : checked.failed ?
              <button type="button" onClick={() => setRetry(v => v + 1)}>Takvim alınamadı. Tekrar dene</button> :
              checked.reason ? <span className="text-rose-700 in-[.scheme-dark]:text-rose-300">{checked.reason}</span> :
              'Takvim uygun. Öğrenci ve derslik kayıt sırasında yeniden kontrol edilir.'}
          </div>}
          {!coach && <div className="flex flex-wrap gap-2">
            {modes.map(([value, text]) => <button key={value} type="button" aria-pressed={mode === value}
              className={`rounded-xl px-5 py-2 font-medium ${mode === value ? 'bg-indigo-600 text-white' : 'bg-slate-500/10'}`}
              onClick={() => { setMode(value); setTarget(''); setIds([]); setSearch(''); setCreated(null); setError(''); }}>
              {text}
            </button>)}
          </div>}
          {mode === 'class' ? <label>Atanacak sınıf
            <select className={field} required value={target} onChange={e => setTarget(e.target.value)}>
              <option value="">Sınıf seçin</option>
              {classes.map(c => <option key={c.key} value={c.key}>{c.name} · {c.members.length} öğrenci</option>)}
            </select>
            {!classes.length && <small>Aktif öğrencisi olan sınıf bulunamadı.</small>}
          </label> : <input aria-label="Öğrenci ara" className={field} placeholder="Ad veya soyad ile ara"
            value={search} onChange={e => setSearch(e.target.value)} />}
          <div className="grid max-h-56 gap-1 overflow-auto md:grid-cols-2">
            {list.filter(s => fullName(s).toLocaleLowerCase('tr').includes(search.trim().toLocaleLowerCase('tr')))
              .map(s => <label key={s.id} className="flex items-center gap-3 rounded-lg bg-slate-500/5 p-3">
                {mode !== 'class' && <input type={mode === 'single' ? 'radio' : 'checkbox'} name="students"
                  checked={ids.includes(s.id)} onChange={e => setIds(mode === 'single' ? [s.id] :
                    e.target.checked ? [...ids, s.id] : ids.filter(id => id !== s.id))} />}
                {fullName(s)} <small className="opacity-70">{s.class_branch}</small>
              </label>)}
          </div>
          <div className="flex flex-wrap items-center justify-between gap-3">
            <span>{count} öğrenci seçildi {mode === 'group' && count < 2 && '· En az iki öğrenci seçin'}</span>
            <button disabled={!ready || saving || !teachers.length} className="flex items-center gap-2 rounded-xl bg-indigo-600 px-5 py-3 font-semibold text-white disabled:opacity-50">
              <CalendarPlus size={18} /> {saving ? 'Kaydediliyor…' : coach ? 'Görüşme Planla' : 'Etüt Ata'}
            </button>
          </div>
        </fieldset>
      </form>}
      {error && <p role="alert" className="text-rose-700 in-[.scheme-dark]:text-rose-300">{error}</p>}
      {created && <div role="status" className="flex flex-wrap items-center justify-between gap-4 rounded-xl bg-emerald-500/10 p-4">
        {coach ? 'Görüşme planlandı.' : created.student_count + ' öğrenciye etüt atandı.'}
        <button className="flex items-center gap-2 font-semibold" onClick={() => openAttendance(created.day, created.id)}>
          <UserCheck size={16} /> Yoklamayı aç
        </button>
      </div>}
      {!embedded && <h2 className="text-xl font-semibold">{coach ? 'Görüşmelerim' : 'Etüt programı'}</h2>}
      {!embedded && !schedule.length && <p className="text-sm opacity-70">Henüz kaydedilmiş bir oturum yok.</p>}
      {schedule.map(s => <div key={s.id} className={`flex flex-wrap items-center justify-between gap-3 rounded-xl border p-4 ${surface}`}>
        <div><strong>{s.subject} · {s.topic}</strong><p className="text-sm opacity-70">{s.date} · {s.classroomName}</p></div>
        <button className="rounded-lg bg-indigo-500/10 px-4 py-2 font-semibold" onClick={() => openAttendance(s.day, s.id)}>Yoklama</button>
      </div>)}
    </section>
  );
}
