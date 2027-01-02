import { useEffect, useState } from 'react';
import { CalendarX, Printer } from 'lucide-react';
import Button from '../components/Button';
import EmptyState from '../components/EmptyState';
import Input from '../components/Input';
import Skeleton from '../components/Skeleton';
import { reasonOf } from '../services/schoolLanguage';
import { getBlankRolls } from '../services/studySessionService';

const zone = { timeZone: 'Europe/Istanbul' };
const time = value => new Date(value).toLocaleTimeString('tr-TR', { ...zone, hour: '2-digit', minute: '2-digit' });
const dated = value => new Date(value + 'T12:00').toLocaleDateString('tr-TR', { day: 'numeric', month: 'long', year: 'numeric', weekday: 'long' });
const cell = 'border border-line-strong px-2 py-1.5 text-left align-top font-normal print:px-1';

// Uygulama açılmadığında elle doldurulacak boş yoklama listeleri. Önceden basılır, her sınıf ve gün ayrı kâğıttadır.
export default function PaperRolls({ day, me, manager }) {
  const [start, setStart] = useState(day);
  const [days, setDays] = useState(7);
  const [room, setRoom] = useState('');
  const [sheets, setSheets] = useState(null);
  const [error, setError] = useState('');
  useEffect(() => {
    const controller = new AbortController();
    setSheets(null);
    setError('');
    getBlankRolls(start, days, controller.signal).then(data => { if (!controller.signal.aborted) setSheets(data); })
      .catch(err => { if (!controller.signal.aborted) setError(reasonOf(err, 'Listeler alınamadı. Sayfayı yenileyin.')); });
    return () => controller.abort();
  }, [start, days]);

  const rooms = [...new Set(sheets?.map(({ classroom }) => classroom))];
  const shown = (sheets || []).filter(({ classroom }) => !rooms.includes(room) || classroom === room);
  return <div className="space-y-4">
    <div className="grid items-start gap-3 rounded-panel border border-line bg-surface p-4 sm:grid-cols-2 xl:grid-cols-4 print:hidden">
      <p className="text-sm leading-6 sm:col-span-full">Uygulama veya internet kesilirse yoklamayı bu kâğıtlara alın. Listeyi her hafta önceden yazdırıp sınıf dosyasına koyun.
        Kesinti bitince Dersler bölümünde o günü seçip işaretleri girin, sonra kâğıdı imha edin.</p>
      <Input label="Başlangıç günü" type="date" value={start} onChange={e => { if (e.target.value) setStart(e.target.value); }} />
      <Input label="Süre" value={days} onChange={e => setDays(Number(e.target.value))}>
        <option value={1}>Yalnız bu gün</option>
        <option value={7}>7 gün</option>
      </Input>
      <Input label="Sınıf" value={rooms.includes(room) ? room : ''} onChange={e => setRoom(e.target.value)}>
        <option value="">Tüm sınıflar</option>
        {rooms.map(name => <option key={name}>{name}</option>)}
      </Input>
      <div className="sm:pt-6"><Button variant="primary" icon={Printer} disabled={!shown.length} onClick={() => window.print()}>Yazdır ({shown.length} sayfa)</Button></div>
      {!me.support && <p className="text-sm sm:col-span-full"><strong>Destek sorumlusu belirlenmedi.</strong> {manager
        ? 'Kurum Ayarları > Kurum kimliği bölümünde adını ve telefonunu yazın, listelerin altında basılır.' : 'Müdürünüz Kurum Ayarları bölümünden yazabilir.'}</p>}
    </div>
    {error ? <p role="alert" className="text-sm font-medium text-danger">{error}</p> : !sheets ? <Skeleton className="h-64" />
      : !shown.length && <EmptyState icon={CalendarX} title="Bu günlerde basılacak ders yok">Tatil ve izin günleri listeye girmez. Başka bir gün seçin.</EmptyState>}
    {shown.map((sheet, i) => <article key={sheet.day + sheet.classroom} aria-label={`${sheet.classroom}, ${dated(sheet.day)}`}
      className={'space-y-3 rounded-panel border border-line bg-surface p-4 text-sm print:border-0 print:p-0 ' + (i ? 'print:break-before-page' : '')}>
      <h2 className="text-base font-semibold">{sheet.classroom} · {dated(sheet.day)}</h2>
      <p>+ Var &nbsp; G Geç &nbsp; Y Yok &nbsp; İ İzinli</p>
      <div className="overflow-x-auto"><table className="w-full border-collapse tabular-nums print:table-fixed print:text-xs">
        <thead><tr><th scope="col" className={cell + ' print:w-10'}>No</th><th scope="col" className={cell + ' min-w-40 print:w-36 print:min-w-0'}>Öğrenci</th>
          {sheet.hours.map(hour => <th key={hour.start_datetime + hour.teacher} scope="col" className={cell + ' min-w-24 wrap-anywhere print:min-w-0'}>
            {time(hour.start_datetime)}–{time(hour.end_datetime)}<span className="block">{hour.subject}</span><span className="block text-ink-muted">{hour.teacher}</span></th>)}</tr></thead>
        <tbody>{sheet.students.map((student, n) => <tr key={n}>
          <td className={cell}>{student.number || n + 1}</td><th scope="row" className={cell + ' wrap-anywhere'}>{student.name}</th>
          {sheet.hours.map(hour => <td key={hour.start_datetime + hour.teacher} className={cell} />)}</tr>)}</tbody>
      </table></div>
      <p>Dolduran: …………………………… &nbsp; İmza: ………………… {me.support && <>&nbsp; Uygulama açılmıyorsa: <strong>{me.support}, {me.support_phone}</strong></>}</p>
    </article>)}
  </div>;
}
