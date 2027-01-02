import { useEffect, useRef, useState } from 'react';
import { CalendarX2, ChevronLeft, ChevronRight, RefreshCw, TriangleAlert } from 'lucide-react';
import Badge from '../components/Badge';
import Button from '../components/Button';
import EmptyState from '../components/EmptyState';
import Input from '../components/Input';
import Skeleton from '../components/Skeleton';
import api from '../services/api';
import { addDays, formatDay, today, weekStart } from '../services/calendarLayout';
import { dayName, dayOf, daysOf, roomsOf, spanOf, stateOf, weekName } from '../services/lessonWeek';
import { getAssignmentOptions } from '../services/studySessionService';
import LessonChange from './LessonChange';

const SHOWN = 5;

// İzinli öğretmene denk gelen ve henüz karara bağlanmamış dersler, etütler ve görüşmeler.
function Waiting({ data, onChoose, openCalendar }) {
  const [all, setAll] = useState(false);
  const rows = all ? data.lessons : data.lessons.slice(0, SHOWN);
  return <section aria-labelledby="bekleyen-dersler" className="space-y-3 rounded-panel border border-line bg-surface p-4 print:hidden">
    <h2 id="bekleyen-dersler" className="flex items-center gap-2 font-semibold"><TriangleAlert size={18} aria-hidden="true" className="shrink-0" />Öğretmeni izinli, karar bekliyor</h2>
    {data.lessons.length > 0 && <ul className="divide-y divide-line">{rows.map(hour => <li key={hour.id} className="flex flex-wrap items-center gap-x-4 gap-y-2 py-2 text-sm">
      <span className="min-w-0 grow wrap-anywhere"><strong>{hour.classroom} · {hour.subject}</strong> · {hour.teacher}<br />
        <span className="tabular-nums text-ink-muted">{dayName(hour.day)} {spanOf(hour)}</span></span>
      <Button onClick={() => onChoose(hour)} aria-label={`${hour.classroom} ${hour.subject}, ${dayName(hour.day)}, karar ver`}>Karar ver</Button>
    </li>)}</ul>}
    {data.lessons.length > rows.length && <Button variant="quiet" onClick={() => setAll(true)}>{data.lessons.length - rows.length} ders daha göster</Button>}
    {data.studies.length > 0 && <div className="flex flex-wrap items-center gap-x-4 gap-y-2 text-sm">
      <p className="min-w-0 grow wrap-anywhere">{data.studies.length} etüt veya görüşme de izne denk geliyor. İlki {data.studies[0].teacher}, {dayName(dayOf(data.studies[0].start_datetime))} {spanOf(data.studies[0])}.</p>
      <Button onClick={() => openCalendar(dayOf(data.studies[0].start_datetime))}>Takvimde aç</Button>
    </div>}
  </section>;
}

