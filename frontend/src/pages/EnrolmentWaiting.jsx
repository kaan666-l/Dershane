import { useEffect, useRef, useState } from 'react';
import Badge from '../components/Badge';
import Button from '../components/Button';
import DataTable from '../components/DataTable';
import api from '../services/api';
import { fileNames } from '../services/enrolment';
import { reasonOf } from '../services/schoolLanguage';

const place = row => row.official ? 'Resmî sisteme girilecek' : 'Kurumda yapılacak';
const dated = value => new Date(value + 'T12:00').toLocaleDateString('tr-TR', { dateStyle: 'medium' });
const filters = [
  { key: 'place', label: 'Nerede', value: place, options: ['Resmî sisteme girilecek', 'Kurumda yapılacak'] },
  { key: 'kind', label: 'Dosya', value: row => fileNames[row.kind], options: Object.values(fileNames) },
];

// Müdür: bütün öğrencilerin bekleyen kayıt ve ayrılma işlemleri. Bekleyen yoksa hiç görünmez.
export default function EnrolmentWaiting({ students, version, onOpen }) {
  const [rows, setRows] = useState([]);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const title = useRef(null);
  useEffect(() => {
    const controller = new AbortController();
    api.get('/enrolments/waiting', { signal: controller.signal }).then(({ data }) => {
      if (controller.signal.aborted) return;
      setRows(data.map(row => ({ ...row, id: `${row.file_id}-${row.number}` })));
      setError('');
    }).catch(() => { if (!controller.signal.aborted) setError('Bekleyen kayıt işlemleri alınamadı. Sayfayı yenileyin.'); });
    return () => controller.abort();
  }, [students, version]); // Öğrenci eklenince, aktarılınca veya ayrılınca dosya kendiliğinden açılır.

  async function finish(row) {
    if (busy) return;
    setBusy(true);
    setError('');
    try {
      await api.put(`/enrolments/${row.file_id}/steps/${row.number}`, { state: 'done' }, { timeout: 10000 });
      setRows(found => found.filter(other => other.id !== row.id));
      title.current?.focus();
    } catch (err) {
      setError(reasonOf(err, 'Kayıt doğrulanamadı. Sayfayı yenileyip kontrol edin.'));
    } finally {
      setBusy(false);
    }
  }

  const columns = [
    { key: 'student', label: 'Öğrenci', value: row => row.student },
    { key: 'grade', label: 'Sınıf', className: 'tabular-nums', value: row => row.class_branch },
    { key: 'kind', label: 'Dosya', className: 'whitespace-nowrap', value: row => row.on_date,
      render: row => `${fileNames[row.kind]} · ${dated(row.on_date)}` },
    { key: 'title', label: 'İşlem', value: row => row.title,
      render: row => <span className="space-y-1">{row.title}{row.official && <span className="block"><Badge>Resmî sisteme girilir</Badge></span>}</span> },
    { key: 'actions', label: 'İşlemler', className: 'whitespace-nowrap', render: row => <span className="inline-flex flex-wrap justify-end gap-2">
      <Button aria-disabled={busy} aria-label={`Yapıldı · ${row.student} · ${row.title}`} onClick={() => finish(row)}>Yapıldı</Button>
      <Button aria-label={`Dosyayı aç · ${row.student} · ${row.title}`} onClick={() => onOpen(students.find(({ id }) => id === row.student_id))}>Dosyayı aç</Button>
    </span> },
  ];
  if (!rows.length) return error && <p role="alert" className="text-sm font-medium text-danger">{error}</p>;
  return <details className="rounded-panel border border-line bg-surface p-4 sm:p-6">
    <summary ref={title} className="focus-ring cursor-pointer rounded-control font-semibold">Bekleyen kayıt ve ayrılma işlemleri{' '}
      <Badge tone="warn">{rows.length}</Badge></summary>
    <div className="mt-4 space-y-4">
      {error && <p role="alert" className="text-sm font-medium text-danger">{error}</p>}
      <DataTable label="Bekleyen kayıt ve ayrılma işlemleri" rows={rows} columns={columns} filters={filters} searchLabel="Öğrenci veya işlem ara"
        searchHelp="Ad, sınıf veya işlem yazın." searchText={row => [row.student, row.class_branch, row.title].join(' ')} emptyText="Bekleyen işlem yok." />
    </div>
  </details>;
}
