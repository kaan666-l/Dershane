import { useEffect, useRef, useState } from 'react';
import { CalendarPlus, Plus, RefreshCw, TriangleAlert } from 'lucide-react';
import Badge from '../components/Badge';
import Button from '../components/Button';
import ConfirmDialog from '../components/ConfirmDialog';
import EmptyState from '../components/EmptyState';
import Input from '../components/Input';
import Modal from '../components/Modal';
import Skeleton from '../components/Skeleton';
import api from '../services/api';
import { addDays, formatDay, today, weekdays } from '../services/calendarLayout';
import { dayName } from '../services/lessonWeek';
import { reasonOf } from '../services/schoolLanguage';
import { getAssignmentOptions } from '../services/studySessionService';
import { clashes, difference, lineName, nextMonday, short, sorted, toSave } from '../services/timetableDraft';
import LessonFields, { missingField } from './LessonFields';

const url = '/class-schedules/draft';
const unsure = 'İşlemin sonucu doğrulanamadı. Tekrar denemeden önce sayfayı yenileyin.';
const failure = (error, text) => error.response?.status < 500 ? reasonOf(error, text) : unsure;
const when = value => new Date(value).toLocaleString('tr-TR', { timeZone: 'Europe/Istanbul', dateStyle: 'long', timeStyle: 'short' });

function Start({ onStart, busy }) {
  const [week, setWeek] = useState(today);
  return <section className="space-y-4 rounded-panel border border-line bg-surface p-4 sm:p-6">
    <div><h2 className="text-lg font-semibold">Yeni program hazırlayın</h2>
      <p className="mt-1 max-w-2xl text-sm text-ink-muted">Taslağı yalnız müdür görür. Yayınlayana kadar hiçbir ders değişmez. Yayınlanan program sizin seçtiğiniz günde başlar.</p></div>
    <form className="flex flex-wrap items-end gap-3" onSubmit={event => { event.preventDefault(); if (week) onStart(week); }}>
      <Input label="Kopyalanacak hafta" type="date" required value={week} onChange={event => setWeek(event.target.value)} className="w-48" />
      <Button type="submit" variant="primary" icon={CalendarPlus} aria-disabled={busy}>Bu haftanın programını kopyala</Button>
      <Button aria-disabled={busy} onClick={() => onStart(null)}>Boş taslakla başla</Button>
    </form>
  </section>;
}

function LessonForm({ value, rooms, teachers, onSave, onClose }) {
  const [invalid, setInvalid] = useState('');
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);

  async function submit(event) {
    event.preventDefault();
    if (busy) return;
    const form = event.currentTarget;
    const values = Object.fromEntries(new FormData(form));
    const wrong = missingField(values);
    setInvalid(wrong);
    if (wrong) return setTimeout(() => form.elements[wrong]?.focus());
    setBusy(true);
    const problem = await onSave({ ...values, subject: values.subject.trim(), day_of_week: Number(values.day_of_week), lesson_id: value?.lesson_id || null });
    if (problem) {
      setError(problem);
      setBusy(false);
    }
  }

  return <Modal title={value ? 'Taslaktaki dersi düzenle' : 'Taslağa ders ekle'} locked={busy} onClose={onClose}>
    <form className="grid items-start gap-3 sm:grid-cols-2" noValidate onSubmit={submit} onChange={() => { setInvalid(''); setError(''); }}>
      <LessonFields rooms={rooms} teachers={teachers} value={value || undefined} invalid={invalid} />
      {error && <p role="alert" className="col-span-full text-sm font-medium text-danger">{error}</p>}
      <div className="col-span-full mt-3 flex flex-wrap justify-end gap-2">
        <Button aria-disabled={busy} onClick={() => { if (!busy) onClose(); }}>Vazgeç</Button>
        <Button type="submit" variant="primary" aria-disabled={busy}>{busy ? 'Kaydediliyor…' : 'Taslağa kaydet'}</Button>
      </div>
    </form>
  </Modal>;
}

