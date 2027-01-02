import { useEffect, useRef, useState } from 'react';
import { TriangleAlert, UserPlus } from 'lucide-react';
import Badge from '../components/Badge';
import Button from '../components/Button';
import ConfirmDialog from '../components/ConfirmDialog';
import DataTable from '../components/DataTable';
import EmptyState from '../components/EmptyState';
import Input from '../components/Input';
import Modal from '../components/Modal';
import Segments from '../components/Segments';
import Skeleton from '../components/Skeleton';
import api from '../services/api';
import { stamp, today } from '../services/calendarLayout';
import { doings, dueOf, dues, dueToday, isOpen, permissionText, plans, sources, stages, ways } from '../services/candidates';
import { reasonOf } from '../services/schoolLanguage';

const timeout = 10000;
const zone = { timeZone: 'Europe/Istanbul' };
const money = new Intl.NumberFormat('tr-TR', { style: 'currency', currency: 'TRY' });
const moment = value => new Date(value).toLocaleString('tr-TR', { ...zone, day: 'numeric', month: 'long', year: 'numeric', hour: '2-digit', minute: '2-digit' });
const dated = value => new Date(value + 'T12:00').toLocaleDateString('tr-TR', { dateStyle: 'medium' });
const relations = { anne: 'Anne', baba: 'Baba', vasi: 'Vasi', diger: 'Diğer' };
const tones = { new: 'accent', meeting: 'accent', scholarship: 'accent', offer: 'warn', won: 'good', lost: 'plain' };
const choice = 'flex min-w-0 cursor-pointer items-start gap-3 rounded-control border border-line p-3';
const tick = 'focus-ring mt-0.5 size-4 shrink-0 accent-accent';
const nameOf = row => `${row.first_name} ${row.last_name}`;
const contactOf = row => row.contact_first ? `${row.contact_first} ${row.contact_last}` : '';
const unsure = 'Sonuç alınamadı. Pencereyi kapatıp yeniden açın ve son kaydı kontrol edin.';
const problemOf = (err, text) => err.response?.status < 500 ? reasonOf(err, text) : unsure;
const Phone = ({ value }) => <a className="focus-ring whitespace-nowrap tabular-nums text-accent-text underline" href={'tel:' + value.replace(/[^+\d]/g, '')}>{value}</a>;
const Options = ({ of, empty }) => <>{empty && <option value="">{empty}</option>}{Object.entries(of).map(([key, name]) => <option key={key} value={key}>{name}</option>)}</>;

