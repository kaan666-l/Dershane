import { useEffect, useState } from 'react';
import Skeleton from '../components/Skeleton';
import api from '../services/api';
import { outcomes } from '../services/terms';

const day = value => new Date(value).toLocaleDateString('tr-TR', { timeZone: 'Europe/Istanbul', dateStyle: 'medium' });

// Müdür: öğrencinin şimdiki ve önceki sınıfları.
export default function ClassHistory({ student }) {
  const [rows, setRows] = useState(null);
  const [error, setError] = useState('');

  useEffect(() => {
    const controller = new AbortController();
    api.get(`/users/${student.id}/classes`, { signal: controller.signal }).then(({ data }) => { if (!controller.signal.aborted) setRows(data); })
      .catch(() => { if (!controller.signal.aborted) setError('Bulunduğu sınıflar alınamadı. Pencereyi kapatıp yeniden açın.'); });
    return () => controller.abort();
  }, [student.id]);

  return <section className="mt-6 space-y-3 border-t border-line pt-5 text-sm" aria-labelledby="class-history">
    <h3 id="class-history" className="font-semibold">Bulunduğu sınıflar</h3>
    {error ? <p role="alert" className="font-medium text-danger">{error}</p> : !rows ? <Skeleton className="h-10" /> :
      !rows.length ? <p>Hesabı, sınıf geçmişi tutulmadan önce kapatılmış.</p> :
        <ol className="space-y-2">{rows.map(row => <li key={row.ended_at || 'now'} className="grid gap-x-4 sm:grid-cols-[10rem_1fr]">
          <span className="wrap-anywhere font-medium">{row.class_name || 'Sınıfı yok'}</span>
          <span className="tabular-nums text-ink-muted">{day(row.started_at)} – {row.ended_at ? `${day(row.ended_at)} · ${outcomes[row.outcome]}` : 'sürüyor'}</span>
        </li>)}</ol>}
  </section>;
}