function Lines({ title, tone, rows, children }) {
  return rows.length > 0 && <div><h4 className="flex items-center gap-2 font-semibold"><Badge tone={tone}>{rows.length}</Badge>{title}</h4>
    <ul className="mt-1 divide-y divide-line">{rows.map((row, index) => <li key={index} className="wrap-anywhere py-1.5">{children(row)}</li>)}</ul></div>;
}

// Yayından önce neyin değişeceği. Sorun varsa yayınlama düğmesi hiç çıkmaz.
function Preview({ version, onPublished }) {
  const [day, setDay] = useState(nextMonday);
  const [plan, setPlan] = useState(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const [asking, setAsking] = useState(false);
  const result = useRef(null);
  useEffect(() => { setPlan(null); setError(''); }, [version, day]);

  async function look(event) {
    event.preventDefault();
    if (busy) return;
    setBusy(true);
    setError('');
    try {
      const { data } = await api.get(url + '/preview', { params: { starts_on: day }, timeout: 20000 });
      setPlan({ ...data, day });
      setTimeout(() => result.current?.focus());
    } catch (problem) {
      setError(failure(problem, 'Ön izleme açılamadı. Başlangıç gününü kontrol edin.'));
    } finally {
      setBusy(false);
    }
  }

  async function publish() {
    try {
      await api.post(url + '/publish', { version, starts_on: plan.day }, { timeout: 30000 });
    } catch (problem) {
      if (!(problem.response?.status < 500)) throw problem;
      return reasonOf(problem, 'Program yayınlanamadı. Ön izlemeyi yeniden açın.');
    }
  }

  const line = row => `${row.classroom} · ${lineName(row)} · ${row.teacher}`;
  const nothing = plan && !plan.added.length && !plan.changed.length && !plan.removed.length;
  return <section aria-labelledby="yayin" className="space-y-4 rounded-panel border border-line bg-surface p-4 sm:p-6">
    {asking && <ConfirmDialog title="Programı yayınla" confirmLabel="Programı yayınla" onConfirm={publish} onClose={() => setAsking(false)} onDone={() => onPublished(plan)}>
      <p>Yeni program {dayName(plan.day, { year: 'numeric' })} günü başlar. O güne kadar şimdiki program geçerlidir, yapılmış dersler ve yoklamalar değişmez.</p>
      <p className="mt-2">Bildirim tercihi açıksa programı değişen {plan.students} öğrenciye, velilerine ve {plan.teachers} öğretmene haber verilir.</p>
    </ConfirmDialog>}
    <h3 id="yayin" className="text-lg font-semibold">Ön izleme ve yayın</h3>
    <form className="flex flex-wrap items-end gap-3" onSubmit={look}>
      <Input label="Yeni programın ilk günü" type="date" required min={addDays(today(), 1)} value={day} onChange={event => setDay(event.target.value)} className="w-52" />
      <Button type="submit" aria-disabled={busy}>{busy ? 'Hesaplanıyor…' : 'Ön izlemeyi aç'}</Button>
    </form>
    {error && <p role="alert" className="text-sm font-medium text-danger">{error}</p>}
    {plan && <div ref={result} tabIndex={-1} role="region" aria-label="Programın ön izlemesi" className="focus-ring space-y-4 text-sm">
      <p>{nothing ? 'Taslak şimdiki programla aynı.' : `${plan.added.length} ders eklenecek, ${plan.changed.length} ders değişecek, ${plan.removed.length} ders kalkacak.`} {plan.same} ders aynı kalacak.</p>
      <Lines title="Yayından önce düzeltin" tone="bad" rows={plan.problems}>{text => text}</Lines>
      <Lines title="Eklenecek" tone="good" rows={plan.added}>{line}</Lines>
      <Lines title="Değişecek" tone="accent" rows={plan.changed}>{row => <><span className="font-medium">{row.before.classroom} · {lineName(row.before)}</span><br />
        <span className="text-ink-muted">{difference(row).join(' · ')}</span></>}</Lines>
      <Lines title="Kalkacak" tone="warn" rows={plan.removed}>{line}</Lines>
      {plan.dropped > 0 && <p>{plan.dropped} tek günlük değişiklik, dersi kalktığı veya değiştiği için geçersiz olacak.</p>}
      {!nothing && !plan.problems.length && <Button variant="primary" onClick={() => setAsking(true)}>Programı yayınla</Button>}
    </div>}
  </section>;
}

export default function TimetableDraft({ onPublished }) {
  const [data, setData] = useState(null);
  const [version, setVersion] = useState(0);
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState('');
  const [error, setError] = useState('');
  const [room, setRoom] = useState('');
  const [editing, setEditing] = useState(null);
  const [asking, setAsking] = useState('');
  const heading = useRef(null);

  useEffect(() => {
    const controller = new AbortController();
    const signal = controller.signal;
    setData(null);
    Promise.all([api.get(url, { signal }), getAssignmentOptions(signal)])
      .then(([state, options]) => setData({ draft: state.data.draft, rooms: options.rooms, teachers: options.teachers }))
      .catch(() => { if (!signal.aborted) setData(false); });
    return () => controller.abort();
  }, [version]);

  if (data === null) return <div className="space-y-3"><p role="status" className="sr-only">Taslak yükleniyor…</p>{[1, 2, 3].map(row => <Skeleton key={row} className="h-16" />)}</div>;
  if (!data) return <EmptyState icon={TriangleAlert} role="alert" title="Taslak alınamadı" action={<Button icon={RefreshCw} onClick={() => setVersion(value => value + 1)}>Yeniden dene</Button>}>Bağlantınızı kontrol edip yeniden deneyin.</EmptyState>;

  const { draft, rooms, teachers } = data;
  const alert = error && <p role="alert" className="text-sm font-medium text-danger">{error}</p>;

  async function start(week) {
    if (busy) return;
    setBusy(true);
    setError('');
    try {
      const { data: state } = await api.post(url, { copy_of: week }, { timeout: 15000 });
      setData({ ...data, draft: state.draft });
      setMessage(week ? `${state.draft.lessons.length} ders taslağa kopyalandı.` : 'Boş taslak açıldı.');
      setTimeout(() => heading.current?.focus());
    } catch (problem) {
      setError(failure(problem, 'Taslak açılamadı.'));
    } finally {
      setBusy(false);
    }
  }

  if (!draft) return <div className="space-y-4">{message && <p role="status" className="rounded-control bg-accent-soft p-3 text-sm">{message}</p>}{alert}<Start onStart={start} busy={busy} /></div>;

  // Her değişiklik taslağın bütününü kaydeder. Başka bir müdür araya girdiyse sunucu reddeder.
  async function save(lessons, text) {
    try {
      const { data: state } = await api.put(url, { version: draft.version, lessons: toSave(lessons) }, { timeout: 15000 });
      setData({ ...data, draft: state.draft });
      setMessage(text);
    } catch (problem) {
      if (!(problem.response?.status < 500)) throw problem;
      return reasonOf(problem, 'Taslak kaydedilemedi. Alanları kontrol edin.');
    }
  }

  const lessons = sorted(draft.lessons);
  const wrong = clashes(lessons);
  const shownRooms = [...new Map(lessons.map(row => [row.classroom_id, row.classroom]))].sort((a, b) => a[1].localeCompare(b[1], 'tr'));
  const filter = shownRooms.some(([id]) => id === room) ? room : '';
  const without = index => lessons.filter((_, place) => place !== index);

  return <div className="space-y-4">
    {editing && <LessonForm value={editing.value} rooms={rooms} teachers={teachers} onClose={() => setEditing(null)} onSave={async lesson => {
      try {
        const problem = await save(editing.value ? lessons.map((row, place) => place === editing.index ? lesson : row) : [...lessons, lesson], editing.value ? 'Ders taslakta değişti.' : 'Ders taslağa eklendi.');
        if (!problem) setEditing(null);
        return problem;
      } catch {
        return unsure;
      }
    }} />}
    {asking === 'discard' && <ConfirmDialog title="Taslağı sil" confirmLabel="Taslağı sil" onClose={() => setAsking('')} onDone={() => { setMessage('Taslak silindi.'); setData({ ...data, draft: null }); }}
      onConfirm={async () => {
        try {
          await api.delete(url, { timeout: 10000 });
        } catch (problem) {
          if (!(problem.response?.status < 500)) throw problem;
          return reasonOf(problem, 'Taslak silinemedi.');
        }
      }}>{`${lessons.length} derslik taslak silinsin mi? Şimdiki program değişmez.`}</ConfirmDialog>}
    {asking.row && <ConfirmDialog title="Dersi taslaktan çıkar" confirmLabel="Dersi çıkar" onClose={() => setAsking('')}
      onConfirm={() => save(without(asking.index), 'Ders taslaktan çıkarıldı.')}>{`${asking.row.classroom} · ${lineName(asking.row)} taslaktan çıkarılsın mı? Şimdiki program değişmez.`}</ConfirmDialog>}
    {message && <p role="status" className="rounded-control bg-accent-soft p-3 text-sm">{message}</p>}
    {alert}
    <div className="flex flex-wrap items-end justify-between gap-3">
      <div><h2 ref={heading} tabIndex={-1} className="focus-ring flex flex-wrap items-center gap-2 text-lg font-semibold">Yeni program <Badge tone="warn">Taslak</Badge></h2>
        <p className="text-sm text-ink-muted">Yalnız müdür görür. {draft.updated_by}, {when(draft.updated_at)} tarihinde kaydetti.</p></div>
      <div className="flex flex-wrap items-end gap-2">
        {shownRooms.length > 1 && <Input label="Sınıf" className="w-40" value={filter} onChange={event => setRoom(event.target.value)}>
          <option value="">Tüm sınıflar</option>{shownRooms.map(([id, name]) => <option key={id} value={id}>{name}</option>)}</Input>}
        <Button icon={Plus} variant="primary" disabled={!rooms.length || !teachers.length} onClick={() => { setMessage(''); setEditing({}); }}>Ders ekle</Button>
        <Button onClick={() => { setMessage(''); setAsking('discard'); }}>Taslağı sil</Button>
      </div>
    </div>
    {(!rooms.length || !teachers.length) && <p className="text-sm">Ders eklemek için önce kurumda bir öğretmen ve derslik tanımlanmalı.</p>}
    <ol className="divide-y divide-line rounded-panel border border-line bg-surface">{weekdays.map((name, day) => {
      const rows = lessons.map((row, index) => ({ row, index })).filter(({ row }) => row.day_of_week === day && (!filter || row.classroom_id === filter));
      return <li key={name} className="grid gap-3 p-4 md:grid-cols-[9rem_1fr]">
        <h3 className="font-semibold">{name}</h3>
        <div className="min-w-0 space-y-3 text-sm">{!rows.length && <p className="text-ink-muted">Ders yok.</p>}
          {rows.map(({ row, index }) => <div key={index} className="flex flex-wrap items-center gap-x-4 gap-y-1">
            <span className="font-semibold tabular-nums">{short(row.start_time)} – {short(row.end_time)}</span>
            <span className="min-w-0 wrap-anywhere"><strong>{row.subject}</strong> · {row.classroom} · {row.teacher}</span>
            {wrong.has(index) && <Badge tone="bad">{wrong.get(index)}</Badge>}
            <span className="ml-auto flex gap-1">
              <Button variant="quiet" aria-label={`Düzenle · ${row.classroom}, ${lineName(row)}`} onClick={() => { setMessage(''); setEditing({ value: row, index }); }}>Düzenle</Button>
              <Button variant="quiet" aria-label={`Çıkar · ${row.classroom}, ${lineName(row)}`} onClick={() => { setMessage(''); setAsking({ row, index }); }}>Çıkar</Button></span>
          </div>)}</div>
      </li>;
    })}</ol>
    <Preview version={draft.version} onPublished={plan => onPublished(`Yeni program yayınlandı. ${formatDay(plan.day)} günü başlıyor.`, plan.day)} />
  </div>;
}
