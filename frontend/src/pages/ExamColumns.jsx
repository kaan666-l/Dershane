import { useEffect, useRef, useState } from 'react';
import { Plus, Trash2, TriangleAlert } from 'lucide-react';
import Button from '../components/Button';
import ConfirmDialog from '../components/ConfirmDialog';
import Input from '../components/Input';
import Segments from '../components/Segments';
import Skeleton from '../components/Skeleton';
import api from '../services/api';
import { formatDay } from '../services/calendarLayout';
import { columnName, draftOf, emptyLesson, fields as known, letter, planOf, shapes } from '../services/examLayout';
import { dayOf } from '../services/lessonWeek';
import { reasonOf } from '../services/schoolLanguage';
import { panel } from './examParts';

const url = '/guidance/exams';
const fields = { ...known, net: 'Net' };
const LAST = 30; // Sunucu başlığı ilk 30 satırda arar.
const parts = ['correct', 'wrong', 'blank', 'net'];

// Örnek dosyaya uymayan bir listenin sütunları. Kaydedilen düzen kurumda kalır ve aynı başlıklı dosyalarda kullanılır.
export default function ExamColumns({ file, onSaved, onClose }) {
  const [place, setPlace] = useState(null); // Seçilmediyse başlık satırını sunucu bulur.
  const [data, setData] = useState(null);
  const [draft, setDraft] = useState(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const heading = useRef(null);
  const problem = useRef(null);
  useEffect(() => heading.current.focus(), []);
  useEffect(() => { if (error) problem.current.focus(); }, [error]);
  useEffect(() => {
    const controller = new AbortController();
    api.postForm(url + '/bulk/columns', { file, ...place }, { signal: controller.signal }).then(({ data: found }) => {
      setData(found);
      setDraft(old => ({ ...draftOf(found), name: old?.name || found.name || '' }));
    }).catch(failure => { if (!controller.signal.aborted) setError(reasonOf(failure, 'Dosya okunamadı. Bağlantınızı ve dosyayı kontrol edin.')); });
    return () => controller.abort();
  }, [file, place]);

  const change = values => {
    setDraft(old => ({ ...old, ...values }));
    setError('');
  };
  const changeLesson = (index, values) => change({ lessons: draft.lessons.map((lesson, at) => at === index ? { ...lesson, ...values } : lesson) });
  const move = values => {
    setError('');
    setPlace({ line: data.guess.line, above: data.guess.above, ...values });
  };

  async function save(event) {
    event.preventDefault();
    if (busy) return;
    const { plan, problem: missing } = planOf(draft, data.guess);
    setError(missing || '');
    if (!plan) return;
    setBusy(true);
    try {
      await api.postForm(url + '/layouts', { file, payload: JSON.stringify({ name: draft.name.trim(), plan }) });
      onSaved();
    } catch (failure) {
      setError(reasonOf(failure, 'Düzen kaydedilemedi. Bağlantınızı ve sütunları kontrol edin.'));
      setBusy(false);
    }
  }

  const pick = (label, value, onChange, optional) => <Input label={label} value={value} onChange={event => onChange(event.target.value)}>
    <option value="">{optional || 'Sütun seçin'}</option>
    {data.titles.map((_, index) => <option key={index} value={index}>{columnName(data.titles, index)}</option>)}
  </Input>;
  const field = (key, optional) => pick(fields[key] + (optional ? ' (isteğe bağlı)' : ''), draft[key], value => change({ [key]: value }), optional && 'Dosyada yok');
  const warning = error && <p ref={problem} tabIndex={-1} role="alert" className="focus-ring flex items-start gap-2 text-sm font-medium text-danger">
    <TriangleAlert size={16} className="mt-0.5 shrink-0" />{error}</p>;

  return <form onSubmit={save} noValidate aria-label="Dosya sütunları" className={panel + ' space-y-5'}>
    <div>
      <h2 ref={heading} tabIndex={-1} className="focus-ring font-semibold">Dosyanın sütunlarını eşleştirin</h2>
      <p className="text-sm text-ink-muted wrap-anywhere">{file.name}</p>
      <p className="mt-1 max-w-3xl text-sm text-ink-muted">Bunu bu düzen için bir kez yaparsınız. Başlıkları aynı olan sonraki dosyalar kendiliğinden okunur.</p>
    </div>
    {!data ? <>{!error && <div aria-busy="true"><p role="status" className="sr-only">Dosya okunuyor…</p><Skeleton className="h-40" /></div>}
      {warning}<Button onClick={onClose}>Vazgeç</Button></> : <fieldset disabled={busy} className="min-w-0 space-y-5">
      <legend className="sr-only">Sütunlar</legend>
      <div tabIndex={0} role="region" aria-label="Dosyanın ilk satırları" className="focus-ring max-h-72 overflow-auto rounded-control border border-line">
        <table className="text-left text-sm">
          <thead className="sticky top-0 bg-surface text-ink-muted"><tr className="border-b border-line"><th scope="col" className="px-3 py-2 font-medium">Satır</th>
            {data.titles.map((_, index) => <th key={index} scope="col" className="px-3 py-2 font-medium">{letter(index)}</th>)}</tr></thead>
          <tbody className="divide-y divide-line">{data.rows.map((row, line) => <tr key={line} className={line === data.guess.line ? 'bg-accent-soft font-semibold' : undefined}>
            <th scope="row" className="px-3 py-1.5 font-normal tabular-nums text-ink-muted">{line + 1}{line === data.guess.line && <span className="sr-only"> başlık satırı</span>}</th>
            {data.titles.map((_, index) => <td key={index} className="max-w-48 truncate px-3 py-1.5 tabular-nums">{row[index]}</td>)}</tr>)}</tbody>
        </table>
      </div>
      <div className="grid items-end gap-3 sm:grid-cols-2">
        <Input label="Sütun başlıkları hangi satırda?" value={data.guess.line} onChange={event => move({ line: Number(event.target.value), above: data.guess.above && event.target.value !== '0' })}>
          {data.rows.slice(0, LAST).map((row, line) => <option key={line} value={line}>{`${line + 1}. satır · ${row.filter(Boolean).slice(0, 3).join(', ').slice(0, 60) || 'boş'}`}</option>)}</Input>
        {data.guess.line > 0 && <label className="flex min-h-10 min-w-0 cursor-pointer items-center gap-3 text-sm">
          <input type="checkbox" checked={data.guess.above} onChange={event => move({ above: event.target.checked })} className="focus-ring size-4 shrink-0 accent-accent" />Ders adları bir üst satırda yazıyor</label>}
      </div>
      <Segments label="Dosyanın biçimi" value={draft.shape} options={shapes} onChange={shape => change({ shape })} />
      <div className="grid gap-3 sm:grid-cols-2">{field('student')}{field('number', true)}</div>
      {draft.shape === 'topics' ? <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3">
        {field('lesson')}{field('topic')}{field('correct')}{field('wrong')}{field('blank', true)}{field('total', true)}</div>
        : <section aria-label="Dersler" className="space-y-3">
          <ul className="divide-y divide-line border-y border-line">{draft.lessons.map((lesson, index) => <li key={index} className="py-4"><fieldset className="grid min-w-0 items-end gap-3 sm:grid-cols-3 xl:grid-cols-7">
            <legend className="sr-only">{lesson.name || `${index + 1}. ders`}</legend>
            <Input label="Ders adı" maxLength={80} value={lesson.name} onChange={event => changeLesson(index, { name: event.target.value })} />
            {parts.map(key => <div key={key} className="min-w-0">{pick(fields[key], lesson[key], value => changeLesson(index, { [key]: value }), (key === 'blank' || key === 'net') && 'Dosyada yok')}</div>)}
            {lesson.blank === '' && <Input label="Soru sayısı" type="number" min={1} max={500} value={lesson.questions} onChange={event => changeLesson(index, { questions: event.target.value })} />}
            <Button icon={Trash2} aria-label={`${lesson.name || `${index + 1}. ders`} dersini kaldır`} onClick={() => change({ lessons: draft.lessons.filter((_, at) => at !== index) })}>Kaldır</Button>
          </fieldset></li>)}</ul>
          {draft.lessons.length < 30 && <Button icon={Plus} onClick={() => change({ lessons: [...draft.lessons, emptyLesson] })}>Ders ekle</Button>}
          <p className="text-sm text-ink-muted">Bu biçimde konu bilgisi yoktur. Sonuçlar dersin tamamı için kaydedilir. Net, doğru ve yanlıştan hesaplanır. Net sütununu da seçerseniz dosyadaki değerle karşılaştırılır.</p>
        </section>}
      <Input label="Düzenin adı" required maxLength={60} className="max-w-md" value={draft.name} onChange={event => change({ name: event.target.value })} help="Örneğin yayınevinin adı. Kayıtlı düzenler listesinde bu ad görünür." />
      {warning}
      <div className="flex flex-wrap justify-end gap-2">
        <Button onClick={onClose}>Vazgeç</Button>
        <Button type="submit" variant="primary">{busy ? 'Dosya okunuyor…' : 'Kaydet ve dosyayı oku'}</Button>
      </div>
    </fieldset>}
  </form>;
}

// Kurumun kaydettiği düzenler. Silmek yalnız yeni yüklemeleri etkiler, kayıtlı sonuçlar durur.
export function SavedLayouts() {
  const [rows, setRows] = useState([]);
  const [failed, setFailed] = useState(false);
  const [removing, setRemoving] = useState(null);
  useEffect(() => {
    const controller = new AbortController();
    api.get(url + '/layouts', { signal: controller.signal }).then(({ data }) => setRows(data)).catch(() => { if (!controller.signal.aborted) setFailed(true); });
    return () => controller.abort();
  }, []);

  async function remove() {
    try {
      await api.delete(`${url}/layouts/${removing.id}`);
    } catch (failure) {
      if (!(failure.response?.status < 500)) throw failure;
      return reasonOf(failure, 'Düzen silinemedi. Sayfayı yenileyin.');
    }
  }

  if (failed) return <p role="alert" className="text-sm font-medium text-danger">Kayıtlı dosya düzenleri alınamadı. Yükleme yine çalışır.</p>;
  if (!rows.length) return null;
  return <details className="text-sm"><summary className="focus-ring w-fit cursor-pointer rounded-control font-medium text-accent-text">Kayıtlı dosya düzenleri ({rows.length})</summary>
    <ul className="mt-2 divide-y divide-line border-y border-line">{rows.map(row => <li key={row.id} className="flex flex-wrap items-center justify-between gap-3 py-2">
      <span className="min-w-0 wrap-anywhere"><strong className="font-medium">{row.name}</strong> <span className="text-ink-muted tabular-nums">
        · {row.lessons ? `${row.lessons} ders yan yana` : 'her satır bir konu'} · {row.actor}, {formatDay(dayOf(row.updated_at), { day: 'numeric', month: 'long', year: 'numeric' })}</span></span>
      {row.removable && <Button icon={Trash2} aria-label={row.name + ' düzenini sil'} onClick={() => setRemoving(row)}>Sil</Button>}</li>)}</ul>
    {removing && <ConfirmDialog title={`${removing.name} düzeni silinsin mi?`} confirmLabel="Düzeni sil" onConfirm={remove} onClose={() => setRemoving(null)}
      onDone={() => setRows(list => list.filter(row => row.id !== removing.id))}>Bu düzendeki dosyalar için sütunları yeniden eşleştirmeniz gerekir. Kaydedilmiş deneme sonuçları silinmez.</ConfirmDialog>}
  </details>;
}
