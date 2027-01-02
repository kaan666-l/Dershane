import { useEffect, useState } from 'react';
import Badge from '../components/Badge';
import Button from '../components/Button';
import DataTable from '../components/DataTable';
import api from '../services/api';

const columns = [
  { key: 'student', label: 'Öğrenci', value: row => row.student },
  { key: 'grade', label: 'Sınıf', className: 'tabular-nums', value: row => row.class_branch },
  { key: 'titles', label: 'Eksik belgeler', value: row => row.titles.length, render: row => row.titles.join(', ') },
];
const filters = [
  { key: 'paper', label: 'Belge', value: row => row.titles },
  { key: 'grade', label: 'Sınıf', value: row => row.class_branch || 'Belirtilmemiş' },
];

// Müdür: eksik belgesi olan öğrenciler. Eksik yoksa hiç görünmez.
export default function MissingPapers({ students, version, onOpen }) {
  const [rows, setRows] = useState([]);
  const [failed, setFailed] = useState(false);
  useEffect(() => {
    const controller = new AbortController();
    api.get('/papers/missing', { signal: controller.signal }).then(({ data }) => {
      if (controller.signal.aborted) return;
      setRows(data.map(row => ({ ...row, id: row.student_id })));
      setFailed(false);
    }).catch(() => { if (!controller.signal.aborted) setFailed(true); });
    return () => controller.abort();
  }, [students, version]);

  const warning = failed && <p role="alert" className="text-sm font-medium text-danger">Eksik belgeler alınamadı. Sayfayı yenileyin.</p>;
  if (!rows.length) return warning;
  return <details className="rounded-panel border border-line bg-surface p-4 sm:p-6">
    <summary className="focus-ring cursor-pointer rounded-control font-semibold">Eksik belgesi olan öğrenciler <Badge tone="warn">{rows.length}</Badge></summary>
    <div className="mt-4 space-y-4">
      {warning}
      <DataTable label="Eksik belgesi olan öğrenciler" rows={rows} filters={filters} searchLabel="Eksik belgelerde ara" searchHelp="Öğrenci, sınıf veya belge yazın."
        searchText={row => [row.student, row.class_branch, ...row.titles].join(' ')} emptyText="Eksik belge yok."
        columns={[...columns, { key: 'actions', label: 'İşlemler', className: 'whitespace-nowrap', render: row => <Button aria-label={`Belgeleri aç · ${row.student}`}
          onClick={() => onOpen(students.find(({ id }) => id === row.student_id))}>Belgeleri aç</Button> }]} />
    </div>
  </details>;
}
