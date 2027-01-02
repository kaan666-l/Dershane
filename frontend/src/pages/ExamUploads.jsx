import { useEffect, useRef, useState } from 'react';
import { FileUp, TriangleAlert, Undo2 } from 'lucide-react';
import Badge from '../components/Badge';
import Button from '../components/Button';
import ConfirmDialog from '../components/ConfirmDialog';
import DataTable from '../components/DataTable';
import EmptyState from '../components/EmptyState';
import Input from '../components/Input';
import api from '../services/api';
import { formatDay } from '../services/calendarLayout';
import { dayOf, timeOf } from '../services/lessonWeek';
import { reasonOf } from '../services/schoolLanguage';

const url = '/guidance/exams/uploads';
const long = day => formatDay(day, { day: 'numeric', month: 'long', year: 'numeric' });
const moment = value => `${long(dayOf(value))} ${timeOf(value)}`;
const states = { live: ['good', 'Yayında'], corrected: ['plain', 'Düzeltildi'], withdrawn: ['bad', 'Geri alındı'] };

// Kaydedilen her dosya bir yüklemedir. Geri alınınca sonuçları birlikte kalkar, kaydı geçmişte durur.
export default function ExamUploads({ onCorrect }) {
  const [rows, setRows] = useState(null);
  const [failed, setFailed] = useState(false);
  const [version, setVersion] = useState(0);
  const [undoing, setUndoing] = useState(null); // { row, reason }
  const [message, setMessage] = useState('');
  const heading = useRef(null);
  useEffect(() => {
    const controller = new AbortController();
    setFailed(false);
    api.get(url, { signal: controller.signal }).then(({ data }) => {
      const corrected = new Set(data.map(row => row.corrects));
      setRows(data.map(row => ({ ...row, state: !row.withdrawn_at ? 'live' : corrected.has(row.id) ? 'corrected' : 'withdrawn' })));
    }).catch(() => { if (!controller.signal.aborted) setFailed(true); });
    return () => controller.abort();
  }, [version]);

  async function takeBack() {
    if (undoing.reason.trim().length < 3) return 'Neden geri alındığını yazın.';
    try {
      await api.post(`${url}/${undoing.row.id}/take-back`, { reason: undoing.reason.trim() }, { timeout: 15000 });
    } catch (failure) {
      if (!(failure.response?.status < 500)) throw failure;
      return reasonOf(failure, 'Yükleme geri alınamadı. Listeyi yenileyip yeniden deneyin.');
    }
  }

  const fileOf = row => row.file_name || (row.student ? `Tek öğrenci · ${row.student}` : 'Tek öğrenci');
  const columns = [
    { key: 'title', label: 'Deneme', value: row => row.title, render: row => <span className="wrap-anywhere">{row.title}<span className="block whitespace-nowrap font-normal tabular-nums text-ink-muted">{long(row.exam_date)}</span></span> },
    { key: 'file', label: 'Dosya', value: fileOf, render: row => <span className="block min-w-28 wrap-anywhere">{fileOf(row)}</span> },
    { key: 'students', label: 'Öğrenci', className: 'tabular-nums', value: row => row.students },
    { key: 'created', label: 'Yükleyen', value: row => -Date.parse(row.created_at), render: row => <>{row.actor}<span className="block whitespace-nowrap tabular-nums text-ink-muted">{moment(row.created_at)}</span></> },
    { key: 'state', label: 'Durum', value: row => states[row.state][1], render: row => <><Badge tone={states[row.state][0]}>{states[row.state][1]}</Badge>
      {row.withdrawn_at && <span className="mt-1 block wrap-anywhere">{row.reason}<span className="block tabular-nums text-ink-muted">{row.withdrawn_by}, {moment(row.withdrawn_at)}</span></span>}</> },
    { key: 'actions', label: 'İşlemler', render: row => row.state === 'live' && <span className="flex flex-wrap gap-2">
      {row.file_name && <Button icon={FileUp} aria-label={`Düzeltilmişini yükle · ${row.title}`} onClick={() => onCorrect(row)}>Düzeltilmişini yükle</Button>}
      <Button icon={Undo2} aria-label={`Geri al · ${row.title} · ${fileOf(row)}`} onClick={() => { setMessage(''); setUndoing({ row, reason: '' }); }}>Geri al</Button></span> },
  ];

  return <section aria-label="Yükleme geçmişi" className="space-y-4">
    <h2 ref={heading} tabIndex={-1} className="focus-ring font-semibold">Yükleme geçmişi</h2>
    <p className="max-w-3xl text-sm text-ink-muted">Hatalı bir dosyayı geri alırsanız yalnız o dosyanın sonuçları kalkar, diğer denemeler kalır. Gelişim özetleri ve başarı uyarıları kalan denemelerle yeniden hesaplanır. Bu geçmiş tutulmadan önce yüklenen denemeler listede yoktur.</p>
    <p role="status" className="text-sm font-medium text-emerald-700 empty:hidden in-[.scheme-dark]:text-emerald-300">{message}</p>
    {failed ? <EmptyState role="alert" icon={TriangleAlert} title="Geçmiş alınamadı" action={<Button onClick={() => setVersion(count => count + 1)}>Tekrar dene</Button>}>Bağlantınızı kontrol edin.</EmptyState>
      : <DataTable label="Deneme yüklemeleri" loading={!rows} rows={rows || []} sortBy="created" columns={columns} searchLabel="Deneme veya dosya ara"
        searchText={row => [row.title, fileOf(row), row.actor].join(' ')} emptyText="Henüz yükleme yok."
        filters={[{ key: 'state', label: 'Durum', value: row => states[row.state][1], options: Object.values(states).map(([, name]) => name) }]} />}
    {undoing && <ConfirmDialog title="Yüklemeyi geri al" confirmLabel="Sonuçları geri al" onConfirm={takeBack} onClose={() => { setUndoing(null); setVersion(count => count + 1); }}
      onDone={() => { setMessage(`${undoing.row.title} için ${undoing.row.students} öğrencinin sonucu geri alındı.`); heading.current?.focus(); }}>
      <p className="mb-3">{undoing.row.title}, {long(undoing.row.exam_date)}. {undoing.row.students} öğrencinin bu dosyadan gelen sonucu silinir. Öğrenci ve veliler artık görmez. Dosyayı yeniden yükleyebilirsiniz.</p>
      <Input label="Geri alma nedeni" rows={2} maxLength={300} required value={undoing.reason} help="Öğrenci adı yazmayın." onChange={event => setUndoing({ ...undoing, reason: event.target.value })} />
    </ConfirmDialog>}
  </section>;
}
