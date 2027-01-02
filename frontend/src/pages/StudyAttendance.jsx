import { useEffect, useRef, useState } from 'react';
import { CalendarCheck, CalendarX, Check, Clock, RefreshCw, Save, Search, TriangleAlert, X } from 'lucide-react';
import Badge from '../components/Badge';
import Button from '../components/Button';
import ConfirmDialog from '../components/ConfirmDialog';
import EmptyState from '../components/EmptyState';
import Input from '../components/Input';
import Segments from '../components/Segments';
import { needsReason } from '../services/attendanceReport';
import { reasonOf } from '../services/schoolLanguage';
import { getAttendance, getMissingRolls, saveAttendance } from '../services/studySessionService';
import PaperRolls from './PaperRolls';

const marks = [
  ['present', 'Var', Check, 'bg-emerald-700'],
  ['late', 'Geç', Clock, 'bg-amber-700'],
  ['absent', 'Yok', X, 'bg-rose-700'],
  ['excused', 'İzinli', CalendarCheck, 'bg-indigo-600'],
];
const nameOf = status => marks.find(([id]) => id === status)?.[1] || 'İşaretlenmedi';
const words = {
  lesson: { one: 'Ders', all: 'Tüm dersler', none: 'Seçili tarihte size açık ders yok.', filtered: 'Filtrelere uygun ders yok.' },
  study: { one: 'Etüt', all: 'Tüm etütler', none: 'Seçili tarihte size açık etüt yok.', filtered: 'Filtrelere uygun etüt yok.' },
  meeting: { one: 'Görüşme', all: 'Tüm görüşmeler', none: 'Seçili tarihte görüşmeniz yok.', filtered: 'Filtrelere uygun görüşme yok.' },
};
const zone = { timeZone: 'Europe/Istanbul' };
const today = () => new Date().toLocaleDateString('sv-SE', zone);
const time = value => new Date(value).toLocaleTimeString('tr-TR', { ...zone, hour: '2-digit', minute: '2-digit' });
const date = value => new Date(value).toLocaleDateString('tr-TR', { ...zone, day: 'numeric', month: 'long', weekday: 'short' });
const moment = value => new Date(value).toLocaleString('tr-TR', { ...zone, dateStyle: 'short', timeStyle: 'short' });
const rowKey = row => `${row.event}:${row.student_id}`;
const room = row => row.class_branch || row.classroom || 'Sınıf belirtilmedi';
const hours = row => `${time(row.start_datetime)} – ${time(row.end_datetime)}`;
const label = row => `${hours(row)} · ${row.subject?.trim() || 'Genel / Belirtilmemiş'}`;
const SHORT = 3;

// Bitmiş ama işaretlenmemiş öğrencisi olan saatler. Kimse sessizce gelmiş veya gelmemiş sayılmaz.
function Missing({ state, coach, teacher, onOpen, onRetry }) {
  const [all, setAll] = useState(false);
  const { rows, failed } = state;
  if (failed) return <p role="alert" className="flex flex-wrap items-center gap-3 rounded-panel border border-line bg-surface p-4 text-sm">
    Eksik yoklamalar alınamadı. <Button onClick={onRetry}>Tekrar dene</Button></p>;
  if (!rows) return null;
  return <section aria-label="Eksik yoklamalar" className="space-y-2 rounded-panel border border-line bg-surface p-4 print:hidden">
    <h2 className="flex flex-wrap items-center gap-2 font-semibold">Eksik yoklamalar <Badge tone={rows.length ? 'warn' : 'good'}>{rows.length || 'Yok'}</Badge></h2>
    <p className="text-sm text-ink-muted">{coach ? 'Son 30 günde biten ve yoklaması tamamlanmayan görüşmeler.' : 'Son 30 günde biten ve yoklaması tamamlanmayan ders ve etütler.'}</p>
    {rows.length > 0 && <ul className={'divide-y divide-line ' + (all ? 'max-h-96 overflow-y-auto' : '')}>
      {rows.slice(0, all ? rows.length : SHORT).map(row => <li key={`${row.kind}:${row.id}:${row.day}`} className="flex flex-wrap items-center justify-between gap-x-4 gap-y-2 py-2.5">
        <div className="min-w-0 text-sm"><strong className="wrap-anywhere">{row.subject}</strong> <span className="text-ink-muted">· {row.kind === 'lesson' ? 'Ders' : coach ? 'Görüşme' : 'Etüt'}</span>
          <p className="wrap-anywhere tabular-nums text-ink-muted">{[date(row.start_datetime), hours(row), row.place, !teacher && !coach && row.teacher].filter(Boolean).join(' · ')}</p></div>
        <div className="flex items-center gap-3"><span className="text-sm tabular-nums">{row.unmarked} / {row.students} öğrenci eksik</span>
          <Button onClick={() => onOpen(row)} aria-label={`Yoklamayı tamamla · ${row.subject} · ${date(row.start_datetime)} ${hours(row)}`}>Tamamla</Button></div>
      </li>)}</ul>}
    {rows.length > SHORT && <Button variant="quiet" aria-expanded={all} onClick={() => setAll(!all)}>{all ? 'Daha az göster' : `Tümünü göster (${rows.length})`}</Button>}
  </section>;
}