// Müdür: kayıt için başvuranlar, görüşmeleri ve kesin kayıt.
export default function Candidates({ rooms, onRegistered, onOpenStudent }) {
  const [rows, setRows] = useState(null);
  const [version, setVersion] = useState(0);
  const [open, setOpen] = useState(null); // 'new' veya adayın kimliği
  const [clearing, setClearing] = useState(false);
  const [error, setError] = useState('');
  const [message, setMessage] = useState('');
  const title = useRef(null);
  const reload = () => setVersion(n => n + 1);

  useEffect(() => {
    const controller = new AbortController();
    api.get('/candidates/', { signal: controller.signal }).then(({ data }) => { if (!controller.signal.aborted) { setRows(data); setError(''); } })
      .catch(() => { if (!controller.signal.aborted) setError('Aday listesi alınamadı.'); });
    return () => controller.abort();
  }, [version]);

  function finish(text) {
    setOpen(null);
    setMessage(text);
    reload();
    title.current?.focus();
  }

  const now = today();
  const due = dueToday(rows || [], now);
  const expired = (rows || []).filter(row => row.expired);
  const columns = [
    { key: 'name', label: 'Aday', value: nameOf, render: row => <>{nameOf(row)}{row.level && <span className="block font-normal text-ink-muted">{row.level}</span>}</> },
    { key: 'contact', label: 'Veli', value: row => contactOf(row) || null, render: row => <>{contactOf(row) || '—'}{row.phone && <span className="block"><Phone value={row.phone} /></span>}</> },
    { key: 'state', label: 'Aşama', value: row => Object.keys(stages).indexOf(row.state), render: row => <Badge tone={tones[row.state]}>{stages[row.state]}</Badge> },
    { key: 'next', label: 'Sıradaki iş', className: 'tabular-nums', value: row => row.next_at ? Date.parse(row.next_at) : null,
      render: row => row.next_at ? <>{plans[row.next_kind]}<span className={'block ' + (dueOf(row, now) === dues[0] ? 'font-medium text-danger' : 'text-ink-muted')}>{moment(row.next_at)}</span></>
        : isOpen(row) ? <span className="text-ink-muted">Planlanmadı</span> : '—' },
    { key: 'source', label: 'Nereden geldi', value: row => sources[row.source] },
    { key: 'actions', label: 'İşlemler', render: row => <Button aria-label={'Dosyayı aç · ' + nameOf(row)} onClick={() => setOpen(row.id)}>Dosyayı aç</Button> },
  ];
  const filters = [
    { key: 'state', label: 'Aşama', value: row => stages[row.state], options: Object.values(stages) },
    { key: 'due', label: 'Sıradaki iş', value: row => dueOf(row, now), options: dues },
    { key: 'source', label: 'Nereden geldi', value: row => sources[row.source], options: Object.values(sources) },
  ];

  return <section className="space-y-6 text-ink">
    <div className="flex flex-wrap items-center justify-between gap-3">
      <h1 ref={title} tabIndex={-1} className="focus-ring text-title">Aday Öğrenciler</h1>
      <Button variant="primary" icon={UserPlus} onClick={() => { setMessage(''); setOpen('new'); }}>Aday ekle</Button>
    </div>
    <p role="status" className="text-sm font-medium text-emerald-700 empty:hidden in-[.scheme-dark]:text-emerald-300">{message}</p>
    {error && (rows ? <p role="alert" className="text-sm font-medium text-danger">{error} Sayfayı yenileyin.</p>
      : <EmptyState role="alert" icon={TriangleAlert} title="Aday listesi alınamadı" action={<Button onClick={reload}>Tekrar dene</Button>}>Bağlantınızı kontrol edin.</EmptyState>)}

    {due.length > 0 && <section aria-labelledby="due-today" className="rounded-panel border border-line bg-surface p-4 sm:p-6">
      <h2 id="due-today" className="font-semibold">Bugün yapılacaklar <Badge tone="warn">{due.length}</Badge></h2>
      <ul className="mt-2 divide-y divide-line text-sm">{due.map(row => <li key={row.id} className="flex flex-wrap items-center justify-between gap-x-4 gap-y-2 py-3">
        <span className="min-w-0 wrap-anywhere"><strong className="font-semibold">{plans[row.next_kind]} · {nameOf(row)}</strong>{' '}
          {dueOf(row, now) === dues[0] && <Badge tone="bad">Gecikti</Badge>}
          <span className="block tabular-nums text-ink-muted">{moment(row.next_at)}{contactOf(row) && ' · ' + contactOf(row)}{row.phone && <> · <Phone value={row.phone} /></>}</span></span>
        <Button aria-label={'Sonucu yaz · ' + nameOf(row)} onClick={() => setOpen(row.id)}>Sonucu yaz</Button>
      </li>)}</ul>
    </section>}

    {expired.length > 0 && <div className="flex flex-wrap items-center justify-between gap-3 rounded-panel border border-line bg-surface p-4 text-sm">
      <p className="min-w-0 flex-1 basis-72">Kayıt olmayan {expired.length} adayın, veri envanterinde belirlediğiniz saklama süresi doldu.</p>
      <Button onClick={() => setClearing(true)}>Süresi dolanları sil</Button>
    </div>}
    {clearing && <Erase count={expired.length} onClose={() => { setClearing(false); reload(); }} onDone={setMessage} />}

    {(rows || !error) && <DataTable label="Aday öğrenciler" loading={!rows} rows={rows || []} columns={columns} filters={filters} searchLabel="Aday veya veli ara"
      searchHelp="Ad, telefon veya okul yazın." searchText={row => [nameOf(row), contactOf(row), row.phone, row.email, row.school, row.level].filter(Boolean).join(' ')}
      emptyText="Kayıt için arayan veya gelen kişileri buraya ekleyin." />}

    {open === 'new' && <NewCandidate onClose={() => setOpen(null)} onSaved={id => { setMessage('Aday eklendi.'); reload(); setOpen(id); }} />}
    {open && open !== 'new' && <File key={open} id={open} rooms={rooms} onChange={reload} onClose={() => setOpen(null)} onErased={() => finish('Aday silindi.')}
      onRegistered={() => { onRegistered(); finish('Kesin kayıt yapıldı. Giriş için öğrenciye Öğrenciler, veliye Öğretmenler sayfasından giriş kodu verin.'); }}
      onOpenStudent={onOpenStudent} />}
  </section>;
}