// Haftanın gerçekte yapılacak dersleri. Müdür dışında herkes dersin yalnız son hâlini görür.
export default function LessonWeek({ me, childId, openCalendar }) {
  const manager = me.role === 'MUDUR';
  const [day, setDay] = useState(today);
  const [data, setData] = useState(null);
  const [version, setVersion] = useState(0);
  const [room, setRoom] = useState('');
  const [chosen, setChosen] = useState(null);
  const [message, setMessage] = useState('');
  const heading = useRef(null);
  const first = weekStart(day);

  useEffect(() => {
    const controller = new AbortController();
    const signal = controller.signal;
    setData(null);
    Promise.all([
      api.get('/class-schedules/week', { params: { day: first, student_id: childId || undefined }, signal }),
      manager && api.get('/class-schedules/affected', { signal }),
      manager && getAssignmentOptions(signal),
    ]).then(([week, waiting, options]) => setData({ ...week.data, waiting: waiting?.data, teachers: options?.teachers })).catch(() => { if (!signal.aborted) setData(false); });
    return () => controller.abort();
  }, [first, childId, manager, version]);

  function go(count) {
    setMessage('');
    setDay(addDays(first, count));
  }

  function done() {
    setMessage('Ders değiştirildi.');
    setVersion(value => value + 1);
    heading.current?.focus();
  }

  const rooms = data ? roomsOf(data.hours) : [];
  const shownRoom = rooms.some(([id]) => id === room) ? room : '';
  return <div className="space-y-4">
    {chosen && data && <LessonChange hour={chosen} teachers={data.teachers} onClose={() => setChosen(null)} onDone={done} />}
    {message && <p role="status" className="rounded-control bg-accent-soft p-3 text-sm">{message}</p>}
    {data?.waiting && data.waiting.lessons.length + data.waiting.studies.length > 0 && <Waiting data={data.waiting} onChoose={setChosen} openCalendar={openCalendar} />}
    <div className="flex flex-wrap items-end justify-between gap-3">
      <h2 ref={heading} tabIndex={-1} className="focus-ring text-lg font-semibold tabular-nums">{weekName(first)}</h2>
      <div className="flex flex-wrap items-end gap-2 print:hidden">
        {manager && rooms.length > 1 && <Input label="Sınıf" className="w-40" value={shownRoom} onChange={event => setRoom(event.target.value)}>
          <option value="">Tüm sınıflar</option>
          {rooms.map(([id, name]) => <option key={id} value={id}>{name}</option>)}
        </Input>}
        <Button icon={ChevronLeft} aria-label="Önceki hafta" onClick={() => go(-7)} />
        {first !== weekStart(today()) && <Button onClick={() => { setMessage(''); setDay(today()); }}>Bu hafta</Button>}
        <Button icon={ChevronRight} aria-label="Sonraki hafta" onClick={() => go(7)} />
      </div>
    </div>
    {data === null ? <div className="space-y-3"><p role="status" className="sr-only">Haftanın dersleri yükleniyor…</p>{[1, 2, 3].map(row => <Skeleton key={row} className="h-16" />)}</div> : !data ? <EmptyState icon={TriangleAlert} role="alert" title="Haftanın dersleri alınamadı"
      action={<Button icon={RefreshCw} onClick={() => setVersion(value => value + 1)}>Yeniden dene</Button>}>Bağlantınızı kontrol edip yeniden deneyin.</EmptyState>
      : !data.hours.length && !data.notes.length ? <EmptyState icon={CalendarX2} title="Bu hafta ders yok">{manager ? 'Dersler Sabit program bölümünden eklenir.' : 'Başka bir haftaya bakabilirsiniz.'}</EmptyState>
        : <ol className="divide-y divide-line rounded-panel border border-line bg-surface">{daysOf(data, shownRoom).map(entry => <li key={entry.day}
          aria-current={entry.day === today() ? 'date' : undefined} className="grid gap-3 p-4 md:grid-cols-[9rem_1fr]">
          <div><h3 className="font-semibold">{formatDay(entry.day, { weekday: 'long' })}</h3>
            <p className="text-sm text-ink-muted">{formatDay(entry.day, { day: 'numeric', month: 'long' })}{entry.day === today() && ' · bugün'}</p></div>
          <div className="min-w-0 space-y-3 text-sm">
            {entry.notes.map(note => <p key={note} className="text-ink-muted">{note}</p>)}
            {!entry.hours.length && !entry.notes.length && <p className="text-ink-muted">Ders yok.</p>}
            {entry.hours.map(hour => {
              const state = stateOf(hour);
              const over = ['cancelled', 'left'].includes(hour.state);
              return <div key={hour.id} className="flex flex-wrap items-center gap-x-4 gap-y-1">
                <span className={'font-semibold tabular-nums ' + (over ? 'text-ink-muted line-through' : '')}>{spanOf(hour)}</span>
                <span className="min-w-0 wrap-anywhere"><strong>{hour.subject}</strong> · {hour.classroom}{me.role !== 'OGRETMEN' && ` · ${hour.teacher}`}</span>
                {state && <span className="min-w-0 wrap-anywhere"><Badge tone={state[0]}>{state[1]}</Badge>{state[2] && <span className="ml-2 text-ink-muted">{state[2]}</span>}</span>}
                {manager && <button type="button" onClick={() => { setMessage(''); setChosen(hour); }} aria-label={`Değiştir · ${hour.subject}, ${hour.classroom}, ${dayName(hour.day)} ${spanOf(hour)}`}
                  className="focus-ring ml-auto rounded-control px-2 py-1 text-accent-text hover:bg-accent-soft print:hidden">Değiştir</button>}
              </div>;
            })}
          </div>
        </li>)}</ol>}
  </div>;
}
