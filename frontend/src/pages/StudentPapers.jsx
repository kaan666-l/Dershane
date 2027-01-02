import { useEffect, useRef, useState } from 'react';
import { FileUp } from 'lucide-react';
import Badge from '../components/Badge';
import Button from '../components/Button';
import Skeleton from '../components/Skeleton';
import api from '../services/api';
import { paperName, paperStates, pdfProblem } from '../services/papers';
import { reasonOf } from '../services/schoolLanguage';

const unsure = 'Kayıt doğrulanamadı. Pencereyi kapatıp yeniden açarak kontrol edin.';
const day = value => new Date(value).toLocaleDateString('tr-TR', { timeZone: 'Europe/Istanbul', dateStyle: 'medium' });
const quick = { timeout: 10000 };

// Müdür: öğrencinin teslim ettiği ve eksik belgeleri. onChange listedeki eksikleri yeniler.
export default function StudentPapers({ student, onChange }) {
  const [rows, setRows] = useState(null);
  const [version, setVersion] = useState(0);
  const [asking, setAsking] = useState(''); // Silinmesi onay bekleyen belgenin anahtarı.
  const [busy, setBusy] = useState('');
  const [error, setError] = useState('');
  const [message, setMessage] = useState('');
  const problem = useRef(null);
  const result = useRef(null);
  const base = '/papers/students/' + student.id;

  useEffect(() => {
    const controller = new AbortController();
    api.get(base, { signal: controller.signal }).then(({ data }) => { if (!controller.signal.aborted) setRows(data); })
      .catch(() => { if (!controller.signal.aborted) setError('Belgeler alınamadı.'); });
    return () => controller.abort();
  }, [base, version]);
  useEffect(() => { if (error) problem.current.focus(); }, [error]);
  useEffect(() => { if (message) result.current.focus(); }, [message]);

  async function run(key, request, done) {
    if (busy) return;
    setBusy(key);
    setError('');
    setMessage('');
    try {
      const { data } = await request();
      setRows(data);
      setAsking('');
      setMessage(done);
      onChange();
    } catch (err) {
      setError(reasonOf(err, unsure));
    } finally {
      setBusy('');
    }
  }

  function upload(event, row) {
    const file = event.target.files[0];
    event.target.value = ''; // Aynı dosya yeniden seçilebilsin.
    if (!file) return;
    const wrong = pdfProblem(file);
    setMessage('');
    if (wrong) return setError(wrong);
    run(row.kind, () => api.putForm(`${base}/${row.kind}/file`, { file }, { timeout: 90000 }), paperName(row) + ' yüklendi.');
  }

  async function open(row) {
    if (busy) return;
    setBusy(row.kind);
    setError('');
    setMessage('');
    try {
      const { data } = await api.get(`/papers/${row.paper_id}/file`, { responseType: 'blob', timeout: 90000 });
      const link = document.createElement('a');
      link.href = URL.createObjectURL(data);
      link.download = row.file.name;
      link.click();
      setTimeout(() => URL.revokeObjectURL(link.href), 1000);
    } catch (err) {
      setError(reasonOf(err, 'Belge açılamadı. Bağlantınızı kontrol edip tekrar deneyin.'));
    } finally {
      setBusy('');
    }
  }

  function card(row) {
    const [tone, label] = paperStates[row.state];
    const key = row.kind + row.term;
    const named = text => `${text} · ${paperName(row)}`;
    return <li key={key} className="flex flex-wrap items-start justify-between gap-3 py-3">
      <div className="min-w-0 flex-1 basis-56 space-y-1">
        <p className="wrap-anywhere font-medium">{paperName(row)}</p>
        <p className="flex flex-wrap items-center gap-1.5"><Badge tone={tone}>{label}</Badge>
          {row.at && <span className="text-ink-muted">{row.by}, {day(row.at)}</span>}</p>
        {row.file && <p className="wrap-anywhere text-ink-muted">{row.file.name}</p>}
      </div>
      {asking === key ? <div className="w-full space-y-3 rounded-control border border-line p-4">
        <p>{row.file ? 'Yüklenen dosya kalıcı olarak silinecek. Belge teslim alınmış görünmeye devam eder.'
          : row.asked ? 'Kayıt geri alınacak ve belge yeniden eksik görünecek.' : 'Bu belge artık istenmiyor. Kaydı kalıcı olarak silinecek.'}</p>
        <div className="flex flex-wrap justify-end gap-2">
          <Button aria-disabled={Boolean(busy)} onClick={() => { if (!busy) setAsking(''); }}>Vazgeç</Button>
          <Button variant="primary" aria-disabled={Boolean(busy)} onClick={() => run(row.kind, () => api.delete(`/papers/${row.paper_id}${row.file ? '/file' : ''}`, quick),
            row.file ? 'Dosya silindi.' : row.asked ? 'Kayıt geri alındı.' : 'Kayıt silindi.')}>{busy ? 'İşlem sürüyor…' : row.file ? 'Evet, dosyayı sil' : row.asked ? 'Evet, geri al' : 'Evet, sil'}</Button>
        </div>
      </div> : <div className="flex flex-wrap gap-2">
        {row.state === 'missing' && ['received', 'exempt'].map(state => <Button key={state} aria-disabled={Boolean(busy)} aria-label={named(paperStates[state][1])}
          onClick={() => run(row.kind, () => api.put(`${base}/${row.kind}`, { state }, quick), `${paperName(row)}: ${paperStates[state][1].toLocaleLowerCase('tr')}.`)}>{paperStates[state][1]}</Button>)}
        {row.asked && row.state !== 'exempt' && !row.file && !student.erased && <label className={'relative inline-flex min-h-9 cursor-pointer items-center gap-2 rounded-control border border-line-strong px-3 py-1.5 font-medium has-focus-visible:outline-2 has-focus-visible:outline-offset-2 has-focus-visible:outline-accent-text ' + (busy ? 'opacity-60' : '')}>
          <FileUp size={16} aria-hidden="true" />{busy === row.kind ? 'Yükleniyor…' : 'PDF yükle'}<span className="sr-only"> · {paperName(row)}</span>
          <input type="file" accept=".pdf,application/pdf" disabled={Boolean(busy)} onChange={event => upload(event, row)} className="sr-only" />
        </label>}
        {row.file && <Button aria-disabled={Boolean(busy)} aria-label={named('Dosyayı aç')} onClick={() => open(row)}>Dosyayı aç</Button>}
        {row.paper_id && <Button variant="quiet" aria-disabled={Boolean(busy)} aria-label={named(row.file ? 'Dosyayı sil' : row.asked ? 'Geri al' : 'Kaydı sil')}
          onClick={() => { if (!busy) { setAsking(key); setError(''); setMessage(''); } }}>{row.file ? 'Dosyayı sil' : row.asked ? 'Geri al' : 'Kaydı sil'}</Button>}
      </div>}
    </li>;
  }

  const now = rows?.filter(row => row.asked) || [];
  const before = rows?.filter(row => !row.asked) || [];
  return <section className="mt-6 space-y-3 border-t border-line pt-5 text-sm" aria-labelledby="student-papers">
    <h3 id="student-papers" className="font-semibold">Belgeler</h3>
    {error && <p ref={problem} tabIndex={-1} role="alert" className="focus-ring font-medium text-danger">{error}</p>}
    {message && <p ref={result} tabIndex={-1} role="status" className="focus-ring font-medium">{message}</p>}
    {!rows ? error ? <Button onClick={() => { setError(''); setVersion(value => value + 1); }}>Tekrar dene</Button> : <Skeleton className="h-20" /> : <>
      {now.length ? <ul className="divide-y divide-line">{now.map(card)}</ul>
        : <p>İstenen belge yok. Belgeleri Kurum Ayarları &gt; Öğrenci belgeleri bölümünde yazın.</p>}
      {before.length > 0 && <details className="rounded-control border border-line p-4">
        <summary className="focus-ring cursor-pointer font-medium">Önceki dönemler ve artık istenmeyenler ({before.length})</summary>
        <ul className="divide-y divide-line">{before.map(card)}</ul>
      </details>}
    </>}
  </section>;
}
