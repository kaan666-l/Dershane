import { useEffect, useRef, useState } from 'react';
import { CalendarPlus, ClipboardCheck, TriangleAlert } from 'lucide-react';
import Badge from '../components/Badge';
import Button from '../components/Button';
import EmptyState from '../components/EmptyState';
import Input from '../components/Input';
import Modal from '../components/Modal';
import Skeleton from '../components/Skeleton';
import api from '../services/api';
import { addDays, formatDay, today } from '../services/calendarLayout';
import { splitTopic } from '../services/examAnalysis';
import { dayOf } from '../services/lessonWeek';
import { reasonOf } from '../services/schoolLanguage';
import { approvalOf, changeOf, noSuggestion } from '../services/studyPlan';
import { panel } from './examParts';

const timeout = 15000;
const kinds = { study: 'Etüt', homework: 'Ödev' };
const advice = { study: 'Boşlar ağırlıkta, önce konu anlatımı uygun.', homework: 'Yanlışlar ağırlıkta, soru çözümü uygun.' };
const homeworks = { PENDING: 'Ödev bekliyor', COMPLETED: 'Ödev yapıldı', MISSING: 'Ödev yapılmadı' };
const ends = { done: 'Tamamlandı', dropped: 'Vazgeçildi' };
const problemOf = (err, text) => err.response?.status < 500 ? reasonOf(err, text) : 'Sonuç alınamadı. Sayfayı yenileyip son durumu kontrol edin.';

const Topic = ({ topic }) => {
  const { lesson, name } = splitTopic(topic);
  return <><span className="block text-xs text-ink-muted">{lesson}</span><strong className="font-medium">{name}</strong></>;
};

function Change({ plan }) {
  const { tone, label, text } = changeOf(plan);
  return <><Badge tone={tone}>{label}</Badge>{text && <p className="tabular-nums">{text}</p>}</>;
}

/*
 * Tekrar eden konu açıklarından çıkan öneriler ve onaylanan çalışmalar. Önerileri yalnız personel (staff) görür.
 * onPlan personelin, onStudy öğrencinin etüt ekranını bu konuyla açar.
 */
export default function StudyPlan({ studentId, staff, onPlan, onStudy }) {
  const [data, setData] = useState(null);
  const [failed, setFailed] = useState(false);
  const [version, setVersion] = useState(0);
  const [open, setOpen] = useState(null); // Onaylanan öneri.
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const [message, setMessage] = useState('');
  const heading = useRef(null);
  const url = `/guidance/exams/${studentId}/plan`;
  useEffect(() => {
    const controller = new AbortController();
    setFailed(false);
    api.get(url, { signal: controller.signal }).then(({ data: found }) => { if (!controller.signal.aborted) setData(found); })
      .catch(() => { if (!controller.signal.aborted) setFailed(true); });
    return () => controller.abort();
  }, [url, version]);

  function saved(text) {
    setOpen(null);
    setMessage(text);
    setVersion(count => count + 1);
    // Pencere kapandıktan sonra odaklanır. Açan düğme listeden kalkabilir.
    setTimeout(() => heading.current?.focus());
  }

  async function end(plan, outcome) {
    if (busy) return;
    setBusy(true);
    setError('');
    setMessage('');
    try {
      await api.post(`/guidance/exams/plans/${plan.id}/close`, { outcome }, { timeout });
      saved(outcome === 'done' ? 'Çalışma tamamlandı olarak kapatıldı.'
        : 'Çalışmadan vazgeçildi.' + (plan.kind === 'homework' ? ' Verilen ödev, ödev listesinde kalır.' : ''));
    } catch (err) {
      setError(problemOf(err, 'Çalışma kapatılamadı. Sayfayı yenileyin.'));
    } finally {
      setBusy(false);
    }
  }

  const name = staff ? 'Çalışma planı' : 'Onaylanan çalışmalar';
  const title = <h2 ref={heading} tabIndex={-1} className="focus-ring font-semibold">{name}</h2>;
  if (failed) return <section aria-label={name} className={panel + ' space-y-3'}>{title}<EmptyState role="alert" icon={TriangleAlert} title="Çalışma planı alınamadı"
    action={<Button onClick={() => setVersion(count => count + 1)}>Tekrar dene</Button>}>Bağlantınızı kontrol edip tekrar deneyin.</EmptyState></section>;
  if (!data) return <section aria-label={name} className={panel} aria-busy="true">{title}<p role="status" className="sr-only">Çalışma planı yükleniyor…</p><Skeleton className="mt-3 h-16" /></section>;
  if (!staff && !data.plans.length) return null;
  return <section aria-label={name} className={panel + ' space-y-4 text-sm'}>
    {title}
    <p role="status" className="font-medium text-emerald-700 empty:hidden in-[.scheme-dark]:text-emerald-300">{message}</p>
    {error && <p role="alert" className="font-medium text-danger">{error}</p>}
    {staff && <div className="print:hidden"><h3 className="font-medium">Öneriler</h3>
      <p className="max-w-prose text-ink-muted">En yeni beş kurum denemesinin en az ikisinde ve sorulduğu son denemede yanlış ya da boş bırakılan konular. Onaylanmadan öğrenci ve veli görmez.</p>
      {!data.suggestions.length ? <p className="mt-2">{noSuggestion(data.compared)}</p> : <ul className="divide-y divide-line">{data.suggestions.map(row => <li key={row.topic} className="flex flex-wrap items-center justify-between gap-3 py-3">
        <div className="min-w-0 flex-1 basis-60 wrap-anywhere"><Topic topic={row.topic} />
          <p className="tabular-nums text-ink-muted">Sorulduğu {row.exams} denemenin {row.missed} tanesinde kayıp: {row.wrong} yanlış, {row.blank} boş, {row.questions} soru</p><p>{advice[row.kind]}</p></div>
        {data.manage && <Button icon={ClipboardCheck} aria-label={`İncele ve onayla · ${row.topic}`} onClick={() => { setMessage(''); setError(''); setOpen(row); }}>İncele ve onayla</Button>}</li>)}</ul>}</div>}
    <div>{staff && <h3 className="font-medium">Onaylanan çalışmalar</h3>}
      {!data.plans.length ? <p className="mt-2">Henüz onaylanan çalışma yok.</p> : <ul className="divide-y divide-line">{data.plans.map(plan => <li key={plan.id} className="flex flex-wrap items-start justify-between gap-3 py-3">
        <div className="min-w-0 flex-1 basis-60 space-y-1 wrap-anywhere"><Topic topic={plan.topic} />
          <p className="text-ink-muted">{kinds[plan.kind]} · {plan.actor}, <span className="tabular-nums">{formatDay(dayOf(plan.created_at))}</span>
            {plan.homework && ` · ${homeworks[plan.homework]}`}{plan.outcome && ` · ${ends[plan.outcome]}`}</p>
          {plan.note && <p>{plan.note}</p>}
          {plan.outcome !== 'dropped' && <Change plan={plan} />}</div>
        {!plan.closed_at && <div className="flex flex-wrap gap-2 print:hidden">
          {plan.kind === 'study' && onPlan && <Button icon={CalendarPlus} aria-label={`Etüt planla · ${plan.topic}`} onClick={() => onPlan(plan.topic)}>Etüt planla</Button>}
          {plan.kind === 'study' && onStudy && <Button icon={CalendarPlus} aria-label={`Etüt iste · ${plan.topic}`} onClick={() => onStudy(plan.topic)}>Etüt iste</Button>}
          {data.manage && <><Button disabled={busy} aria-label={`Tamamlandı · ${plan.topic}`} onClick={() => end(plan, 'done')}>Tamamlandı</Button>
            <Button disabled={busy} aria-label={`Vazgeç · ${plan.topic}`} onClick={() => end(plan, 'dropped')}>Vazgeç</Button></>}</div>}
      </li>)}</ul>}</div>
    {open && <Approve url={url} row={open} onClose={() => setOpen(null)} onSaved={saved} />}
  </section>;
}

