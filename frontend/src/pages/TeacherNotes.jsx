import { useEffect, useRef, useState } from 'react';
import { CalendarPlus, Check, CircleCheck, Heart, MessageSquareText, Pencil, Send, TriangleAlert, Undo2 } from 'lucide-react';
import Badge from '../components/Badge';
import Button from '../components/Button';
import EmptyState from '../components/EmptyState';
import Input from '../components/Input';
import Modal from '../components/Modal';
import Segments from '../components/Segments';
import Skeleton from '../components/Skeleton';
import api from '../services/api';
import { freeBlocks, stamp, today } from '../services/calendarLayout';
import { reasonOf as serverReason } from '../services/schoolLanguage';
import { getAssignmentOptions } from '../services/studySessionService';

const base = '/teacher-notes';
const timeout = 10000;
const pageSize = 50;
const TAGS = ['Dersteki Gayret', 'Ödev Eksikliği', 'Sınav Performansı', 'Odaklanma', 'Etüt Tavsiyesi'];
const card = 'space-y-3 rounded-control border border-line bg-surface p-4 sm:p-5';
const moment = value => new Date(value).toLocaleString('tr-TR', { timeZone: 'Europe/Istanbul', dateStyle: 'medium', timeStyle: 'short' });
const states = { pending: ['warn', 'Müdür onayı bekliyor'], approved: ['good', 'Veliye iletildi'], revision: ['bad', 'Düzeltme istendi'] };

// Yalnız 4xx kesin ret demektir. Diğer hatalarda işlem sunucuda tamamlanmış olabilir.
function reasonOf(failure, fallback) {
  if (!(failure.response?.status < 500)) return 'İşlemin sonucu doğrulanamadı. Tekrar denemeden önce listeyi yenileyin.';
  return serverReason(failure, fallback);
}

export default function TeacherNotes({ role, childId, dirtyRef, onDecision }) {
  if (role === 'OGRETMEN') return <TeacherView dirtyRef={dirtyRef} />;
  if (role === 'MUDUR') return <ManagerView onDecision={onDecision} />;
  if (role === 'VELI' && childId) return <ParentView key={childId} childId={childId} onRead={onDecision} />;
  return null;
}

function Problem({ children }) {
  return children ? <p role="alert" className="flex items-start gap-2 text-sm font-medium text-danger">
    <TriangleAlert size={16} className="mt-0.5 shrink-0" />{children}</p> : null;
}

function Loading() {
  return <div className={card} aria-busy="true"><p role="status" className="sr-only">Notlar yükleniyor…</p>
    <Skeleton className="h-5 w-1/3" /><Skeleton className="h-16" /></div>;
}

function LoadError({ retry }) {
  return <EmptyState role="alert" icon={TriangleAlert} title="Notlar alınamadı" action={<Button onClick={retry}>Tekrar dene</Button>}>
    Bağlantınızı kontrol edip tekrar deneyin.</EmptyState>;
}

function Tags({ tags }) {
  return <ul aria-label="Etiketler" className="flex flex-wrap gap-1.5">{tags.map(tag => <li key={tag}><Badge>{tag}</Badge></li>)}</ul>;
}

function TagPicker({ tags, onChange }) {
  return <fieldset><legend className="mb-1 text-sm font-medium">Etiketler<span aria-hidden="true" className="text-danger"> *</span></legend>
    <div className="flex flex-wrap gap-2">{TAGS.map(tag => <label key={tag}
      className="inline-flex min-h-9 cursor-pointer items-center gap-2 rounded-control border border-line-strong px-3 text-sm has-checked:border-accent-text has-checked:bg-accent-soft has-checked:text-accent-text">
      <input type="checkbox" checked={tags.includes(tag)} className="focus-ring size-4 accent-accent"
        onChange={e => onChange(e.target.checked ? [...tags, tag] : tags.filter(row => row !== tag))} />{tag}
    </label>)}</div>
  </fieldset>;
}

