import { useEffect, useState } from 'react';
import { BellRing } from 'lucide-react';
import Badge from '../components/Badge';
import Button from '../components/Button';
import ConfirmDialog from '../components/ConfirmDialog';
import api from '../services/api';
import { dayName, dayOf, spanOf, timeOf } from '../services/lessonWeek';
import { reasonOf } from '../services/schoolLanguage';

const url = '/study-sessions/waiting';
const unsure = 'İşlemin sonucu doğrulanamadı. Tekrar denemeden önce sayfayı yenileyin.';
const failure = (error, text) => error.response?.status < 500 ? reasonOf(error, text) : unsure;
export const deadline = moment => `${dayName(dayOf(moment))} ${timeOf(moment)}`;

// Öğrencinin sırada olduğu saatler. Ayrılan saat en üstte durur ve süresi yazılır.
export function MyWaits({ version, onChanged }) {
  const [rows, setRows] = useState([]);
  const [failed, setFailed] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const [leaving, setLeaving] = useState(null);

  useEffect(() => {
    const controller = new AbortController();
    api.get(url, { signal: controller.signal }).then(({ data }) => { setRows(data); setFailed(false); })
      .catch(() => { if (!controller.signal.aborted) setFailed(true); });
    return () => controller.abort();
  }, [version]);

  async function accept(row) {
    if (busy) return;
    setBusy(true);
    setError('');
    try {
      await api.post(`${url}/${row.id}/accept`, null, { timeout: 15000 });
      onChanged('Talep kaydedildi. Koç onayından sonra programınızda görünecek.');
    } catch (problem) {
      setError(failure(problem, 'Saat alınamadı. Sayfayı yenileyip tekrar deneyin.'));
    } finally {
      setBusy(false);
    }
  }

  if (failed) return <p role="alert" className="text-sm font-medium text-danger">Sırada olduğunuz saatler alınamadı. Sayfayı yenileyin.</p>;
  if (!rows.length) return null;
  const sorted = [...rows].sort((a, b) => Boolean(b.offered_until) - Boolean(a.offered_until));
  return <section aria-labelledby="sira" className="space-y-2 rounded-panel border border-line bg-surface p-4">
    {leaving && <ConfirmDialog title={leaving.offered_until ? 'Ayrılan saatten vazgeç' : 'Sıradan çık'} confirmLabel={leaving.offered_until ? 'Vazgeç ve sırayı ver' : 'Sıradan çık'}
      onClose={() => setLeaving(null)} onDone={() => onChanged(leaving.offered_until ? 'Saat sıradaki öğrenciye geçti.' : 'Sıradan çıktınız.')} onConfirm={async () => {
        try {
          await api.delete(`${url}/${leaving.id}`, { timeout: 15000 });
        } catch (problem) {
          if (!(problem.response?.status < 500)) throw problem;
          return reasonOf(problem, 'Sıradan çıkılamadı. Sayfayı yenileyin.');
        }
      }}>{`${leaving.teacher} · ${dayName(dayOf(leaving.start_datetime))} ${spanOf(leaving)}. Yeniden girerseniz sıranın sonuna yazılırsınız.`}</ConfirmDialog>}
    <h2 id="sira" className="font-semibold">Sırada olduğunuz saatler</h2>
    {error && <p role="alert" className="text-sm font-medium text-danger">{error}</p>}
    <ul className="divide-y divide-line">{sorted.map(row => <li key={row.id} className="flex flex-wrap items-center gap-x-4 gap-y-2 py-2 text-sm">
      <div className="min-w-0 grow wrap-anywhere">
        <p><strong>{row.subject}</strong> · {row.teacher} · <span className="tabular-nums">{dayName(dayOf(row.start_datetime))} {spanOf(row)}</span></p>
        {row.offered_until ? <p className="mt-1 flex items-center gap-1.5 font-medium text-accent-text"><BellRing size={16} aria-hidden="true" className="shrink-0" />Saat boşaldı. {deadline(row.offered_until)} saatine kadar sizin için ayrıldı.</p>
          : <p className="mt-1 text-ink-muted">{row.place}. sıradasınız. Saat boşalınca haber verilir.</p>}
      </div>
      <div className="flex flex-wrap gap-2">
        {row.offered_until && <Button variant="primary" aria-disabled={busy} onClick={() => accept(row)}>Saati al</Button>}
        <Button aria-disabled={busy} aria-label={`${row.offered_until ? 'Vazgeç' : 'Sıradan çık'} · ${row.subject}, ${deadline(row.start_datetime)}`} onClick={() => { if (!busy) setLeaving(row); }}>{row.offered_until ? 'Vazgeç' : 'Sıradan çık'}</Button>
      </div>
    </li>)}</ul>
  </section>;
}