function Erase({ count, onClose, onDone }) {
  const removed = useRef(0);
  return <ConfirmDialog title="Süresi dolan adayları sil" confirmLabel="Kalıcı olarak sil" onClose={onClose} onDone={() => onDone(`${removed.current} aday silindi.`)}
    onConfirm={async () => {
      try {
        removed.current = (await api.delete('/candidates/expired', { timeout })).data.removed;
      } catch (err) {
        return problemOf(err, 'Adaylar silinemedi.');
      }
    }}>{`${count} adayın bilgileri ve görüşme notları kalıcı olarak silinir. Geri alınamaz.`}</ConfirmDialog>;
}

const clean = form => Object.fromEntries([...form].map(([key, value]) => [key, value.trim() || null]));

function problemIn(values) {
  if (!values.first_name || !values.last_name) return 'Öğrencinin adını ve soyadını yazın.';
  if (!values.phone && !values.email) return 'Telefon veya e-posta yazın.';
  if (values.phone && !/^\+?[0-9][0-9 ()-]{6,}$/.test(values.phone)) return 'Telefonu rakamlarla yazın, örneğin 0555 000 00 00.';
  if (values.email && !/^\S+@\S+\.\S+$/.test(values.email)) return 'E-posta adresini kontrol edin.';
  return Boolean(values.contact_first) === Boolean(values.contact_last) ? '' : 'Velinin adını ve soyadını birlikte yazın.';
}

function Fields({ of = {} }) {
  return <div className="grid gap-4 sm:grid-cols-2">
    <Input label="Öğrencinin adı" name="first_name" required maxLength={100} defaultValue={of.first_name || ''} />
    <Input label="Öğrencinin soyadı" name="last_name" required maxLength={100} defaultValue={of.last_name || ''} />
    <Input label="Sınıf düzeyi" name="level" maxLength={20} placeholder="8. sınıf" defaultValue={of.level || ''} />
    <Input label="Okulu" name="school" maxLength={120} defaultValue={of.school || ''} />
    <Input label="Velinin adı" name="contact_first" maxLength={100} defaultValue={of.contact_first || ''} />
    <Input label="Velinin soyadı" name="contact_last" maxLength={100} defaultValue={of.contact_last || ''} />
    <Input label="Yakınlığı" name="relation" defaultValue={of.relation || ''}><Options of={relations} empty="Belirtilmedi" /></Input>
    <Input label="Telefon" name="phone" type="tel" maxLength={25} defaultValue={of.phone || ''} />
    <Input label="E-posta" name="email" type="email" maxLength={255} help="Kesin kayıtta veli hesabı bu adresle açılır." defaultValue={of.email || ''} />
    <Input label="Nereden geldi" name="source" required defaultValue={of.source || 'phone'}><Options of={sources} /></Input>
  </div>;
}

const Problem = ({ text }) => {
  const line = useRef(null);
  useEffect(() => { if (text) line.current.focus(); }, [text]);
  return text && <p ref={line} tabIndex={-1} role="alert" className="focus-ring text-sm font-medium text-danger">{text}</p>;
};

function NewCandidate({ onClose, onSaved }) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const [known, setKnown] = useState(false);

  async function save(event) {
    event.preventDefault();
    if (busy) return;
    const { separate, ...values } = clean(new FormData(event.currentTarget));
    const wrong = problemIn(values);
    setError(wrong);
    if (wrong) return;
    setBusy(true);
    try {
      const { data } = await api.post('/candidates/', { ...values, separate: Boolean(separate) }, { timeout });
      onSaved(data.id);
    } catch (err) {
      setKnown(err.response?.status === 409);
      setError(err.response?.status < 500 ? reasonOf(err, 'Aday eklenemedi. Alanları kontrol edin.') : 'Sonuç alınamadı. Yeniden deneyin, aynı adlı aday ikinci kez eklenmeden önce sorulur.');
      setBusy(false);
    }
  }

  return <Modal wide title="Aday ekle" locked={busy} onClose={onClose}>
    <form onSubmit={save} noValidate aria-label="Aday ekle" className="space-y-4">
      <fieldset disabled={busy} className="min-w-0 space-y-4">
        <Fields />
        <Problem text={error} />
        {known && <label className={choice + ' text-sm'}><input type="checkbox" name="separate" className={tick} /><span>Aynı adlı başka bir kişi, yine de ekle</span></label>}
      </fieldset>
      <div className="flex flex-wrap justify-end gap-2">
        <Button aria-disabled={busy} onClick={() => { if (!busy) onClose(); }}>Vazgeç</Button>
        <Button type="submit" variant="primary" aria-disabled={busy}>{busy ? 'Kaydediliyor…' : 'Adayı ekle'}</Button>
      </div>
    </form>
  </Modal>;
}