function NoteText({ value, onChange }) {
  return <Input label="Not" rows={5} required maxLength={500} value={value} onChange={e => onChange(e.target.value)}
    help={`${value.length}/500 karakter`} />;
}

// Listeyi 50'şer kayıtla yükler. Son sayfa dolu geldiyse devamı olabilir.
function useNotes(path, status) {
  const [state, setState] = useState({ rows: null, failed: false, more: false });
  const [version, setVersion] = useState(0);
  const [loadingMore, setLoadingMore] = useState(false);
  useEffect(() => {
    const controller = new AbortController();
    setState({ rows: null, failed: false, more: false });
    api.get(base + path, { params: { status, limit: pageSize }, signal: controller.signal, timeout })
      .then(({ data }) => { if (!controller.signal.aborted) setState({ rows: data, failed: false, more: data.length === pageSize }); })
      .catch(() => { if (!controller.signal.aborted) setState({ rows: null, failed: true, more: false }); });
    return () => controller.abort();
  }, [path, status, version]);
  async function loadMore() {
    setLoadingMore(true);
    try {
      const { data } = await api.get(base + path, { params: { status, limit: pageSize, offset: state.rows.length }, timeout });
      setState(prev => ({ ...prev, more: data.length === pageSize,
        rows: [...prev.rows, ...data.filter(row => !prev.rows.some(old => old.id === row.id))] }));
    } catch {
      setState(prev => ({ ...prev, failed: true }));
    } finally {
      setLoadingMore(false);
    }
  }
  const update = change => setState(prev => ({ ...prev, rows: change(prev.rows) }));
  return { ...state, update, loadMore, loadingMore, reload: () => setVersion(v => v + 1) };
}

const More = ({ notes }) => notes.more && <div className="text-center">
  <Button disabled={notes.loadingMore} onClick={notes.loadMore}>{notes.loadingMore ? 'Yükleniyor…' : 'Daha fazla göster'}</Button></div>;

