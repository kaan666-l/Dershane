import { useEffect, useRef, useState } from 'react';
import Badge from '../components/Badge';
import Button from '../components/Button';
import Input from '../components/Input';
import Skeleton from '../components/Skeleton';
import api from '../services/api';
import { fileNames, waitingSteps } from '../services/enrolment';
import { reasonOf } from '../services/schoolLanguage';

const states = { waiting: ['warn', 'Bekliyor'], done: ['good', 'Yapıldı'], skipped: ['plain', 'Gerekmiyor'] };
const unsure = 'Kayıt doğrulanamadı. Pencereyi kapatıp yeniden açarak kontrol edin.';
const day = (shift = 0) => new Date(Date.now() + shift * 86400000).toLocaleDateString('en-CA', { timeZone: 'Europe/Istanbul' });
const dated = value => new Date(value.length === 10 ? value + 'T12:00' : value).toLocaleDateString('tr-TR', { timeZone: 'Europe/Istanbul', dateStyle: 'medium' });

// Müdür: öğrencinin kayıt ve ayrılma dosyaları. onChange listedeki bekleyenleri yeniler.
export default function EnrolmentFiles({ student, onChange }) {
  const [files, setFiles] = useState(null);
  const [version, setVersion] = useState(0);
  const [open, setOpen] = useState(''); // 'join', 'leave', 'date-…' veya 'end-…'
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const [message, setMessage] = useState('');
  const problem = useRef(null);
  const result = useRef(null);
  const base = '/enrolments/students/' + student.id;

  useEffect(() => {
    const controller = new AbortController();
    api.get(base, { signal: controller.signal }).then(({ data }) => { if (!controller.signal.aborted) setFiles(data); })
      .catch(() => { if (!controller.signal.aborted) setError('Kayıt ve ayrılma dosyası alınamadı.'); });
    return () => controller.abort();
  }, [base, version]);
  useEffect(() => { if (error) problem.current.focus(); }, [error]);
  useEffect(() => { if (message) result.current.focus(); }, [message]);

  const show = next => { setOpen(next); setError(''); setMessage(''); };

  async function save(request, done = '') {
    if (busy) return;
    setBusy(true);
    setError('');
    setMessage('');
    try {
      const { data } = await request();
      if (data) setFiles(data);
      else setVersion(value => value + 1);
      setOpen('');
      setMessage(done);
      onChange();
    } catch (err) {
      setError(reasonOf(err, unsure));
    } finally {
      setBusy(false);
    }
  }

  function saveDate(event, file) {
    event.preventDefault();
    const input = event.currentTarget.elements.on_date;
    if (!input.value) return setError('Günü seçin.');
    if (!input.validity.valid) return setError('Gün bugünden en çok bir yıl uzak olabilir.');
    const on_date = input.value;
    return file ? save(() => api.put(`/enrolments/${file.id}/date`, { on_date }, { timeout: 10000 }), 'Gün kaydedildi.')
      : save(() => api.post(base, { kind: open, on_date }, { timeout: 10000 }), fileNames[open] + ' dosyası açıldı.');
  }
  const dateForm = (label, file) => <form onSubmit={event => saveDate(event, file)} noValidate className="space-y-4 rounded-control border border-line p-4">
    <Input label={label} name="on_date" type="date" required min={day(-365)} max={day(365)} defaultValue={file?.on_date || day()} disabled={busy} />
    <div className="flex flex-wrap justify-end gap-2">
      <Button aria-disabled={busy} onClick={() => { if (!busy) show(''); }}>Vazgeç</Button>
      <Button type="submit" variant="primary" aria-disabled={busy}>{busy ? 'Kaydediliyor…' : file ? 'Günü kaydet' : 'Dosyayı aç'}</Button>
    </div>
  </form>;

  const working = kind => files?.some(file => file.kind === kind && !file.finished_at);
  return <section className="mt-6 space-y-4 border-t border-line pt-5 text-sm" aria-labelledby="enrolment-files">
    <div className="flex flex-wrap items-center justify-between gap-2">
      <h3 id="enrolment-files" className="font-semibold">Kayıt ve ayrılma dosyası</h3>
      {files && !open && !student.erased && <span className="flex flex-wrap gap-2">{Object.entries(fileNames).filter(([kind]) => !working(kind)).map(([kind, name]) =>
        <Button key={kind} onClick={() => show(kind)}>{name} dosyası aç</Button>)}</span>}
    </div>
    {error && <p ref={problem} tabIndex={-1} role="alert" className="focus-ring font-medium text-danger">{error}</p>}
    {message && <p ref={result} tabIndex={-1} role="status" className="focus-ring font-medium">{message}</p>}
    {fileNames[open] && dateForm(fileNames[open] + ' günü')}
    {!files ? error ? <Button onClick={() => { setError(''); setVersion(value => value + 1); }}>Tekrar dene</Button> : <Skeleton className="h-20" />
      : !files.length && !open && <p>Dosya açılmadı.</p>}
    {files?.map((file, i) => <details key={file.id} open={!file.finished_at || !i} className="rounded-control border border-line">
      <summary className="focus-ring cursor-pointer rounded-control p-4 font-medium">{fileNames[file.kind]} · {dated(file.on_date)}{' '}
        <Badge tone={file.finished_at ? 'good' : 'warn'}>{file.finished_at ? 'Tamamlandı' : waitingSteps(file) + ' işlem bekliyor'}</Badge></summary>
      <div className="space-y-4 px-4 pb-4">
        <ol className="divide-y divide-line">{file.steps.map((step, n) => <li key={n} className="flex flex-wrap items-start justify-between gap-3 py-3">
          <div className="min-w-0 flex-1 basis-64 space-y-1">
            <p className="font-medium wrap-anywhere">{step.title}</p>
            {step.source && <p className="text-ink-muted wrap-anywhere">{step.source}</p>}
            <p className="flex flex-wrap items-center gap-1.5"><Badge tone={states[step.state][0]}>{states[step.state][1]}</Badge>
              {step.official && <Badge>Resmî sisteme girilir</Badge>}
              {step.by && <span className="text-ink-muted">{step.by}, {dated(step.at)}</span>}</p>
          </div>
          <div className="flex flex-wrap gap-2">{step.state === 'waiting' ? <>
            <Button aria-disabled={busy} aria-label={'Yapıldı · ' + step.title}
              onClick={() => save(() => api.put(`/enrolments/${file.id}/steps/${n}`, { state: 'done' }, { timeout: 10000 }))}>Yapıldı</Button>
            <Button aria-disabled={busy} aria-label={'Gerekmiyor · ' + step.title}
              onClick={() => save(() => api.put(`/enrolments/${file.id}/steps/${n}`, { state: 'skipped' }, { timeout: 10000 }))}>Gerekmiyor</Button>
          </> : <Button variant="quiet" aria-disabled={busy} aria-label={'Geri al · ' + step.title}
            onClick={() => save(() => api.put(`/enrolments/${file.id}/steps/${n}`, { state: 'waiting' }, { timeout: 10000 }))}>Geri al</Button>}</div>
        </li>)}</ol>
        {open === 'date-' + file.id ? dateForm(fileNames[file.kind] + ' günü', file)
          : open === 'end-' + file.id ? <div className="space-y-3 rounded-control border border-line p-4">
            <p>Bu dosya yanlışlıkla açıldıysa silin. Hiçbir işlemi yapılmadığı için geride kayıt kalmaz.</p>
            <div className="flex flex-wrap justify-end gap-2">
              <Button aria-disabled={busy} onClick={() => { if (!busy) show(''); }}>Vazgeç</Button>
              <Button variant="primary" aria-disabled={busy} onClick={() => save(() => api.delete('/enrolments/' + file.id, { timeout: 10000 }), 'Dosya silindi.')}>
                {busy ? 'Siliniyor…' : 'Evet, dosyayı sil'}</Button>
            </div>
          </div> : !open && <div className="flex flex-wrap gap-2">
            <Button onClick={() => show('date-' + file.id)}>Günü düzelt</Button>
            {waitingSteps(file) === file.steps.length && <Button onClick={() => show('end-' + file.id)}>Dosyayı sil</Button>}
          </div>}
      </div>
    </details>)}
  </section>;
}