function File({ id, rooms, onChange, onClose, onErased, onRegistered, onOpenStudent }) {
  const [file, setFile] = useState(null);
  const [version, setVersion] = useState(0);
  const [view, setView] = useState('talks');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const [message, setMessage] = useState('');
  const [closing, setClosing] = useState(null); // 'lost' veya 'erase'
  const url = '/candidates/' + id;
  useEffect(() => {
    const controller = new AbortController();
    api.get(url, { signal: controller.signal }).then(({ data }) => { if (!controller.signal.aborted) setFile(data); })
      .catch(err => { if (!controller.signal.aborted) setError(reasonOf(err, 'Aday dosyası alınamadı.')); });
    return () => controller.abort();
  }, [url, version]);

  // Başarılıysa true döner. Yanıt dosyanın son halidir.
  async function send(request, done) {
    if (busy) return false;
    setBusy(true);
    setError('');
    setMessage('');
    try {
      const { data } = await request();
      setFile(data);
      setMessage(done);
      onChange();
      return true;
    } catch (err) {
      setError(problemOf(err, 'Kaydedilemedi. Alanları kontrol edin.'));
      return false;
    } finally {
      setBusy(false);
    }
  }

  const show = next => { setView(next); setError(''); setMessage(''); };
  if (!file) return <Modal wide title="Aday dosyası" onClose={onClose}>
    {error ? <div className="space-y-3"><Problem text={error} /><Button onClick={() => { setError(''); setVersion(n => n + 1); }}>Tekrar dene</Button></div> : <Skeleton className="h-64" />}</Modal>;
  const active = isOpen(file);
  const views = [['talks', 'Görüşmeler'], ['details', 'Bilgiler'], ['permission', 'Tanıtım izni'], ...(active ? [['enrol', 'Kesin kayıt']] : [])];
  const shown = views.some(([key]) => key === view) ? view : 'talks';

  return <>{closing === 'erase' && <ConfirmDialog title="Adayı sil" confirmLabel="Kalıcı olarak sil" onClose={() => setClosing(null)} onDone={onErased} onConfirm={async () => {
      try {
        await api.delete(url, { timeout });
      } catch (err) {
        return problemOf(err, 'Aday silinemedi.');
      }
    }}>{`${nameOf(file)} ile ilgili bütün bilgiler ve görüşme notları kalıcı olarak silinir. Geri alınamaz.`}</ConfirmDialog>}
  <Modal wide title={nameOf(file)} locked={busy} onClose={onClose}>
    <div className="space-y-5 text-sm">
      <div className="space-y-2">
        <p className="flex flex-wrap items-center gap-2"><Badge tone={tones[file.state]}>{stages[file.state]}</Badge>
          <span className="text-ink-muted wrap-anywhere">{[file.level, file.school, sources[file.source]].filter(Boolean).join(' · ')}</span></p>
        <p className="wrap-anywhere">{contactOf(file)}{file.relation && ` (${relations[file.relation]})`}{contactOf(file) && (file.phone || file.email) && ' · '}
          {file.phone && <Phone value={file.phone} />}{file.phone && file.email && ' · '}{file.email}</p>
        {file.next_at && <p className="tabular-nums">Sıradaki iş: <strong>{plans[file.next_kind]}, {moment(file.next_at)}</strong></p>}
        {file.offer_amount && <p className="tabular-nums">Teklif: <strong>{money.format(file.offer_amount)}, {file.offer_count} taksit</strong>
          {file.offer_until && ` · ${dated(file.offer_until)} gününe kadar geçerli`} {active && file.offer_until && file.offer_until < today() && <Badge tone="bad">Süresi doldu</Badge>}</p>}
        {file.state === 'won' && <Button onClick={() => onOpenStudent(file.student_id)}>Öğrenci bilgilerini aç</Button>}
      </div>
      <Segments label="Aday dosyası" value={shown} options={views} onChange={show} />
      <Problem text={error} />
      <p role="status" className="font-medium text-emerald-700 empty:hidden in-[.scheme-dark]:text-emerald-300">{message}</p>

      {shown === 'talks' && <>
        {active && closing !== 'lost' && <Talk busy={busy} onSave={body => send(() => api.post(url + '/steps', body, { timeout }), 'Kaydedildi.')} onProblem={setError} />}
        {closing === 'lost' && <Lost busy={busy} onProblem={setError} onCancel={() => setClosing(null)}
          onSave={async reason => { if (await send(() => api.post(url + '/lost', { reason }, { timeout }), 'Aday kapatıldı.')) setClosing(null); }} />}
        <section className="space-y-2"><h3 className="font-semibold">Geçmiş</h3>
          {!file.events.length && <p className="text-ink-muted">Henüz görüşme yazılmadı.</p>}
          <ol className="divide-y divide-line">{file.events.map(event => <li key={event.created_at + event.kind} className="py-2.5">
            <p className="whitespace-pre-line wrap-anywhere">{doings[event.kind] && <strong>{doings[event.kind]}: </strong>}{event.text}</p>
            <p className="tabular-nums text-ink-muted">{moment(event.created_at)}, {event.actor}</p></li>)}</ol></section>
      </>}
      {shown === 'details' && <Details key={file.id} file={file} active={active} busy={busy} onProblem={setError}
        onSave={values => send(() => api.put(url, values, { timeout }), 'Bilgiler kaydedildi.')} />}
      {shown === 'permission' && <Permission file={file} busy={busy} onProblem={setError} onSave={body => send(() => api.put(url + '/permissions', body, { timeout }), 'İzin kaydedildi.')} />}
      {shown === 'enrol' && <Enrol file={file} rooms={rooms} busy={busy} setBusy={setBusy} onProblem={setError} onDone={onRegistered} />}

      {file.state !== 'won' && shown !== 'enrol' && closing !== 'lost' && <div className="flex flex-wrap justify-end gap-2 border-t border-line pt-4">
        <Button aria-disabled={busy} onClick={() => { if (!busy) setClosing('erase'); }}>Adayı sil</Button>
        {active ? <Button aria-disabled={busy} onClick={() => { show('talks'); setClosing('lost'); }}>Kayıttan vazgeçti</Button>
          : <Button aria-disabled={busy} onClick={() => send(() => api.post(url + '/reopen', undefined, { timeout }), 'Aday yeniden açıldı.')}>Yeniden aç</Button>}
      </div>}
    </div>
  </Modal></>;
}