export default function StudyAttendance({ me, userId, teacher, coach, dirtyRef }) {
  const keys = { day: `attendanceDay:${userId}`, event: `attendanceSession:${userId}`, kind: `attendanceKind:${userId}` };
  const [kind, setKind] = useState(() => coach ? 'study' : sessionStorage.getItem(keys.kind) || 'lesson');
  const [day, setDay] = useState(() => sessionStorage.getItem(keys.day) || today());
  const [event, setEvent] = useState(() => sessionStorage.getItem(keys.event) || '');
  const [rows, setRows] = useState([]);
  const [roomName, setRoom] = useState('');
  const [search, setSearch] = useState('');
  const [filter, setFilter] = useState('');
  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);
  const [message, setMessage] = useState('');
  const [error, setError] = useState('');
  const [reason, setReason] = useState('');
  const [reasonError, setReasonError] = useState('');
  const [version, setVersion] = useState(0);
  const [saves, setSaves] = useState(0);
  const [missing, setMissing] = useState({});
  const [next, setNext] = useState(null);
  const form = useRef(null);
  const word = words[coach ? 'meeting' : kind];
  const paper = kind === 'paper';

  useEffect(() => { sessionStorage.setItem(keys.event, event); }, [keys.event, event]);
  useEffect(() => {
    sessionStorage.setItem(keys.day, day);
    sessionStorage.setItem(keys.kind, kind);
    const controller = new AbortController();
    setLoading(true);
    setRows([]);
    setError('');
    setMessage('');
    setReason('');
    setReasonError('');
    if (kind === 'paper') {
      setLoading(false);
      return;
    }
    getAttendance(kind, day, controller.signal)
      .then(data => {
        if (controller.signal.aborted) return;
        setRows(data);
        setEvent(old => data.some(r => r.event === old) ? old : data[0]?.event || '');
      })
      .catch(err => {
        if (!controller.signal.aborted) setError(reasonOf(err, 'Yoklama yüklenemedi. Tekrar deneyin.'));
      })
      .finally(() => { if (!controller.signal.aborted) setLoading(false); });
    return () => controller.abort();
  }, [kind, day, version, keys.day, keys.kind]);

  useEffect(() => {
    const controller = new AbortController();
    getMissingRolls(controller.signal).then(data => { if (!controller.signal.aborted) setMissing({ rows: data }); })
      .catch(() => { if (!controller.signal.aborted) setMissing({ failed: true }); });
    return () => controller.abort();
  }, [version, saves]);

  const pending = rows.filter(row => row.dirty);
  const corrected = pending.filter(row => needsReason(row));
  const dirty = pending.length > 0;
  useEffect(() => {
    dirtyRef.current = dirty;
    function warn(e) { e.preventDefault(); e.returnValue = true; }
    if (dirty) window.addEventListener('beforeunload', warn);
    return () => { dirtyRef.current = false; window.removeEventListener('beforeunload', warn); };
  }, [dirty, dirtyRef]);
  const missingMark = pending.some(row => !row.status);
  const byRoom = rows.filter(row => !roomName || room(row) === roomName);
  const events = new Map();
  for (const row of byRoom) {
    const entry = events.get(row.event);
    if (entry) entry.count += 1;
    else events.set(row.event, { ...row, count: 1 });
  }
  const visible = byRoom.filter(row =>
    (!event || row.event === event) &&
    (!filter || (row.status || 'unmarked') === filter) &&
    row.student_name.toLocaleLowerCase('tr').includes(search.trim().toLocaleLowerCase('tr'))
  );
  const open = visible.filter(row => row.editable && !row.status);
  const busy = saving || loading;

  function change(ids, patch) {
    if (rows.filter(row => row.dirty || (row.editable && ids.has(rowKey(row)))).length > 500) {
      setError('Tek seferde en fazla 500 öğrenci kaydedilebilir. Filtreyle daha az öğrenci seçin.');
      return;
    }
    setMessage('');
    setError('');
    setRows(old => old.map(row => row.editable && ids.has(rowKey(row))
      ? { ...row, before: row.dirty ? row.before : row.status, ...patch, dirty: true } : row));
  }

  // target: { kind, day, id }. Kaydedilmemiş değişiklik varsa önce sorulur.
  function reload(target) {
    if (!target.day) return;
    if (dirty) setNext(target);
    else load(target);
  }

  function load(target) {
    if (target.id) setEvent(target.id);
    else if (target.day !== day || target.kind !== kind) setEvent('');
    setRoom('');
    setFilter('');
    setSearch('');
    setKind(target.kind);
    setDay(target.day);
    setVersion(v => v + 1);
  }

  async function submit() {
    const why = reason.trim();
    if (corrected.length && !why) {
      setReasonError('Düzeltmenin nedenini yazın.');
      form.current.querySelector('[name=reason]').focus();
      return;
    }
    setSaving(true);
    setMessage('');
    setError('');
    try {
      const batch = await saveAttendance(kind, pending.map(row => needsReason(row) ? { ...row, reason: why } : row));
      const saved = new Map(batch.map(row => [rowKey(row), row]));
      if (pending.some(row => !saved.has(rowKey(row)))) {
        setError('Kayıtların tamamı doğrulanamadı. Değişiklikler korunuyor.');
        return;
      }
      setRows(old => old.map(row => saved.get(rowKey(row)) || row));
      setReason('');
      setSaves(n => n + 1);
      setMessage(`${saved.size} yoklama kaydedildi.` + (corrected.length ? ` ${corrected.length} düzeltme geçmişe işlendi.` : ''));
    } catch (err) {
      setError(reasonOf(err, 'Kayıt tamamlanamadı. Bekleyen değişiklikleri tekrar deneyin.'));
    } finally {
      setSaving(false);
    }
  }

  return (
    <section ref={form} className="mx-auto max-w-6xl space-y-4 text-ink">
      {next && <ConfirmDialog title="Kaydedilmemiş yoklama var" confirmLabel="Değişiklikleri sil"
        onClose={() => setNext(null)} onDone={() => load(next)}>
        {`Kaydedilmemiş ${pending.length} yoklama değişikliği silinsin mi? Vazgeçerseniz değişiklikler korunur.`}
      </ConfirmDialog>}
      <header className={'flex flex-wrap items-center justify-between gap-4 ' + (paper ? 'print:hidden' : '')}>
        <div>
          <h1 className="text-title">{coach ? 'Görüşme Yoklaması' : 'Yoklama'}</h1>
          <p className="mt-1 text-sm text-ink-muted">
            {coach ? 'Yalnızca kendi görüşmeleriniz' : teacher ? 'Yalnızca kendi ders ve etütleriniz' : 'Kurumunuzdaki bütün dersler ve etütler'} · {day.split('-').reverse().join('.')}
          </p>
          {!paper && <p className="mt-1 text-sm tabular-nums text-ink-muted">{visible.length} öğrenci kaydı · {visible.filter(r => !r.status).length} işaretlenmedi</p>}
        </div>
        {!paper && <Button variant="primary" icon={Save} onClick={submit} disabled={busy || !dirty || missingMark}>{saving ? 'Kaydediliyor…' : `Kaydet (${pending.length})`}</Button>}
      </header>
      {!paper && <Missing state={missing} coach={coach} teacher={teacher} onOpen={reload} onRetry={() => setSaves(n => n + 1)} />}
      {!coach && <Segments label="Yoklama türü" value={kind} disabled={busy} options={[['lesson', 'Dersler'], ['study', 'Etüt ve görüşmeler'], ['paper', 'Kesinti için boş liste']]}
        onChange={value => reload({ kind: value, day })} />}
      {paper ? <PaperRolls day={day} me={me} manager={!teacher} /> : <fieldset disabled={busy} className="min-w-0 space-y-4">
        <div className="grid items-start gap-3 rounded-panel border border-line bg-surface p-4 sm:grid-cols-2 xl:grid-cols-4 print:hidden">
          <Input label="Tarih" type="date" value={day} onChange={e => reload({ kind, day: e.target.value })} />
          <Input label="Sınıf / derslik" value={roomName} onChange={e => { setRoom(e.target.value); setEvent(''); }}>
            <option value="">Tüm sınıflar</option>
            {[...new Set(rows.map(room))].map(name => <option key={name}>{name}</option>)}
          </Input>
          <Input label={word.one} className="sm:col-span-2" value={event} onChange={e => setEvent(e.target.value)}>
            <option value="">{word.all}</option>
            {[...events.values()].map(row => <option key={row.event} value={row.event}>
              {[label(row), row.count === 1 ? row.student_name : `${row.count} öğrenci`, row.classroom || 'Derslik belirtilmedi', !teacher && row.teacher].filter(Boolean).join(' · ')}
            </option>)}
          </Input>
          <Input label="Öğrenci ara" icon={Search} className="sm:col-span-2" value={search} onChange={e => setSearch(e.target.value)} />
          <Input label="Durum" value={filter} onChange={e => setFilter(e.target.value)}>
            <option value="">Tüm durumlar</option>
            <option value="unmarked">İşaretlenmedi</option>
            {marks.map(([id, text]) => <option key={id} value={id}>{text}</option>)}
          </Input>
          <div className="flex flex-wrap gap-2 sm:pt-6">
            <Button icon={Check} disabled={!open.length} onClick={() => change(new Set(open.map(rowKey)), { status: 'present' })}>Kalanları Var yap ({open.length})</Button>
            <Button icon={RefreshCw} onClick={() => reload({ kind, day, id: event })}>Yenile</Button>
          </div>
        </div>
        {corrected.length > 0 && <div className="rounded-panel border border-line bg-surface p-4">
          <Input label="Düzeltme nedeni" name="reason" required maxLength={300} value={reason} error={reasonError}
            placeholder="Örn. Liste yanlış okunmuş, öğrenci dersteydi"
            help={`Kaydedilmiş ${corrected.length} yoklama değişiyor. Neden, adınızla birlikte saklanır.${corrected.some(row => row.before === 'absent') ? ' Veliye “Yok” kaydının düzeltildiği bildirilir.' : ''}`}
            onChange={e => { setReason(e.target.value); setReasonError(''); }} />
        </div>}
        <p role="status" className="text-sm text-emerald-700 in-[.scheme-dark]:text-emerald-300">{message}</p>
        {error && <p role="alert" className="text-sm font-medium text-danger">{error}</p>}
        {missingMark && <p role="alert" className="text-sm">Not eklediğiniz öğrenci için bir durum seçin.</p>}
        {loading ? <p>Yoklama yükleniyor…</p> : !visible.length && !error &&
          <EmptyState icon={CalendarX} title={rows.length ? word.filtered : word.none}>{rows.length ? 'Filtreleri değiştirin.' : 'Başka bir tarih seçebilirsiniz.'}</EmptyState>}
        {visible.length > 0 && <ul className="divide-y divide-line rounded-panel border border-line bg-surface">{visible.map(row => (
          <li key={rowKey(row)} className="flex flex-wrap items-center gap-x-4 gap-y-3 p-4">
            <div className="min-w-44 flex-1">
              <h2 className="font-semibold">{row.student_name} {row.dirty && <span role="img" aria-label="Kaydedilmedi" className="text-amber-700 in-[.scheme-dark]:text-amber-300">●</span>}
                {row.dirty && <span className="hidden print:inline">(kaydedilmedi)</span>}</h2>
              <p className="mt-1 text-xs tabular-nums text-ink-muted">{[...new Set([label(row), row.class_branch, row.classroom])].filter(Boolean).join(' · ')}</p>
              <p className="hidden wrap-anywhere text-sm print:block"><strong>{nameOf(row.status)}</strong>{row.note && ' · ' + row.note}</p>
              {row.correction && <p className="mt-1 wrap-anywhere text-xs text-ink-muted">Düzeltildi: {nameOf(row.correction.old)} → {nameOf(row.correction.new)}
                {[row.correction.reason, row.correction.by, moment(row.correction.at)].filter(Boolean).map(part => ' · ' + part)}</p>}
              {!row.editable && <p className="mt-1 flex items-center gap-1 text-xs text-amber-700 in-[.scheme-dark]:text-amber-300"><TriangleAlert size={13} aria-hidden="true" />{row.blocked_reason || 'Henüz başlamadı'}</p>}
            </div>
            <div className="flex flex-wrap gap-1 print:hidden" role="group" aria-label={row.student_name}>
              {marks.map(([id, text, Icon, color]) => (
                <button key={id} type="button" disabled={!row.editable} aria-pressed={row.status === id}
                  onClick={() => change(new Set([rowKey(row)]), { status: id })}
                  className={`focus-ring flex min-h-9 items-center gap-1 rounded-control border px-3 py-1.5 text-sm font-medium ${row.status === id ? color + ' border-transparent text-white' : 'border-line-strong enabled:hover:bg-accent-soft disabled:opacity-50'}`}>
                  <Icon size={15} aria-hidden="true" /> {text}
                </button>
              ))}
            </div>
            <input className="focus-ring min-h-9 min-w-0 grow rounded-control border border-line-strong bg-surface px-3 py-1.5 text-base text-ink placeholder:text-ink-muted disabled:opacity-50 sm:text-sm print:hidden"
              aria-label={`${row.student_name} için not`} placeholder="Not ekle (isteğe bağlı)"
              disabled={!row.editable} maxLength={500} value={row.note || ''}
              onChange={e => change(new Set([rowKey(row)]), { note: e.target.value })} />
          </li>
        ))}</ul>}
      </fieldset>}
    </section>
  );
}
