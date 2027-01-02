import { useEffect, useRef, useState } from 'react';
import { ChevronDown, Columns2, Download, FileText, X } from 'lucide-react';
import Modal from '../components/Modal';
import api from '../services/api';
import { reasonOf } from '../services/schoolLanguage';

const action = 'inline-flex items-center gap-1.5 rounded-lg px-3 py-2 text-sm font-medium bg-indigo-500/10 text-indigo-700 in-[.scheme-dark]:text-indigo-300 hover:bg-indigo-500/20 disabled:opacity-65';
const statusNames = { PENDING: 'Bekliyor', COMPLETED: 'Tamamlandı', MISSING: 'Eksik' };
const date = value => new Date(value).toLocaleString('tr-TR', { timeZone: 'Europe/Istanbul' });
const size = bytes => bytes < 1048576 ? Math.ceil(bytes / 1024) + ' KB' : (bytes / 1048576).toFixed(1) + ' MB';

export function PdfInput({ file, onChange, disabled }) {
  const [error, setError] = useState('');
  const input = useRef(null);
  function choose(event) {
    const selected = event.target.files[0];
    event.target.value = '';
    if (!selected) return;
    const message = !/\.pdf$/i.test(selected.name) || selected.type !== 'application/pdf'
      ? 'Yalnızca PDF dosyası seçin.' : selected.size > 10 * 1024 * 1024
        ? 'PDF en fazla 10 MB olabilir.' : selected.size === 0 ? 'Dosya boş.' : '';
    event.target.setCustomValidity(message);
    setError(message);
    onChange(message ? null : selected);
  }
  return (
    <div className="flex flex-wrap gap-2 items-center text-sm">
      <label className={action + ' cursor-pointer focus-within:ring-2'}>
        <FileText size={16} />{file ? 'PDF değiştir' : 'PDF seç'}
        <input ref={input} className="sr-only" type="file" accept=".pdf,application/pdf" disabled={disabled} onChange={choose} />
      </label>
      {file ? <>
        <span className="break-all">{file.name} · {size(file.size)}</span>
        <button className={action} type="button" disabled={disabled} onClick={() => onChange(null)}>Kaldır</button>
      </> : <span className="text-xs opacity-70">En fazla 10 MB</span>}
      {error && <>
        <span role="alert" className="text-rose-700 in-[.scheme-dark]:text-rose-300">{error}</span>
        <button type="button" className={action} onClick={() => {
          input.current.setCustomValidity('');
          setError('');
        }}>Seçimi temizle</button>
      </>}
    </div>
  );
}

export function Pdf({ file, url }) {
  const [preview, setPreview] = useState('');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const dialog = useRef(null);
  const request = useRef(null);
  useEffect(() => () => request.current?.abort(), []);
  useEffect(() => {
    if (!preview) return;
    dialog.current.showModal();
    return () => URL.revokeObjectURL(preview);
  }, [preview]);

  async function open(save) {
    setBusy(true);
    setError('');
    const controller = new AbortController();
    request.current = controller;
    try {
      const { data } = await api.get(url, { responseType: 'blob', signal: controller.signal });
      if (controller.signal.aborted) return;
      if (data.type !== 'application/pdf') throw new Error();
      const href = URL.createObjectURL(data);
      if (save) {
        const link = document.createElement('a');
        link.href = href;
        link.download = file.name;
        link.click();
        setTimeout(() => URL.revokeObjectURL(href), 1000);
      } else setPreview(href);
    } catch (err) {
      if (!controller.signal.aborted) setError(reasonOf(err, 'PDF açılamadı. Sayfayı yenileyip tekrar deneyin.'));
    } finally {
      setBusy(false);
    }
  }
  return (
    <div className="flex flex-wrap gap-2 items-center text-sm">
      <span className="break-all">{file.name} · {size(file.size)}</span>
      <button className={action} disabled={busy} onClick={() => open(false)}>Aç</button>
      <button className={action} disabled={busy} onClick={() => open(true)}><Download size={15} />İndir</button>
      {error && <span role="alert">{error}</span>}
      {preview && <dialog ref={dialog} onClose={() => setPreview('')} aria-label="PDF önizleme"
        className="m-auto w-11/12 max-w-5xl rounded-2xl bg-slate-900 text-white backdrop:bg-black/60">
        <div className="flex items-center justify-between p-3">
          <a className="underline break-all" download={file.name} href={preview}>{file.name} indir</a>
          <button aria-label="Kapat" onClick={() => dialog.current.close()}><X /></button>
        </div>
        <iframe title={file.name} src={preview + '#view=FitH'} className="w-full h-[75vh]" />
      </dialog>}
    </div>
  );
}

