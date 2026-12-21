import { useEffect, useState } from 'react';
import { bySubject, parseAttendance } from '../services/attendanceReport';
import { getAttendanceReport } from '../services/studySessionService';

const statuses = {
  present: ['Var', 'text-emerald-700 in-[.scheme-dark]:text-emerald-300'], late: ['Geç', 'text-amber-700 in-[.scheme-dark]:text-amber-300'],
  absent: ['Yok', 'text-rose-700 in-[.scheme-dark]:text-rose-300'], excused: ['İzinli', 'text-indigo-700 in-[.scheme-dark]:text-indigo-300'],
};

export default function AttendanceHistory({ childId, studentId, dark }) {
  const [report, setReport] = useState(null);
  const { summary, records, skipped } = report || {};
  const [error, setError] = useState(false);
  const [version, setVersion] = useState(0);
  useEffect(() => {
    const controller = new AbortController();
    setReport(null);
    setError(false);
    getAttendanceReport(childId, controller.signal).then(data => {
      if (controller.signal.aborted) return;
      setReport(parseAttendance(data, studentId, Boolean(childId)));
    }).catch(() => { if (!controller.signal.aborted) setError(true); });
    return () => controller.abort();
  }, [childId, studentId, version]);

  return (
    <section className={`rounded-3xl border p-6 space-y-5 ${dark ? 'bg-slate-900 border-slate-800' : 'bg-white border-slate-200'}`}>
      <header className="flex flex-wrap items-center justify-between gap-2">
        <h1 className="text-2xl font-bold">Devamsızlık Takibi</h1>
        <button className="rounded-lg px-4 py-2 bg-slate-500/10" onClick={() => setVersion(v => v + 1)}>Yenile</button>
      </header>
      {records && skipped > 0 && <p role="alert">{skipped} eski kaydın durumu doğrulanamadı. Sayılara eklenmedi.</p>}
      {error ? <p role="alert">Yoklama alınamadı. Tekrar deneyin.</p> :
        !report ? <p>Yoklamalar yükleniyor…</p> :
        summary ? <div className="space-y-2 rounded-xl bg-slate-500/10 p-4">
          <p>Genel / Belirtilmemiş</p>
          <strong>Katıldığı etütler {summary.attended} · Devamsızlık {summary.absent}</strong>
          <p>Bu eski raporda tarih bazlı ayrıntı bulunmuyor.</p>
        </div> :
        !records.length ? <p>Henüz işaretlenmiş etüt yoklaması yok.</p> : <>
          <div className="overflow-x-auto rounded-xl border border-slate-500/20">
            <table className="w-full text-sm text-right tabular-nums">
              <caption className="text-left p-4 text-base font-bold">Ders bazlı devamsızlık</caption>
              <thead className="bg-slate-500/10"><tr><th className="text-left p-3">Ders</th>
                {Object.entries(statuses).map(([key, [label]]) => <th key={key} className="p-3">{label}</th>)}
              </tr></thead>
              <tbody>{bySubject(records).map(group => <tr key={group.subject} className="border-t border-slate-500/15">
                <th scope="row" className="p-3 text-left">{group.subject}</th>
                {Object.keys(statuses).map(key => <td key={key} className={key === 'absent' ? 'p-3 font-bold text-rose-700 in-[.scheme-dark]:text-rose-300' : 'p-3'}>{group[key]}</td>)}
              </tr>)}</tbody>
            </table>
          </div>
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
                <p className="text-sm opacity-75">{row.start_datetime ? new Date(row.start_datetime).toLocaleString('tr-TR', {
                  timeZone: 'Europe/Istanbul', dateStyle: 'medium', timeStyle: 'short',
                }) : 'Tarih belirtilmemiş'}</p>
              </div>
              <strong className={statuses[row.status][1]}>{statuses[row.status][0]}</strong>
            </li>)}
          </ul>
        </>}
    </section>
  );
}
