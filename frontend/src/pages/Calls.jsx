import { useEffect, useRef, useState } from 'react';
import { PhoneCall, TriangleAlert } from 'lucide-react';
import Badge from '../components/Badge';
import Button from '../components/Button';
import DataTable from '../components/DataTable';
import EmptyState from '../components/EmptyState';
import Input from '../components/Input';
import Modal from '../components/Modal';
import Segments from '../components/Segments';
import api from '../services/api';
import { formatDay, today } from '../services/calendarLayout';
import { dueOf, dues, ends, firstPlan, nobody, relations, resultOf, results } from '../services/calls';
import { dayOf, timeOf } from '../services/lessonWeek';
import { reasonOf } from '../services/schoolLanguage';

const timeout = 15000;
const long = day => formatDay(day, { day: 'numeric', month: 'long', year: 'numeric' });
const moment = value => `${long(dayOf(value))} ${timeOf(value)}`;
const choice = 'flex min-w-0 cursor-pointer items-start gap-3 rounded-control border border-line p-3';
const tick = 'focus-ring mt-0.5 size-4 shrink-0 accent-accent';
const problemOf = (err, text) => err.response?.status < 500 ? reasonOf(err, text) : 'Sonuç alınamadı. Pencereyi kapatıp son kaydı kontrol edin.';
const Phone = ({ value }) => <a className="focus-ring whitespace-nowrap tabular-nums text-accent-text underline" href={'tel:' + value.replace(/[^+\d]/g, '')}>{value}</a>;

// Devamsızlığı tekrarlanan öğrencilerin velileri. Müdür herkesi, rehberlikçi ve koç kendi öğrencilerini görür.
export default function Calls({ manager }) {
  const [closed, setClosed] = useState(false);
  const [data, setData] = useState(null); // { closed, rows }
  const [version, setVersion] = useState(0);
  const [open, setOpen] = useState(null);
  const [failed, setFailed] = useState(false);
  const [message, setMessage] = useState('');
  const title = useRef(null);
  const reload = () => setVersion(count => count + 1);

  useEffect(() => {
    const controller = new AbortController();
    setFailed(false);
    api.get('/calls/', { params: { closed }, signal: controller.signal }).then(({ data: rows }) => setData({ closed, rows }))
      .catch(() => { if (!controller.signal.aborted) setFailed(true); });
    return () => controller.abort();
  }, [closed, version]);

  const rows = data?.closed === closed ? data.rows : null;
  const now = today();
  const who = row => row.assignee?.name || nobody;
  const contactsOf = row => row.contacts.length ? row.contacts.map((item, index) => <span key={index} className="block">{item.name}{item.relation && ` (${relations[item.relation]})`} {item.phone ? <Phone value={item.phone} /> : <span className="text-ink-muted">telefon yok</span>}</span>)
    : <span className="text-ink-muted">Bağlı veli yok</span>;
  const columns = [
    { key: 'student', label: 'Öğrenci', value: row => row.student, render: row => <>{row.student}{row.class_branch && <span className="block font-normal text-ink-muted">{row.class_branch}</span>}</> },
    closed ? { key: 'closed', label: 'Kapandı', className: 'tabular-nums', value: row => -Date.parse(row.closed_at), render: row => <>{moment(row.closed_at)}<span className="block text-ink-muted">{ends[row.state]}</span></> }
      : { key: 'due', label: 'Aranacağı gün', className: 'tabular-nums', value: row => row.due_on, render: row => <>{long(row.due_on)}{' '}
        {dueOf(row, now) !== dues[2] && <Badge tone={dueOf(row, now) === dues[0] ? 'bad' : 'warn'}>{dueOf(row, now)}</Badge>}</> },
    { key: 'events', label: 'Yok kaydı', className: 'tabular-nums', value: row => row.events.length },
    { key: 'contacts', label: 'Veli', value: row => row.contacts[0]?.name ?? null, render: contactsOf },
    { key: 'who', label: 'Sorumlu', value: who },
    { key: 'last', label: 'Son arama', value: row => row.notes.length ? -Date.parse(row.notes[0].created_at) : null,
      render: row => row.notes.length ? <>{results[row.notes[0].result]}<span className="block tabular-nums text-ink-muted">{moment(row.notes[0].created_at)}</span></> : 'Aranmadı' },
    { key: 'actions', label: 'İşlemler', render: row => <Button aria-label={`${closed ? 'Kayıtları aç' : 'Sonucu yaz'} · ${row.student}`} onClick={() => { setMessage(''); setOpen(row.id); }}>{closed ? 'Kayıtları aç' : 'Sonucu yaz'}</Button> },
  ];
  const filters = closed ? [{ key: 'state', label: 'Nasıl kapandı', value: row => ends[row.state], options: Object.values(ends) }]
    : [{ key: 'due', label: 'Aranacağı gün', value: row => dueOf(row, now), options: dues }, { key: 'who', label: 'Sorumlu', value: who }];
  const chosen = open && rows?.find(row => row.id === open);

  return <section className="space-y-6 text-ink">
    <h1 ref={title} tabIndex={-1} className="focus-ring text-title">Veli Aramaları</h1>
    <p className="max-w-prose text-sm text-ink-muted">Yok kaydı, kurumun belirlediği sınıra ulaşan öğrencinin velisi bu listeye kendiliğinden eklenir. Yoklama düzeltilirse liste de düzelir.</p>
    <Segments label="Aramalar" value={closed} options={[[false, 'Aranacaklar'], [true, 'Kapananlar']]} onChange={next => { setClosed(next); setMessage(''); }} />
    <p role="status" className="text-sm font-medium text-emerald-700 empty:hidden in-[.scheme-dark]:text-emerald-300">{message}</p>
    {failed && (rows ? <p role="alert" className="text-sm font-medium text-danger">Liste yenilenemedi. Sayfayı yenileyin.</p>
      : <EmptyState role="alert" icon={TriangleAlert} title="Aramalar alınamadı" action={<Button onClick={reload}>Tekrar dene</Button>}>Bağlantınızı kontrol edin.</EmptyState>)}
    {(rows || !failed) && <DataTable key={String(closed)} label={closed ? 'Kapanan aramalar' : 'Aranacak veliler'} loading={!rows} rows={rows || []} sortBy={closed ? 'closed' : 'due'} columns={columns} filters={filters}
      searchLabel="Öğrenci veya veli ara" searchText={row => [row.student, row.class_branch, ...row.contacts.flatMap(item => [item.name, item.phone])].filter(Boolean).join(' ')}
      emptyText={closed ? 'Henüz tamamlanan arama yok.' : 'Şu anda aranması gereken veli yok.'} />}
    {chosen && <Call key={chosen.id} task={chosen} manager={manager} contacts={contactsOf(chosen)} onClose={() => setOpen(null)} onChange={reload} onSaved={text => {
      setOpen(null);
      setMessage(text);
      reload();
      title.current?.focus();
    }} />}
  </section>;
}