function Talk({ busy, onSave, onProblem }) {
  const [kind, setKind] = useState('call');
  const [next, setNext] = useState('');

  async function save(event) {
    event.preventDefault();
    const form = event.currentTarget;
    const values = clean(new FormData(form));
    if ((values.text || '').length < 3) return onProblem('Ne konuşulduğunu yazın.');
    if (kind === 'offer' && !(Number(values.amount) > 0 && Number(values.count) >= 1)) return onProblem('Teklifin tutarını ve taksit sayısını yazın.');
    if (next && !(values.day && values.time)) return onProblem('Sıradaki işin gününü ve saatini seçin.');
    const saved = await onSave({ kind, text: values.text, next_kind: next || null, next_at: next ? stamp(values.day, values.time) : null,
      offer: kind === 'offer' ? { amount: values.amount, count: Number(values.count), until: values.until } : null });
    if (saved) { form.reset(); setKind('call'); setNext(''); }
  }

  return <form onSubmit={save} noValidate aria-label="Görüşme yaz" className="space-y-4 rounded-control border border-line p-4">
    <fieldset disabled={busy} className="grid min-w-0 gap-4 sm:grid-cols-3">
      <Input label="Ne yapıldı" value={kind} onChange={e => setKind(e.target.value)}><Options of={doings} /></Input>
      <Input label="Sonuç" name="text" rows={2} required maxLength={900} className="sm:col-span-2" />
      {kind === 'offer' && <>
        <Input label="Toplam tutar (₺)" name="amount" type="number" min="0.01" max="99999999" step="0.01" inputMode="decimal" required />
        <Input label="Taksit sayısı" name="count" type="number" min={1} max={24} inputMode="numeric" required defaultValue={1} />
        <Input label="Geçerlilik sonu" name="until" type="date" min={today()} />
      </>}
      <Input label="Sıradaki iş" value={next} onChange={e => setNext(e.target.value)}><Options of={plans} empty="Yok" /></Input>
      {next && <><Input label="Günü" name="day" type="date" min={today()} required /><Input label="Saati" name="time" type="time" required /></>}
    </fieldset>
    <div className="flex justify-end"><Button type="submit" variant="primary" aria-disabled={busy}>{busy ? 'Kaydediliyor…' : 'Görüşmeyi kaydet'}</Button></div>
  </form>;
}