function TeacherView({ dirtyRef }) {
  const [options, setOptions] = useState(null);
  const [optionsFailed, setOptionsFailed] = useState(false);
  const [group, setGroup] = useState('');
  const [student, setStudent] = useState('');
  const [tags, setTags] = useState([]);
  const [body, setBody] = useState('');
  const [editing, setEditing] = useState(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const [message, setMessage] = useState('');
  const [filter, setFilter] = useState('all');
  const heading = useRef(null);
  const notes = useNotes('/mine');
  const dirty = Boolean(body.trim() || tags.length);

  useEffect(() => {
    const controller = new AbortController();
    getAssignmentOptions(controller.signal).then(data => { if (!controller.signal.aborted) setOptions(data); })
      .catch(() => { if (!controller.signal.aborted) setOptionsFailed(true); });
    return () => controller.abort();
  }, []);
  useEffect(() => {
    if (!dirtyRef) return;
    dirtyRef.current = dirty;
    return () => { dirtyRef.current = false; };
  }, [dirty, dirtyRef]);

  const branches = [...new Set((options?.students || []).map(row => row.class_branch).filter(Boolean))].sort((a, b) => a.localeCompare(b, 'tr'));
  const [kind, value] = [group.slice(0, 5), group.slice(5)];
  const listed = (options?.students || []).filter(row => !group || (kind === 'room:' ? row.classroom_id === value : row.class_branch === value));

  function reset() {
    setEditing(null);
    setStudent('');
    setTags([]);
    setBody('');
    setError('');
  }

  function edit(note) {
    setEditing(note);
    setGroup('');
    setStudent(note.student_id);
    setTags(note.tags);
    setBody(note.body);
    setError('');
    setMessage('');
    heading.current.focus();
  }

  async function send(event) {
    event.preventDefault();
    if (busy) return;
    setMessage('');
    if (!student) return setError('Öğrenciyi seçin.');
    if (!tags.length) return setError('En az bir etiket seçin.');
    if (!body.trim()) return setError('Notu yazın.');
    setBusy(true);
    setError('');
    const payload = { student_id: student, tags, body: body.trim() };
    try {
      const { data } = editing ? await api.put(`${base}/${editing.id}`, payload, { timeout }) : await api.post(base + '/', payload, { timeout });
      if (notes.rows) notes.update(rows => [data, ...rows.filter(row => row.id !== data.id)]);
      else notes.reload();
      reset();
      setMessage('Not müdür onayına gönderildi.');
    } catch (failure) {
      setError(reasonOf(failure, 'Not gönderilemedi. Öğrenciyi, etiketleri ve metni kontrol edin.'));
    } finally {
      setBusy(false);
    }
  }

  const visible = notes.rows?.filter(row => filter === 'all' || row.status === filter);
  return <section className="mx-auto max-w-4xl space-y-5 text-ink">
    <h1 className="text-title">Veli Notları</h1>
    <form onSubmit={send} noValidate aria-label="Veli notu formu" className={card + ' space-y-4'}>
      <h2 ref={heading} tabIndex={-1} className="focus-ring font-semibold">{editing ? 'Notu düzelt ve yeniden gönder' : 'Yeni not'}</h2>
      {editing && <p className="rounded-control bg-canvas p-3 text-sm wrap-anywhere"><strong>Müdürün gerekçesi:</strong> {editing.reason}</p>}
      <div className="grid gap-3 sm:grid-cols-2">
        <Input label="Derslik veya sınıf" value={group} onChange={e => { setGroup(e.target.value); setStudent(''); }}>
          <option value="">Tüm öğrenciler</option>
          {options?.rooms.length > 0 && <optgroup label="Derslikler">{options.rooms.map(row => <option key={row.id} value={'room:' + row.id}>{row.name}</option>)}</optgroup>}
          {branches.length > 0 && <optgroup label="Sınıflar">{branches.map(name => <option key={name} value={'sinif' + name}>{name}</option>)}</optgroup>}
        </Input>
        <Input label="Öğrenci" required value={student} onChange={e => { setStudent(e.target.value); setError(''); }}
          error={optionsFailed && 'Öğrenciler alınamadı. Sayfayı yenileyin.'}
          help={options && !listed.length ? 'Bu sınıfta aktif öğrenci yok.' : undefined}>
          <option value="">{options || optionsFailed ? 'Öğrenci seçin' : 'Yükleniyor…'}</option>
          {listed.map(row => <option key={row.id} value={row.id}>{row.first_name} {row.last_name}{row.class_branch ? ' · ' + row.class_branch : ''}</option>)}
        </Input>
      </div>
      <TagPicker tags={tags} onChange={next => { setTags(next); setError(''); }} />
      <NoteText value={body} onChange={next => { setBody(next); setError(''); }} />
      <p className="flex items-start gap-2 text-sm text-amber-700 in-[.scheme-dark]:text-amber-300">
        <TriangleAlert size={16} className="mt-0.5 shrink-0" />Notunuz önce müdüre gider. Müdür onaylamadan veli notu görmez, müdür metni düzenleyebilir.</p>
      <Problem>{error}</Problem>
      <p role="status" className="text-sm font-medium text-emerald-700 empty:hidden in-[.scheme-dark]:text-emerald-300">{message}</p>
      <div className="flex flex-wrap justify-end gap-2">
        {editing && <Button aria-disabled={busy} onClick={() => { if (!busy) reset(); }}>Vazgeç</Button>}
        <Button type="submit" variant="primary" icon={Send} aria-disabled={busy}>{busy ? 'Gönderiliyor…' : 'Müdür Onayına Gönder'}</Button>
      </div>
    </form>

    <h2 className="font-semibold">Gönderdiğim notlar</h2>
    <Segments label="Not durumu" value={filter} onChange={setFilter}
      options={[['all', 'Tümü'], ['pending', 'Bekleyen'], ['approved', 'İletilen'], ['revision', 'Düzeltme istenen']]} />
    {notes.failed ? <LoadError retry={notes.reload} /> : !notes.rows ? <Loading />
      : !visible.length ? <EmptyState icon={MessageSquareText} title="Bu listede not yok">Gönderdiğiniz notların durumu burada görünür.</EmptyState>
      : visible.map(note => <article key={note.id} className={card}>
        <div className="flex flex-wrap items-start justify-between gap-2">
          <div><h3 className="font-semibold wrap-anywhere">{note.student}{note.class_name && ' · ' + note.class_name}</h3>
            <p className="text-sm tabular-nums text-ink-muted">Gönderim {moment(note.submitted_at)}</p></div>
          <Badge tone={states[note.status][0]}>{states[note.status][1]}</Badge>
        </div>
        <Tags tags={note.tags} />
        <p className="whitespace-pre-wrap text-sm leading-6 wrap-anywhere">{note.body}</p>
        {note.status === 'revision' && <div className="space-y-3 rounded-control bg-canvas p-3 text-sm">
          <p className="wrap-anywhere"><strong>Müdürün gerekçesi:</strong> {note.reason}</p>
          <Button icon={Pencil} onClick={() => edit(note)}>Düzenle ve yeniden gönder</Button></div>}
        {note.status === 'approved' && <Delivery note={note} />}
      </article>)}
    {!notes.failed && <More notes={notes} />}
  </section>;
}

function Delivery({ note }) {
  return <div className="border-t border-line pt-3 text-sm">
    <p className="tabular-nums text-ink-muted">Onaylayan {note.decided_by} · {moment(note.decided_at)}</p>
    <ul className="mt-1 space-y-1">{note.recipients.map((row, index) => <li key={index} className="flex flex-wrap gap-x-2">
      <strong className="font-medium">{row.name}</strong>
      <span className="tabular-nums text-ink-muted">{row.read_at ? 'Okundu · ' + moment(row.read_at) : 'Henüz okunmadı'}{row.thanked_at && ' · Teşekkür etti'}</span>
    </li>)}</ul>
  </div>;
}

function ManagerView({ onDecision }) {
  const [status, setStatus] = useState('pending');
  const [message, setMessage] = useState('');
  const heading = useRef(null);
  const notes = useNotes('/review', status);
  // Karar verilen kart listeden kalkar, odak başlığa döner.
  function decided(id, text) {
    notes.update(rows => rows.filter(row => row.id !== id));
    setMessage(text);
    onDecision();
    // Açık pencere önce kapanır, odak ondan sonra taşınabilir.
    setTimeout(() => heading.current?.focus());
  }
  return <section className="mx-auto max-w-4xl space-y-5 text-ink">
    <div className="flex flex-wrap items-center justify-between gap-2">
      <h1 ref={heading} tabIndex={-1} className="focus-ring text-title">Öğretmen Notu Onayları</h1>
      <Button onClick={() => { setMessage(''); notes.reload(); onDecision(); }}>Yenile</Button>
    </div>
    <Segments label="Not durumu" value={status} onChange={next => { setMessage(''); setStatus(next); }}
      options={[['pending', 'Onay bekleyen'], ['approved', 'Onaylanan'], ['revision', 'Düzeltme istenen']]} />
    <p role="status" className="text-sm font-medium text-emerald-700 empty:hidden in-[.scheme-dark]:text-emerald-300">{message}</p>
    {notes.failed ? <LoadError retry={notes.reload} /> : !notes.rows ? <Loading />
      : !notes.rows.length ? <EmptyState icon={MessageSquareText} title={status === 'pending' ? 'Onay bekleyen not yok' : 'Bu listede not yok'}>
        Öğretmenlerin velilere yazdığı notlar burada görünür.</EmptyState>
      : notes.rows.map(note => <ReviewCard key={note.id} note={note} onDecided={decided}
        onEdited={next => notes.update(rows => rows.map(row => row.id === next.id ? next : row))} />)}
    {!notes.failed && <More notes={notes} />}
  </section>;
}

function ReviewCard({ note, onDecided, onEdited }) {
  const [mode, setMode] = useState('');
  const [tags, setTags] = useState(note.tags);
  const [body, setBody] = useState(note.body);
  const [reason, setReason] = useState('');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const pending = note.status === 'pending';

  // Sürüm, müdürün ekranda gördüğü metni taşır. Metin bu arada değiştiyse sunucu işlemi kabul etmez.
  async function run(request, done) {
    if (busy) return;
    setBusy(true);
    setError('');
    try {
      const { data } = await request();
      setBusy(false);
      done(data);
    } catch (failure) {
      setBusy(false);
      setError(reasonOf(failure, 'İşlem yapılamadı. Bilgileri kontrol edin.'));
    }
  }
  const path = `${base}/${note.id}`;
  const approve = () => run(() => api.post(path + '/approve', { version: note.version }, { timeout }),
    data => onDecided(note.id, `${note.student} için yazılan not ${data.recipients.length} veliye açıldı.`));
  function save(event) {
    event.preventDefault();
    if (!tags.length || !body.trim()) return setError('En az bir etiket seçin ve notu yazın.');
    run(() => api.put(path + '/text', { version: note.version, tags, body: body.trim() }, { timeout }), data => { setMode(''); onEdited(data); });
  }
  function giveBack(event) {
    event.preventDefault();
    if (!reason.trim()) return setError('Öğretmenin görebileceği bir gerekçe yazın.');
    run(() => api.post(path + '/return', { version: note.version, reason: reason.trim() }, { timeout }),
      () => { setMode(''); onDecided(note.id, `Not düzeltilmesi için ${note.teacher} adlı öğretmene gönderildi.`); });
  }
  const open = next => { setError(''); setTags(note.tags); setBody(note.body); setReason(''); setMode(next); };

  return <article className={card}>
    <div className="flex flex-wrap items-start justify-between gap-2">
      <div className="min-w-0">
        <h2 className="font-semibold wrap-anywhere">{note.student}{note.class_name && ' · ' + note.class_name}</h2>
        <p className="text-sm text-ink-muted wrap-anywhere">{[note.teacher, note.branch].filter(Boolean).join(' · ')} · <span className="tabular-nums">{moment(note.submitted_at)}</span></p>
      </div>
      <Badge tone={states[note.status][0]}>{states[note.status][1]}</Badge>
    </div>
    {pending && <p className="text-sm wrap-anywhere">{note.recipients.length
      ? <>Bağlı veli: <strong>{note.recipients.map(row => row.name).join(', ')}</strong></>
      : <span className="text-danger">Bağlı aktif veli yok. Onaylamadan önce Kurum Ayarları sayfasından veli bağlayın.</span>}</p>}
    {mode === 'edit' ? <form onSubmit={save} noValidate className="space-y-3">
      <TagPicker tags={tags} onChange={setTags} /><NoteText value={body} onChange={setBody} />
      <Problem>{error}</Problem>
      <div className="flex flex-wrap justify-end gap-2"><Button aria-disabled={busy} onClick={() => { if (!busy) open(''); }}>Vazgeç</Button>
        <Button type="submit" variant="primary" aria-disabled={busy}>{busy ? 'Kaydediliyor…' : 'Metni kaydet'}</Button></div>
    </form> : <><Tags tags={note.tags} /><p className="whitespace-pre-wrap text-sm leading-6 wrap-anywhere">{note.body}</p></>}
    {note.status === 'approved' && <Delivery note={note} />}
    {note.status === 'revision' && <p className="border-t border-line pt-3 text-sm wrap-anywhere">
      <span className="tabular-nums text-ink-muted">{note.decided_by} · {moment(note.decided_at)}</span><br /><strong>Gerekçe:</strong> {note.reason}</p>}
    {pending && !mode && <>
      <Problem>{error}</Problem>
      <div className="flex flex-wrap justify-end gap-2 border-t border-line pt-3">
        <Button icon={Pencil} disabled={busy} onClick={() => open('edit')}>Düzenle</Button>
        <Button icon={Undo2} disabled={busy} onClick={() => open('return')}>Reddet / Revizyon İste</Button>
        <Button variant="primary" icon={Check} disabled={busy || !note.recipients.length} onClick={approve}>{busy ? 'İşleniyor…' : 'Onayla ve Veliye Gönder'}</Button>
      </div></>}
    {mode === 'return' && <Modal title="Düzeltme iste" locked={busy} onClose={() => { if (!busy) open(''); }}>
      <form onSubmit={giveBack} noValidate className="space-y-4">
        <Input label="Gerekçe" rows={4} required maxLength={500} value={reason} onChange={e => { setReason(e.target.value); setError(''); }}
          help="Öğretmen bu metni görür. Veliye hiçbir şey gönderilmez." />
        <Problem>{error}</Problem>
        <div className="flex justify-end"><Button type="submit" variant="primary" aria-disabled={busy}>{busy ? 'Gönderiliyor…' : 'Öğretmene geri gönder'}</Button></div>
      </form>
    </Modal>}
  </article>;
}

function ParentView({ childId, onRead }) {
  const [rows, setRows] = useState(null);
  const [failed, setFailed] = useState(false);
  const [version, refresh] = useState(0);
  useEffect(() => {
    const controller = new AbortController();
    setFailed(false);
    api.get(`${base}/child/${childId}`, { signal: controller.signal, timeout })
      .then(({ data }) => { if (!controller.signal.aborted) setRows(data); })
      .catch(() => { if (!controller.signal.aborted) setFailed(true); });
    return () => controller.abort();
  }, [childId, version]);
  return <section className="space-y-4 text-ink">
    <h1 className="text-title">Öğretmen Notları</h1>
    {failed ? <LoadError retry={() => refresh(v => v + 1)} /> : !rows ? <Loading />
      : !rows.length ? <EmptyState icon={MessageSquareText} title="Henüz not yok">Müdürün onayladığı öğretmen notları burada görünür.</EmptyState>
      : rows.map(note => <ParentCard key={note.id} note={note} onRead={onRead}
        onChange={change => setRows(prev => prev.map(row => row.id === note.id ? { ...row, ...change } : row))} />)}
  </section>;
}

const studyTexts = { PENDING: 'Etüt talebiniz koç onayı bekliyor', CONFIRMED: 'Etüt onaylandı', COMPLETED: 'Etüt tamamlandı', ABSENT: 'Öğrenci etüde katılmadı' };

function ParentCard({ note, onChange, onRead }) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const [requesting, setRequesting] = useState(false);
  const initials = note.teacher.split(' ').map(word => word[0]).join('').slice(0, 2).toLocaleUpperCase('tr');
  async function act(action) {
    if (busy) return;
    setBusy(true);
    setError('');
    try {
      const { data } = await api.post(`${base}/${note.id}/${action}`, undefined, { timeout });
      onChange(data);
      onRead();
    } catch (failure) {
      setError(reasonOf(failure, 'İşlem kaydedilemedi. Tekrar deneyin.'));
    } finally {
      setBusy(false);
    }
  }
  return <article className={card}>
    <div className="flex items-start gap-3">
      <span aria-hidden="true" className="flex size-10 shrink-0 items-center justify-center rounded-full bg-accent-soft text-sm font-semibold text-accent-text">{initials}</span>
      <div className="min-w-0 flex-1">
        <h2 className="font-semibold wrap-anywhere">{note.teacher}</h2>
        <p className="text-sm text-ink-muted wrap-anywhere">{[note.branch, note.class_name].filter(Boolean).join(' · ')}{(note.branch || note.class_name) && ' · '}<span className="tabular-nums">{moment(note.approved_at)}</span></p>
      </div>
      <Badge tone="good">Müdür Onaylı</Badge>
    </div>
    <Tags tags={note.tags} />
    <p className="whitespace-pre-wrap leading-6 wrap-anywhere">{note.body}</p>
    {note.study_status && studyTexts[note.study_status] && <p className="flex items-start gap-2 text-sm font-medium"><CircleCheck size={16} className="mt-0.5 shrink-0" />
      <span className="tabular-nums">{studyTexts[note.study_status]} · {moment(note.study_start)}</span></p>}
    {note.study_status === 'CANCELLED' && <p className="text-sm text-ink-muted">Önceki etüt talebi iptal edildi. Yeni saat seçebilirsiniz.</p>}
    <Problem>{error}</Problem>
    <div className="flex flex-wrap gap-2 border-t border-line pt-3">
      <Button icon={Heart} disabled={busy || Boolean(note.thanked_at)} onClick={() => act('thank')}>{note.thanked_at ? 'Teşekkür edildi' : 'Teşekkür Et'}</Button>
      <Button icon={Check} disabled={busy || Boolean(note.read_at)} onClick={() => act('read')}>{note.read_at ? 'Okundu' : 'Okundu işaretle'}</Button>
      {(!note.study_status || note.study_status === 'CANCELLED') && <Button variant="primary" icon={CalendarPlus} onClick={() => setRequesting(true)}>Etüt Talebi Oluştur</Button>}
    </div>
    {requesting && <StudyRequest note={note} onClose={() => setRequesting(false)} onSaved={data => { setRequesting(false); onChange(data); }} />}
  </article>;
}