function Call({ task, manager, contacts, onClose, onChange, onSaved }) {
  const now = today();
  const [form, setForm] = useState({ result: '', text: '', again: false, day: '' });
  const [who, setWho] = useState(task.assignee?.id || '');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const [news, setNews] = useState('');
  const problem = useRef(null);
  useEffect(() => { if (error) problem.current.focus(); }, [error]);
  const url = '/calls/' + task.id;
  const change = values => {
    setForm({ ...form, ...values });
    setError('');
  };
  const gone = task.assignee && !task.staff.some(person => person.id === task.assignee.id);

  async function save(event) {
    event.preventDefault();
    if (busy) return;
    const { body, error: missing } = resultOf(form, now);
    setError(missing || '');
    if (!body) return;
    setBusy(true);
    try {
      await api.post(url + '/results', body, { timeout });
      onSaved(body.next_on ? `Sonuç kaydedildi. ${task.student} için sıradaki arama ${long(body.next_on)}.` : `${task.student} için arama tamamlandı.`);
    } catch (err) {
      setError(problemOf(err, 'Sonuç kaydedilemedi. Alanları kontrol edin.'));
      setBusy(false);
    }
  }

  async function give(event) {
    const next = event.target.value;
    setBusy(true);
    setError('');
    setNews('');
    try {
      await api.put(url + '/assignee', { staff_id: next || null }, { timeout });
      setWho(next);
      setNews(next ? 'Sorumlu kaydedildi.' : 'Sorumlu kaldırıldı.');
      onChange();
    } catch (err) {
      setError(problemOf(err, 'Sorumlu kaydedilemedi.'));
    } finally {
      setBusy(false);
    }
  }

  return <Modal wide title={`Veli araması · ${task.student}`} locked={busy} onClose={onClose}>
    <div className="space-y-5 text-sm">
      <div className="grid gap-4 sm:grid-cols-2">
        <section aria-label="Aranacak veli"><h3 className="font-semibold">Aranacak veli</h3>{contacts}</section>
        {task.state === 'open' ? manager ? <Input label="Sorumlu" value={who} disabled={busy} onChange={give} help="Seçtiğiniz kişiye bildirim gider.">
          <option value="">{nobody}</option>{gone && <option value={task.assignee.id}>{task.assignee.name}</option>}{task.staff.map(person => <option key={person.id} value={person.id}>{person.name}</option>)}</Input>
          : <p><span className="font-semibold">Sorumlu</span><span className="block">{task.assignee?.name || nobody}</span></p>
          : <p><span className="font-semibold">{ends[task.state]}</span><span className="block tabular-nums">{moment(task.closed_at)}</span></p>}
      </div>
      {news && <p role="status" className="font-medium">{news}</p>}
      <details open={task.events.length <= 5}><summary className="focus-ring w-fit cursor-pointer rounded-control font-semibold">Yok kayıtları ({task.events.length})</summary>
        <ul className="mt-1 divide-y divide-line">{task.events.map(item => <li key={item.kind + item.start + item.subject} className="flex flex-wrap justify-between gap-x-4 py-1.5">
          <span className="min-w-0 wrap-anywhere">{item.subject} {item.kind === 'lesson' ? 'dersi' : 'etüdü'}</span><span className="tabular-nums text-ink-muted">{moment(item.start)}</span></li>)}</ul></details>
      {task.notes.length > 0 && <section aria-label="Önceki aramalar"><h3 className="font-semibold">Önceki aramalar</h3>
        <ul className="divide-y divide-line">{task.notes.map(item => <li key={item.created_at} className="py-2 wrap-anywhere">
          <p><strong className="font-medium">{results[item.result]}</strong> <span className="tabular-nums text-ink-muted">{moment(item.created_at)} · {item.actor}</span></p>
          {item.text && <p>{item.text}</p>}{item.next_on && <p className="text-ink-muted">Sıradaki arama: {long(item.next_on)}</p>}</li>)}</ul></section>}
      {task.state === 'open' && <form onSubmit={save} noValidate aria-label="Aramanın sonucu" className="space-y-4 border-t border-line pt-4">
        <fieldset disabled={busy} className="min-w-0 space-y-4">
          <legend className="sr-only">Aramanın sonucu</legend>
          <div role="radiogroup" aria-label="Sonuç" className="grid gap-2 sm:grid-cols-2">{Object.entries(results).map(([key, name]) => <label key={key} className={choice}>
            <input type="radio" name="result" value={key} checked={form.result === key} className={tick} onChange={() => change({ result: key, ...firstPlan(key, now) })} />{name}</label>)}</div>
          <Input label="Ne konuşuldu?" rows={3} maxLength={900} value={form.text} onChange={event => change({ text: event.target.value })}
            help={form.result === 'missed' && form.again ? 'Ulaşılamadıysa boş bırakabilirsiniz.' : undefined} />
          <label className={choice}><input type="checkbox" checked={form.again} className={tick} onChange={event => change({ again: event.target.checked })} />Veli yeniden aranacak</label>
          {form.again && <Input label="Sıradaki arama günü" type="date" required min={now} value={form.day} onChange={event => change({ day: event.target.value })} className="sm:max-w-60" />}
        </fieldset>
        {error && <p ref={problem} tabIndex={-1} role="alert" className="focus-ring font-medium text-danger">{error}</p>}
        <div className="flex flex-wrap justify-end gap-2">
          <Button aria-disabled={busy} onClick={() => { if (!busy) onClose(); }}>Kapat</Button>
          <Button type="submit" variant="primary" icon={PhoneCall} aria-disabled={busy}>{busy ? 'Kaydediliyor…' : form.again ? 'Kaydet ve ileri tarihe al' : 'Kaydet ve tamamla'}</Button>
        </div>
      </form>}
    </div>
  </Modal>;
}