function Lost({ busy, onSave, onCancel, onProblem }) {
  return <form noValidate aria-label="Kayıttan vazgeçti" className="space-y-4 rounded-control border border-line p-4" onSubmit={event => {
    event.preventDefault();
    const { reason } = clean(new FormData(event.currentTarget));
    if ((reason || '').length < 3) return onProblem('Neden vazgeçtiğini yazın.');
    return onSave(reason);
  }}>
    <Input label="Vazgeçme nedeni" name="reason" rows={2} required maxLength={900} disabled={busy} help="Aday kapanır, planlanan iş kalkar. Sonra yeniden açabilirsiniz." />
    <div className="flex flex-wrap justify-end gap-2"><Button aria-disabled={busy} onClick={() => { if (!busy) onCancel(); }}>Vazgeç</Button>
      <Button type="submit" variant="primary" aria-disabled={busy}>Adayı kapat</Button></div>
  </form>;
}

function Details({ file, active, busy, onSave, onProblem }) {
  return <form noValidate aria-label="Aday bilgileri" className="space-y-4" onSubmit={event => {
    event.preventDefault();
    const values = clean(new FormData(event.currentTarget));
    const wrong = problemIn(values);
    return wrong ? onProblem(wrong) : onSave(values);
  }}>
    {!active && <p className="text-ink-muted">{file.state === 'won' ? 'Aday kaydoldu. Bilgileri öğrenci kaydından düzenleyin.' : 'Düzenlemek için adayı yeniden açın.'}</p>}
    <fieldset disabled={busy || !active} className="min-w-0"><Fields of={file} /></fieldset>
    {active && <div className="flex justify-end"><Button type="submit" variant="primary" aria-disabled={busy}>{busy ? 'Kaydediliyor…' : 'Bilgileri kaydet'}</Button></div>}
  </form>;
}

function Permission({ file, busy, onSave, onProblem }) {
  return <form noValidate aria-label="Tanıtım izni" className="space-y-4" onSubmit={event => {
    event.preventDefault();
    const form = new FormData(event.currentTarget);
    if (!form.get('how')) return onProblem('İznin nasıl alındığını seçin.');
    return onSave({ call: form.has('call'), message: form.has('message'), email: form.has('email'), how: form.get('how') });
  }}>
    <p className="leading-6">Bu izin kampanya ve tanıtım aramaları ile iletileri içindir. Kişi kaydolduktan sonra da geçerli kalır ve öğrenci bilgilerinde görünür.
      {' '}{file.allowed_at ? `Son kayıt: ${permissionText({ call: file.allow_call, message: file.allow_message, email: file.allow_email })}, ${moment(file.allowed_at)}.` : 'Henüz sorulmadı, izin yok sayılır.'}</p>
    <fieldset disabled={busy} className="min-w-0 space-y-4"><legend className="sr-only">İzin verilen yollar</legend>
      <div className="grid gap-2 sm:grid-cols-3">{[['call', 'Arama', file.allow_call], ['message', 'SMS', file.allow_message], ['email', 'E-posta', file.allow_email]].map(([key, label, given]) =>
        <label key={key} className={choice}><input type="checkbox" name={key} className={tick} defaultChecked={given} /><span>{label}</span></label>)}</div>
      <Input label="Nasıl alındı" name="how" required className="sm:max-w-xs" defaultValue={file.allowed_how || ''}><Options of={ways} empty="Seçin" /></Input>
    </fieldset>
    <div className="flex justify-end"><Button type="submit" variant="primary" aria-disabled={busy}>{busy ? 'Kaydediliyor…' : 'İzni kaydet'}</Button></div>
  </form>;
}