function Approve({ url, row, onClose, onSaved }) {
  const now = today();
  const [form, setForm] = useState({ kind: row.kind, note: '', due: addDays(now, 7) });
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const problem = useRef(null);
  useEffect(() => { if (error) problem.current.focus(); }, [error]);
  const change = values => {
    setForm({ ...form, ...values });
    setError('');
  };

  async function save(event) {
    event.preventDefault();
    if (busy) return;
    const { body, error: missing } = approvalOf(form, row.topic, now);
    setError(missing || '');
    if (!body) return;
    setBusy(true);
    try {
      await api.post(url, body, { timeout });
      onSaved(body.kind === 'study' ? 'Etüt önerisi öğrenciye iletildi.' : 'Ödev öğrenciye verildi.');
    } catch (err) {
      setError(problemOf(err, 'Çalışma onaylanamadı. Alanları kontrol edin.'));
      setBusy(false);
    }
  }

  const homework = form.kind === 'homework';
  return <Modal title="Çalışmayı onayla" locked={busy} onClose={onClose}>
    <form onSubmit={save} noValidate className="space-y-4 text-sm">
      <div className="wrap-anywhere"><Topic topic={row.topic} /><p className="tabular-nums text-ink-muted">{row.wrong} yanlış, {row.blank} boş, {row.questions} soru. {advice[row.kind]}</p></div>
      <fieldset disabled={busy} className="min-w-0 space-y-4"><legend className="sr-only">Çalışma</legend>
        <div role="radiogroup" aria-label="Çalışma türü" className="grid gap-2 sm:grid-cols-2">{Object.entries(kinds).map(([key, name]) => <label key={key}
          className="flex min-w-0 cursor-pointer items-start gap-3 rounded-control border border-line p-3">
          <input type="radio" name="kind" value={key} checked={form.kind === key} className="focus-ring mt-0.5 size-4 shrink-0 accent-accent" onChange={() => change({ kind: key })} />
          <span>{name}{row.kind === key && <span className="text-ink-muted"> · önerilen</span>}</span></label>)}</div>
        <Input label={homework ? 'Ödevde ne yapılacak?' : 'Öğrenciye not (isteğe bağlı)'} rows={3} maxLength={500} required={homework} value={form.note}
          onChange={event => change({ note: event.target.value })} help="Öğrenci ve velisi bu yazıyı görür." />
        {homework && <Input label="Ödevin son günü" type="date" required min={now} value={form.due} onChange={event => change({ due: event.target.value })} className="sm:max-w-60" />}
      </fieldset>
      {error && <p ref={problem} tabIndex={-1} role="alert" className="focus-ring font-medium text-danger">{error}</p>}
      <div className="flex flex-wrap justify-end gap-2"><Button aria-disabled={busy} onClick={() => { if (!busy) onClose(); }}>Kapat</Button>
        <Button type="submit" variant="primary" aria-disabled={busy}>{busy ? 'Kaydediliyor…' : homework ? 'Onayla ve ödev ver' : 'Onayla ve öğrenciye ilet'}</Button></div>
    </form>
  </Modal>;
}