function PdfPane({ title, url }) {
  const [href, setHref] = useState('');
  const [failed, setFailed] = useState('');
  useEffect(() => {
    const controller = new AbortController();
    let created;
    api.get(url, { responseType: 'blob', signal: controller.signal }).then(({ data }) => {
      if (controller.signal.aborted) return;
      if (data.type !== 'application/pdf') throw new Error('PDF bekleniyordu.');
      created = URL.createObjectURL(data);
      setHref(created);
    }).catch(err => { if (!controller.signal.aborted) setFailed(reasonOf(err, 'PDF açılamadı. Pencereyi kapatıp tekrar deneyin.')); });
    return () => {
      controller.abort();
      if (created) URL.revokeObjectURL(created);
    };
  }, [url]);
  return <section aria-label={title} className="min-w-0 space-y-2">
    <h3 className="text-sm font-semibold">{title}</h3>
    {failed ? <p role="alert" className="text-sm">{failed}</p>
      : href ? <iframe title={title} src={href + '#view=FitH'} className="h-[45vh] w-full rounded-control border border-line lg:h-[60vh]" />
      : <p role="status" className="text-sm">PDF yükleniyor…</p>}
  </section>;
}

// Ödev ekiyle öğrencinin teslimini yan yana açar, dar ekranda alt alta dizer.
function CompareDialog({ row, attachmentUrl, onReview, onClose }) {
  return <Modal title={row.student_name + ' · teslim inceleme'} wide="full" onClose={onClose}>
    <div className="mb-4 grid gap-4 lg:grid-cols-2">
      <PdfPane title="Ödev eki" url={attachmentUrl} />
      <PdfPane title="Öğrenci teslimi" url={'/homeworks/submissions/' + row.submission_id + '/file'} />
    </div>
    <Delivery row={row} onReview={onReview} />
  </Modal>;
}

function FileEditor({ url, remove, onSaved, label }) {
  const [file, setFile] = useState(null);
  const [saving, setSaving] = useState(false);
  const [message, setMessage] = useState('');
  async function save() {
    setSaving(true);
    setMessage('');
    try {
      const result = file ? await api.putForm(url, { file }) : await api.delete(url);
      onSaved(result.data);
      setFile(null);
      setMessage(file ? 'Dosya kaydedildi.' : 'Ek kaldırıldı.');
    } catch (error) {
      setMessage(reasonOf(error, 'İşlem başarısız. Lütfen yeniden deneyin.'));
    } finally {
      setSaving(false);
    }
  }
  return (
    <div className="flex flex-wrap items-center gap-2 print:hidden">
      <PdfInput file={file} disabled={saving} onChange={next => { setFile(next); setMessage(''); }} />
      {(file || remove) && <button className={action} disabled={saving} onClick={save}>
        {saving ? 'Kaydediliyor…' : file ? label : 'Eki kaldır'}
      </button>}
      <span role="status" className="text-sm">{message}</span>
    </div>
  );
}

function Delivery({ row, onSubmit, onReview }) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const path = '/homeworks/submissions/' + row.submission_id;
  const [draft, setDraft] = useState(null);
  const [saved, setSaved] = useState(false);
  const statusText = row.status === 'PENDING' && row.delivery ? 'İnceleme bekliyor' : statusNames[row.status] || 'Belirtilmedi';
  async function review() {
    const status = draft;
    if (!status || status === row.status || busy) return;
    setBusy(true);
    setError('');
    try {
      const { data } = await api.patch(path, { status });
      onReview({ status: data.new_status });
      setDraft(null);
      setSaved(true);
    } catch {
      setError('Durum kaydedilemedi.');
    } finally {
      setBusy(false);
    }
  }
  return (
    <div className="space-y-2 text-sm">
      <div className="flex flex-wrap gap-3 items-center">
        <span>{row.submitted_at ? 'Teslim · ' + date(row.submitted_at) : 'Dosya teslim edilmedi'}</span>
        {onReview ? <><strong className="hidden print:inline">{statusText}</strong><select className="border rounded-lg p-2 bg-transparent" aria-label={row.student_name + ' durumu'}
          disabled={busy} value={draft ?? row.status} onChange={e => { setDraft(e.target.value); setSaved(false); setError(''); }}>
          {Object.entries(statusNames).map(([key, text]) => <option className="text-slate-900" key={key} value={key}>{key === 'PENDING' && row.delivery ? 'İnceleme bekliyor' : text}</option>)}
        </select>
          <button type="button" className={action} disabled={busy || !draft || draft === row.status} onClick={review}>
            {busy ? 'Kaydediliyor…' : 'Kaydet'}
          </button>
          {saved && <span role="status" className="text-emerald-700 in-[.scheme-dark]:text-emerald-300">Durum kaydedildi.</span>}
        </> : <strong>{statusText}</strong>}
        {error && <span role="alert">{error}</span>}
      </div>
      {row.delivery && <Pdf url={path + '/file'} file={row.delivery} />}
      {onSubmit && <FileEditor url={path + '/file'} onSaved={onSubmit} label={row.delivery ? 'Teslimi değiştir' : 'Teslim et'} />}
    </div>
  );
}