// Adayın bilgileri yeniden sorulmaz. Yalnız kayıtta olmayanlar istenir.
function Enrol({ file, rooms, busy, setBusy, onProblem, onDone }) {
  const canParent = Boolean(file.contact_first && file.email);
  const [parent, setParent] = useState(canParent);

  async function save(event) {
    event.preventDefault();
    if (busy) return;
    const form = new FormData(event.currentTarget);
    const values = clean(form);
    if (!/^\S+@\S+\.\S+$/.test(values.email || '')) return onProblem('Öğrencinin e-posta adresini yazın.');
    if (values.student_number && !/^[\p{L}\p{N}][\p{L}\p{N}_./-]*$/u.test(values.student_number)) return onProblem('Öğrenci numarasında yalnız harf, rakam, nokta, eğik çizgi ve tire kullanın.');
    if (parent && !form.has('confirmed')) return onProblem('Önce velinin kimliğini ve öğrenciyle bağını kontrol ettiğinizi onaylayın.');
    setBusy(true);
    onProblem('');
    try {
      await api.post(`/candidates/${file.id}/register`, { email: values.email, student_number: values.student_number, classroom_id: values.classroom_id,
        parent, confirmed: form.has('confirmed'), first_due_date: values.first_due_date || null }, { timeout });
    } catch (err) {
      onProblem(problemOf(err, 'Kesin kayıt yapılamadı. Alanları kontrol edin.'));
      setBusy(false);
      return;
    }
    onDone();
  }

  return <form onSubmit={save} noValidate aria-label="Kesin kayıt" className="space-y-4">
    <p className="leading-6">{nameOf(file)} öğrenci olarak kaydedilir. Ad, sınıf düzeyi, veli ve iletişim bilgileri aday dosyasından alınır.</p>
    <fieldset disabled={busy} className="min-w-0 space-y-4">
      <div className="grid gap-4 sm:grid-cols-2">
        <Input label="Öğrencinin e-postası" name="email" type="email" required maxLength={255} help={canParent ? 'Velinin adresinden farklı olmalı.' : undefined}
          defaultValue={file.contact_first ? '' : file.email || ''} />
        <Input label="Öğrenci numarası" name="student_number" maxLength={20} />
        <Input label="Sınıf" name="classroom_id" defaultValue="" help={rooms ? undefined : 'Sınıflar alınamadı. Sonradan seçebilirsiniz.'}><option value="">Sonra seçilecek</option>
          {rooms?.map(room => <option key={room.id} value={room.id}>{room.name}</option>)}</Input>
        {file.offer_amount && <Input label="İlk taksit günü" name="first_due_date" type="date" help={`Seçerseniz ${money.format(file.offer_amount)} tutarında, ${file.offer_count} taksitli sözleşme açılır.`} />}
      </div>
      {canParent ? <>
        <label className={choice}><input type="checkbox" name="parent" className={tick} checked={parent} onChange={e => setParent(e.target.checked)} />
          <span><strong className="block">Veli hesabı da açılsın</strong>{contactOf(file)}, {file.email}. Öğrencinin kayıtlarını ve taksitleri görür. Bu adresle veli hesabı varsa o hesap bağlanır. Seçmezseniz veli yalnız acil durumda aranacak kişi olarak yazılır.</span></label>
        {parent && <label className={choice}><input type="checkbox" name="confirmed" className={tick} />
          <span><strong className="block">Kimliğini ve öğrenciyle bağını kontrol ettim</strong>Velayet kararı varsa ona da bakın. Kontrol eden olarak adınız ve tarih kaydedilir.</span></label>}
      </> : <p className="text-ink-muted">Veli hesabı da açmak için velinin adını ve e-postasını önce Bilgiler bölümüne yazın.</p>}
    </fieldset>
    <div className="flex justify-end"><Button type="submit" variant="primary" aria-disabled={busy}>{busy ? 'Kaydediliyor…' : 'Kesin kaydı yap'}</Button></div>
  </form>;
}
