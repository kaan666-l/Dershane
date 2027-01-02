import { useEffect, useRef, useState } from 'react';
import { CalendarX, RefreshCw, TriangleAlert } from 'lucide-react';
import { bySubject, parseAttendance } from '../services/attendanceReport';
import { getAttendanceReport } from '../services/studySessionService';
import Button from '../components/Button';
import EmptyState from '../components/EmptyState';
import Input from '../components/Input';
import Segments from '../components/Segments';
import Skeleton from '../components/Skeleton';

const statuses = {
  present: ['Var', 'text-emerald-700 in-[.scheme-dark]:text-emerald-300'], late: ['Geç', 'text-amber-700 in-[.scheme-dark]:text-amber-300'],
  absent: ['Yok', 'text-rose-700 in-[.scheme-dark]:text-rose-300'], excused: ['İzinli', 'text-indigo-700 in-[.scheme-dark]:text-indigo-300'],
};
const none = { from: '', to: '', status: '' };
const istanbulDay = stamp => new Date(stamp).toLocaleDateString('sv-SE', { timeZone: 'Europe/Istanbul' });
const readable = day => day.split('-').reverse().join('.');

export default function AttendanceHistory({ childId, studentId }) {
  const [report, setReport] = useState(null);
  const [kind, setKind] = useState('');
  const { summary, skipped } = report || {};
  // Önce dersler gösterilir. Ders yoklaması hiç yoksa etütler açılır.
  const shown = kind || (report?.lessons?.length ? 'lesson' : 'study');
  const records = shown === 'lesson' ? report?.lessons : report?.records;
  const word = shown === 'lesson' ? 'ders' : 'etüt';
  const [error, setError] = useState(false);
  const [version, setVersion] = useState(0);
  const [filter, setFilter] = useState(none);
  const heading = useRef(null);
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

  // Tarih aralığı özeti ve listeyi, durum yalnız listeyi daraltır.
  const { from, to, status } = filter;
  const dated = from || to;
  const reversed = from && to && from > to;
  const inRange = (records || []).filter(row => {
    if (!dated) return true;
    if (!row.start_datetime) return false;
    const day = istanbulDay(row.start_datetime);
    return (!from || day >= from) && (!to || day <= to);
  });
  const listed = inRange.filter(row => !status || row.status === status);
  const undated = dated ? records?.filter(row => !row.start_datetime).length : 0;
  const scope = !dated ? 'Tüm tarihler' : from && to ? `${readable(from)} – ${readable(to)}`
    : from ? `${readable(from)} ve sonrası` : `${readable(to)} ve öncesi`;

  const change = event => setFilter({ ...filter, [event.target.name]: event.target.value });
  function clear() {
    setFilter(none);
    heading.current.focus();
  }

  return (
    <section className="space-y-5 rounded-panel border border-line bg-surface p-4 text-ink sm:p-6">
      <header className="flex flex-wrap items-center justify-between gap-2">
        <h1 ref={heading} tabIndex={-1} className="focus-ring text-title">Devamsızlık Takibi</h1>
        <Button icon={RefreshCw} onClick={() => setVersion(v => v + 1)}>Yenile</Button>
      </header>
      <p role="status" className="sr-only">{!report && !error && 'Yoklamalar yükleniyor…'}</p>
      {records && skipped > 0 && <p role="alert">{skipped} eski kaydın durumu doğrulanamadı. Sayılara eklenmedi.</p>}
      {error ? <EmptyState role="alert" icon={TriangleAlert} title="Yoklama alınamadı"
        action={<Button onClick={() => setVersion(v => v + 1)}>Tekrar dene</Button>}>Bağlantınızı kontrol edip tekrar deneyin.</EmptyState> :
        !report ? <div className="space-y-4"><Skeleton className="h-10 w-full" /><Skeleton className="h-32 w-full" /><Skeleton className="h-20 w-full" /></div> :
        summary ? <div className="space-y-2 rounded-panel border border-line p-4 tabular-nums">
          <p>Genel / Belirtilmemiş</p>
          <strong>Katıldığı etütler {summary.attended} · Devamsızlık {summary.absent}</strong>
          <p>Bu eski raporda tarih bazlı ayrıntı bulunmuyor.</p>
        </div> :
        <><Segments label="Yoklama türü" value={shown} options={[['lesson', 'Dersler'], ['study', 'Etüt ve görüşmeler']]}
          onChange={value => { setKind(value); setFilter(none); }} />
        {!records.length ? <EmptyState icon={CalendarX} title="Henüz yoklama yok">İşaretlenen {word} yoklamaları burada listelenir.</EmptyState> : <>
          <div role="group" aria-label="Yoklama filtresi" className="flex flex-wrap items-start gap-3">
            <Input label="Başlangıç tarihi" name="from" type="date" className="w-full sm:w-44" value={from} onChange={change} />
            <Input label="Bitiş tarihi" name="to" type="date" className="w-full sm:w-44" value={to} onChange={change}
              error={reversed && 'Bitiş tarihi başlangıçtan önce olamaz.'} />
            <Input label="Listelenen durum" name="status" className="w-full sm:w-44" value={status} onChange={change}>
              <option value="">Tümü</option>
              {Object.entries(statuses).map(([key, [label]]) => <option key={key} value={key}>{label}</option>)}
            </Input>
            {(dated || status) && <div className="sm:pt-6"><Button variant="quiet" onClick={clear}>Filtreleri temizle</Button></div>}
          </div>
          {undated > 0 && <p className="text-sm text-ink-muted">Tarihi belirtilmemiş {undated} kayıt, tarih seçiliyken gösterilmez ve sayılmaz.</p>}
          {!inRange.length ? <EmptyState icon={CalendarX} title="Bu tarihlerde yoklama yok">Tarih aralığını değiştirin veya filtreleri temizleyin.</EmptyState> : <>
            <div className="space-y-1">
              <h2 className="font-semibold tabular-nums">Özet · {scope} · {inRange.length} {word}</h2>
              <p className="text-sm text-ink-muted">Özet seçilen tarihlerdeki bütün durumları sayar. Durum seçimi yalnız alttaki listeyi daraltır.
                Geç gelenler katılmış sayılır. İzinli kayıtlar devamsızlığa eklenmez.</p>
            </div>
            <div className="grid grid-cols-2 gap-3 md:grid-cols-4">
              {Object.entries(statuses).map(([key, [label, color]]) => (
                <div key={key} className="rounded-panel border border-line p-4">
                  <span>{label}</span>
                  <strong className={`block text-2xl tabular-nums ${color}`}>{inRange.filter(row => row.status === key).length}</strong>
                </div>
              ))}
            </div>
            <div className="overflow-x-auto rounded-panel border border-line">
              <table className="w-full text-sm text-right tabular-nums">
                <caption className="p-3 text-left text-base font-semibold sm:p-4">Ders bazlı devamsızlık · {scope}</caption>
                <thead className="border-y border-line text-ink-muted"><tr><th scope="col" className="p-2 text-left sm:p-3">Ders</th>
                  {Object.entries(statuses).map(([key, [label]]) => <th key={key} scope="col" className="p-2 sm:p-3">{label}</th>)}
                </tr></thead>
                <tbody className="divide-y divide-line">{bySubject(inRange).map(group => <tr key={group.subject}>
                  <th scope="row" className="wrap-anywhere p-2 text-left sm:p-3">{group.subject}</th>
                  {Object.keys(statuses).map(key => <td key={key} className={key === 'absent' ? 'p-2 font-bold text-rose-700 in-[.scheme-dark]:text-rose-300 sm:p-3' : 'p-2 sm:p-3'}>{group[key]}</td>)}
                </tr>)}</tbody>
              </table>
            </div>
            <h2 className="font-semibold tabular-nums">{shown === 'lesson' ? 'Ders' : 'Etüt'} kayıtları · <span role="status">{status ? statuses[status][0] + ' · ' : ''}{listed.length} kayıt</span></h2>
            {!listed.length ? <p className="text-sm text-ink-muted">Bu tarihlerde seçilen durumda kayıt yok.</p> :
              <ul className="divide-y divide-line">
                {listed.map(row => <li key={row.session_id} className="flex items-center justify-between gap-3 py-3">
                  <div className="min-w-0"><strong className="wrap-anywhere">{row.subject}</strong>
                    <p className="text-sm tabular-nums text-ink-muted">{row.start_datetime ? new Date(row.start_datetime).toLocaleString('tr-TR', {
                      timeZone: 'Europe/Istanbul', dateStyle: 'medium', timeStyle: 'short',
                    }) : 'Tarih belirtilmemiş'}</p>
                  </div>
                  <strong className={statuses[row.status][1]}>{statuses[row.status][0]}</strong>
                </li>)}
              </ul>}
          </>}
        </>}</>}
    </section>
  );
}
