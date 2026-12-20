import { useEffect, useState } from 'react';
import { getAttendanceReport } from '../services/studySessionService';

const statuses = {
  present: ['Var', 'text-emerald-500'], late: ['Geç', 'text-amber-500'],
  absent: ['Yok', 'text-rose-500'], excused: ['İzinli', 'text-indigo-500'],
};

export default function AttendanceHistory({ childId, dark }) {
  const [records, setRecords] = useState(null);
  const [error, setError] = useState(false);
  const [version, setVersion] = useState(0);
  useEffect(() => {
    const controller = new AbortController();
    setRecords(null);
    setError(false);
    getAttendanceReport(childId, controller.signal).then(data => {
      if (!Array.isArray(data?.records) || data.records.some(row => !Object.hasOwn(statuses, row.status)) ||
          (childId && data.student_id !== childId)) throw new Error('Geçersiz yoklama yanıtı');
      if (!controller.signal.aborted) setRecords(data.records);
    }).catch(() => { if (!controller.signal.aborted) setError(true); });
    return () => controller.abort();
  }, [childId, version]);

  return (
    <section className={`rounded-3xl border p-6 space-y-5 ${dark ? 'bg-slate-900 border-slate-800' : 'bg-white border-slate-200'}`}>
      <header className="flex flex-wrap items-center justify-between gap-2">
        <h1 className="text-2xl font-bold">Devamsızlık Takibi</h1>
        <button className="rounded-lg px-4 py-2 bg-slate-500/10" onClick={() => setVersion(v => v + 1)}>Yenile</button>
      </header>
      {error ? <p role="alert">Yoklama alınamadı. Tekrar deneyin.</p> :
        !records ? <p>Yoklamalar yükleniyor…</p> :
        !records.length ? <p>Henüz işaretlenmiş etüt yoklaması yok.</p> : <>
          <div className="grid grid-cols-2 gap-3 md:grid-cols-4">
            {Object.entries(statuses).map(([key, [label, color]]) => (
              <div key={key} className="rounded-xl bg-slate-500/10 p-4">
                <span>{label}</span>
                <strong className={`block text-2xl ${color}`}>{records.filter(row => row.status === key).length}</strong>
              </div>
            ))}
          </div>
          <p className="text-sm opacity-75">Sayılar etüt adedidir. Geç gelenler katılmış sayılır. İzinli etütler devamsızlığa eklenmez.</p>
          <ul className="divide-y divide-slate-500/20">
            {records.map(row => <li key={row.session_id} className="flex items-center justify-between gap-3 py-3">
              <div><strong>{row.subject}</strong>
                <p className="text-sm opacity-75">{new Date(row.start_datetime).toLocaleString('tr-TR', {
                  timeZone: 'Europe/Istanbul', dateStyle: 'medium', timeStyle: 'short',
                })}</p>
              </div>
              <strong className={statuses[row.status][1]}>{statuses[row.status][0]}</strong>
            </li>)}
          </ul>
        </>}
    </section>
  );
}