function StudyRequest({ note, onClose, onSaved }) {
  const [day, setDay] = useState(today);
  const [data, setData] = useState(null);
  const [start, setStart] = useState('');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  useEffect(() => {
    if (!day) return;
    const controller = new AbortController();
    setData(null);
    setStart('');
    setError('');
    api.get(`${base}/${note.id}/openings`, { params: { day }, signal: controller.signal, timeout })
      .then(response => { if (!controller.signal.aborted) setData(response.data); })
      .catch(failure => {
        if (controller.signal.aborted) return;
        setError(serverReason(failure, 'Uygun saatler alınamadı. Başka bir gün seçin veya tekrar deneyin.'));
      });
    return () => controller.abort();
  }, [note.id, day]);
  const blocks = data && freeBlocks(data.slots, data.minutes).filter(block => block.fits);
  async function send(event) {
    event.preventDefault();
    if (busy) return;
    if (!start) return setError('Bir saat seçin.');
    setBusy(true);
    setError('');
    try {
      const response = await api.post(`${base}/${note.id}/study-request`, { start_datetime: stamp(day, start) }, { timeout });
      onSaved(response.data);
    } catch (failure) {
      setBusy(false);
      setError(reasonOf(failure, 'Talep gönderilemedi. Başka bir saat seçin.'));
    }
  }
  return <Modal title={note.teacher + ' ile etüt talebi'} locked={busy} onClose={onClose}>
    <form onSubmit={send} noValidate className="space-y-4">
      <Input label="Gün" type="date" required min={today()} value={day} onChange={e => setDay(e.target.value)} />
      <fieldset className="min-w-0"><legend className="mb-1 text-sm font-medium">Başlangıç saati{data && ` (${data.minutes} dakika)`}</legend>
        <div aria-live="polite">{!data && !error && day && <p className="text-sm">Uygun saatler yükleniyor…</p>}
          {blocks?.length === 0 && <p className="text-sm">Bu gün için uygun saat yok. Başka bir gün seçin.</p>}</div>
        <div className="flex max-h-48 flex-wrap gap-2 overflow-y-auto p-1">{blocks?.map(block => <label key={block.start}
          className="inline-flex min-h-9 cursor-pointer items-center gap-2 rounded-control border border-line-strong px-3 text-sm tabular-nums has-checked:border-accent-text has-checked:bg-accent-soft has-checked:text-accent-text">
          <input type="radio" name="start" value={block.start} checked={start === block.start} className="focus-ring size-4 accent-accent"
            onChange={() => { setStart(block.start); setError(''); }} />{block.start} – {block.end}</label>)}</div>
      </fieldset>
      <p className="text-sm text-ink-muted">Talep öğrenci koçuna gider. Koç onaylayınca etüt programa eklenir.</p>
      <Problem>{error}</Problem>
      <div className="flex justify-end"><Button type="submit" variant="primary" icon={Send} aria-disabled={busy}>{busy ? 'Gönderiliyor…' : 'Talebi gönder'}</Button></div>
    </form>
  </Modal>;
}