export function StudentHomeworks({ rows, onSubmit }) {
  return <section className="space-y-4">
    <h1 className="text-xl font-bold">Ödevler ve Teslim Süreleri</h1>
    {rows.map(row => <article key={row.submission_id} className="rounded-2xl border border-slate-500/30 p-5 space-y-3">
      <div className="flex flex-wrap justify-between gap-2">
        <h2 className="font-bold">{row.homework_title}</h2>
        <span className="text-sm">Son teslim · {date(row.due_date)}</span>
      </div>
      <p className="whitespace-pre-wrap">{row.homework_description}</p>
      {row.attachment && <Pdf file={row.attachment} url={'/homeworks/' + row.homework_id + '/attachment'} />}
      <h3 className="font-semibold border-t border-slate-500/30 pt-3">Öğrenci teslimi</h3>
      <Delivery row={row} onSubmit={onSubmit} />
    </article>)}
  </section>;
}

function HomeworkDetail({ homework, editable, onChange }) {
  const base = '/homeworks/' + homework.id;
  const [rows, setRows] = useState(null);
  const [error, setError] = useState(false);
  useEffect(() => {
    const controller = new AbortController();
    api.get(base + '/submissions', { signal: controller.signal })
      .then(({ data }) => setRows(data))
      .catch(() => { if (!controller.signal.aborted) setError(true); });
    return () => controller.abort();
  }, [base]);
  const [comparing, setComparing] = useState(null);
  const compared = comparing && rows?.find(row => row.submission_id === comparing);
  const review = (id, change) => setRows(prev => prev.map(row => row.submission_id === id ? { ...row, ...change } : row));

  return <div className="space-y-3 px-5 pb-5">
    <p className="whitespace-pre-wrap">{homework.description}</p>
    {homework.attachment && <Pdf file={homework.attachment} url={base + '/attachment'} />}
    {editable && <FileEditor url={base + '/attachment'} remove={!!homework.attachment}
      label={homework.attachment ? 'Eki değiştir' : 'Ek yükle'} onSaved={onChange} />}
    {error ? <p role="alert">Teslim listesi alınamadı.</p> : !rows ? <p>Yükleniyor…</p> : <>
      <h3 className="font-semibold">Öğrenci teslimleri · {rows.filter(r => r.delivery).length}/{rows.length} PDF</h3>
      {rows.map(row => <div key={row.submission_id} className="border-t border-slate-500/30 pt-3 flex flex-wrap gap-3 justify-between">
        <strong>{row.student_name}</strong>
        <div className="space-y-2">
          <Delivery row={row} onReview={change => review(row.submission_id, change)} />
          {row.delivery && homework.attachment && <button type="button" className={action} onClick={() => setComparing(row.submission_id)}>
            <Columns2 size={16} />Yan yana incele</button>}
        </div>
      </div>)}
      {compared && <CompareDialog row={compared} attachmentUrl={base + '/attachment'}
        onReview={change => review(compared.submission_id, change)} onClose={() => setComparing(null)} />}
    </>}
  </div>;
}

export function HomeworkList({ homeworks, me, onChange }) {
  const [open, setOpen] = useState(null);
  return <div className="space-y-3">
    {homeworks.map(hw => <article key={hw.id} className="rounded-2xl border border-slate-500/30">
      <button aria-expanded={open === hw.id} onClick={() => setOpen(open === hw.id ? null : hw.id)}
        className="print-keep w-full text-left p-5 flex items-center gap-3 flex-wrap hover:bg-indigo-500/5">
        <ChevronDown size={18} className={open === hw.id ? 'rotate-180' : ''} />
        <strong className="grow">{hw.title}</strong>
        {hw.attachment && <span className="text-xs font-bold text-indigo-700 in-[.scheme-dark]:text-indigo-300">PDF</span>}
        <span className="text-sm">Son teslim · {date(hw.due_date)}</span>
      </button>
      {open === hw.id && <HomeworkDetail homework={hw} editable={me.role === 'MUDUR' || hw.teacher_id === me.id}
        onChange={onChange} />}
    </article>)}
  </div>;
}