// Öğretmenin o gün başka öğrencide olan saatleri. Saatin kimde olduğu gösterilmez.
export function TakenHours({ teacher, day, version, subjectOf, onJoined }) {
  const [asked, setAsked] = useState(0);
  const [rows, setRows] = useState(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');

  useEffect(() => {
    if (!asked) return;
    const controller = new AbortController();
    api.get(url + '/hours', { params: { teacher_id: teacher, day }, signal: controller.signal }).then(({ data }) => { setRows(data); setError(''); })
      .catch(() => { if (!controller.signal.aborted) setError('Dolu saatler alınamadı. Tekrar deneyin.'); });
    return () => controller.abort();
  }, [asked, version, teacher, day]);

  async function join(row) {
    if (busy) return;
    const subject = subjectOf();
    if (!subject) return setError('Sıraya girmek için önce ders adını yazın.');
    setBusy(true);
    setError('');
    try {
      await api.post(url, { teacher_id: teacher, subject, start_datetime: row.start_datetime }, { timeout: 15000 });
      onJoined('Sıraya girdiniz. Saat boşalınca size haber verilir.');
    } catch (problem) {
      setError(failure(problem, 'Sıraya girilemedi. Saatleri yenileyip tekrar deneyin.'));
    } finally {
      setBusy(false);
    }
  }

  return <div className="space-y-2 text-sm">
    <Button onClick={() => setAsked(count => count + 1)}>{rows ? 'Dolu saatleri yenile' : 'Dolu saatleri göster'}</Button>
    {error && <p role="alert" className="font-medium text-danger">{error}</p>}
    {rows && !rows.length && <p role="status">Seçilen günde sıraya girilebilecek dolu saat yok.</p>}
    {rows?.length > 0 && <ul aria-label="Dolu saatler" className="divide-y divide-line rounded-control border border-line px-3">{rows.map(row => <li key={row.start_datetime} className="flex flex-wrap items-center gap-x-3 gap-y-1 py-2">
      <span className="font-semibold tabular-nums">{spanOf(row)}</span>
      <span className="text-ink-muted">{row.waiting ? `${row.waiting} kişi sırada` : 'Sırada kimse yok'}</span>
      <span className="ml-auto">{row.mine ? <Badge tone="accent">Sıradasınız</Badge>
        : <Button aria-disabled={busy} aria-label={`${spanOf(row)} için sıraya gir`} onClick={() => join(row)}>Sıraya gir</Button>}</span>
    </li>)}</ul>}
  </div>;
}

// Müdür hangi saatin ne kadar istendiğini ve sırayı görür.
export function WaitingLines({ version, onDay }) {
  const [rows, setRows] = useState([]);
  useEffect(() => {
    const controller = new AbortController();
    api.get(url + '/lines', { signal: controller.signal }).then(({ data }) => setRows(data)).catch(() => { if (!controller.signal.aborted) setRows(null); });
    return () => controller.abort();
  }, [version]);
  if (rows && !rows.length) return null;
  return <section aria-labelledby="bekleme" className="space-y-2 rounded-panel border border-line bg-surface p-3 text-sm print:hidden">
    <h2 id="bekleme" className="font-semibold">Bekleme listesi</h2>
    {!rows ? <p role="alert">Bekleme listesi alınamadı. Sayfayı yenileyin.</p> : <ul className="divide-y divide-line">{rows.map(row => <li key={row.teacher + row.start_datetime} className="space-y-1 py-2 wrap-anywhere">
      <button type="button" className="focus-ring rounded-control text-left font-medium text-accent-text tabular-nums" onClick={() => onDay(dayOf(row.start_datetime))}>{dayName(dayOf(row.start_datetime))} {spanOf(row)}</button>
      <p className="text-ink-muted">{row.teacher}</p>
      <ol className="list-inside list-decimal">{row.students.map((item, index) => <li key={index}>{item.student} · {item.subject}
        {item.offered_until && <span className="block text-ink-muted">{deadline(item.offered_until)} saatine kadar ayrıldı</span>}</li>)}</ol>
    </li>)}</ul>}
  </section>;
}
