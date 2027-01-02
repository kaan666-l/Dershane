import { useEffect, useRef, useState } from 'react';
import { ChevronLeft, ChevronRight, CircleCheck, Plus, Search, TriangleAlert, UserCheck } from 'lucide-react';
import Badge from '../components/Badge';
import Button from '../components/Button';
import ConfirmDialog from '../components/ConfirmDialog';
import EmptyState from '../components/EmptyState';
import Input from '../components/Input';
import Modal from '../components/Modal';
import Skeleton from '../components/Skeleton';
import api from '../services/api';
import { addDays, addMonths, cardLines, clock, dropTime, formatDay, freeBlocks, hourRange, layoutDay, matches, minutes, monthDays, moveKey,
  moveState, range, stamp, today, toTime, upcoming, weekday, weekdays, weekStart } from '../services/calendarLayout';
import { DEMO_NAME, demoLessons } from '../services/demoSchedule';
import { reasonOf } from '../services/schoolLanguage';
import StudyAssignment from './StudyAssignment';
import { WaitingLines } from './StudyWaits';

// 40 dakikalık kart dört satır taşır: saat ve durum, ders, öğretmen, katılımcı ve salon.
const HOUR = 104;
const LANE = 124;
const GUTTER = 104;
const views = [['week', 'Haftalık'], ['day', 'Günlük'], ['month', 'Aylık'], ['teachers', 'Öğretmen Matrisi']];
const tones = {
  confirmed: 'border-blue-600 bg-blue-50 text-blue-950 in-[.scheme-dark]:bg-blue-950 in-[.scheme-dark]:text-blue-100',
  pending: 'border-amber-500 bg-amber-50 text-amber-950 in-[.scheme-dark]:bg-amber-950 in-[.scheme-dark]:text-amber-100',
  completed: 'border-slate-500 bg-slate-100 text-slate-800 in-[.scheme-dark]:bg-slate-800 in-[.scheme-dark]:text-slate-100',
  lesson: 'border-slate-400 bg-surface text-ink',
  demo: 'border-dashed border-slate-400 bg-canvas text-ink-muted',
};
const stateNames = { confirmed: 'Onaylı', pending: 'Onay bekliyor', completed: 'Yoklama alındı', lesson: 'Haftalık ders', demo: 'Örnek ders' };
const layerNames = [['confirmed', 'Onaylı etüt ve görüşme'], ['pending', 'Bekleyen talep'], ['lesson', 'Haftalık ders'], ['free', 'Müsait saat']];
const swatches = { confirmed: 'bg-blue-600', pending: 'bg-amber-500', lesson: 'bg-slate-400', free: 'bg-emerald-500' };
const shortStates = { confirmed: 'Onaylı', pending: 'Bekliyor', completed: 'Alındı', lesson: 'Ders', demo: 'Örnek' };
const freeTone = 'border-emerald-600 bg-emerald-50 text-emerald-900 in-[.scheme-dark]:bg-emerald-950 in-[.scheme-dark]:text-emerald-100';
const checkTones = {
  same: 'border-line-strong bg-surface text-ink', loading: 'border-line-strong bg-surface text-ink',
  free: freeTone,
  blocked: 'border-rose-600 bg-rose-50 text-rose-900 in-[.scheme-dark]:bg-rose-950 in-[.scheme-dark]:text-rose-100',
  failed: 'border-amber-500 bg-amber-50 text-amber-950 in-[.scheme-dark]:bg-amber-950 in-[.scheme-dark]:text-amber-100',
};

function audience(item) {
  if (item.students.length === 1) return item.students[0].name;
  if (item.students.length) {
    const classes = [...new Set(item.students.map(student => student.class_branch))];
    return `${classes.length === 1 && classes[0] ? classes[0] + ', ' : ''}${item.students.length} öğrenci`;
  }
  return item.kind === 'demo' ? '12-A' : item.kind === 'lesson' ? `${item.people} kayıtlı öğrenci` : 'Öğrenci yok';
}
const describe = item => [`${item.start}–${item.end}`, item.subject, item.topic, item.teacher, audience(item), item.room, stateNames[item.state], item.blocked]
  .filter(Boolean).join(', ');

/*
 * Taşıma hedefini kısa bir beklemeyle sunucuya sorar. Hedef değişince önceki istek iptal edilir, geç gelen yanıt yok sayılır.
 * Sonuç yalnız önizlemedir, kesin denetimi sunucu kaydederken kilit altında yapar.
 */
function useMoveCheck(item, day, start) {
  const [result, setResult] = useState(null);
  const [attempt, setAttempt] = useState(0);
  const state = item && moveState(item, day, start, result);
  const id = item?.id;
  const expected = item?.start_datetime;
  const end = state && state.tone !== 'same' ? state.end : undefined;
  useEffect(() => {
    setResult(null);
    if (!end) return;
    const controller = new AbortController();
    const key = moveKey(id, expected, day, start);
    const timer = setTimeout(() => {
      api.get(`/study-sessions/${id}/move-check`, { signal: controller.signal, timeout: 10000,
        params: { expected_start: expected, start_datetime: stamp(day, start), end_datetime: stamp(day, end) } })
        .then(({ data }) => { if (!controller.signal.aborted) setResult({ ...data, key }); })
        .catch(() => { if (!controller.signal.aborted) setResult({ key, failed: true }); });
    }, 250);
    return () => { clearTimeout(timer); controller.abort(); };
  }, [id, expected, day, start, end, attempt]);
  return [state, () => setAttempt(value => value + 1)];
}

function EventCard({ item, lines = 4, onOpen, onDrag }) {
  const demo = item.kind === 'demo';
  const title = [item.subject, item.topic].filter(Boolean).join(' · ');
  const time = <span className="shrink-0 font-semibold tabular-nums">{item.start}–{item.end}</span>;
  const heading = <span className="flex gap-1">{time}
    <span className={'ml-auto min-w-0 truncate font-medium ' + (item.blocked ? 'text-danger' : '')}>{item.blocked ? 'Yapılmaz' : shortStates[item.state]}</span></span>;
  const place = [item.teacher, audience(item), item.room].filter(Boolean).join(' · ');
  // Kısa kartta sığan satırlar gösterilir. Tüm bilgi erişilebilir adda ve ayrıntı penceresindedir.
  const content = lines === 1 ? <span className="flex gap-1">{time}<span className="min-w-0 truncate font-medium">{title}</span></span>
    : lines === 2 ? <><span className="flex gap-1">{time}<span className="min-w-0 truncate font-medium">{title}</span></span><span className="block truncate">{place}</span></>
    : lines === 3 ? <>{heading}<span className="block truncate font-medium">{title}</span><span className="block truncate">{place}</span></>
    : <>{heading}
      <span className="block truncate font-medium">{title}</span>
      <span className="block truncate">{item.teacher}</span>
      <span className="flex gap-1"><span className="min-w-0 truncate">{audience(item)}</span>
        {item.room && <span className="ml-auto max-w-[55%] shrink-0 truncate font-medium">{item.room}</span>}</span>
      {lines > 4 && item.blocked && <span className="block truncate font-medium text-danger">{item.blocked}</span>}
    </>;
  const style = `block h-full w-full overflow-hidden rounded-control border border-l-4 px-1 py-0.5 text-left text-[11px] leading-[14px] ${tones[item.state]} ${item.blocked ? 'opacity-70' : ''} ${item.movable && onDrag ? 'cursor-grab' : ''}`;
  if (demo) return <div className={style} title={describe(item)}>{content}</div>;
  return <button type="button" className={'focus-ring ' + style} title={describe(item)} aria-label={describe(item)} onClick={() => onOpen(item)}
    draggable={Boolean(item.movable && onDrag)} onDragStart={event => {
      event.dataTransfer.effectAllowed = 'move';
      event.dataTransfer.setData('text/plain', item.id);
      onDrag({ item, grab: event.clientY - event.currentTarget.getBoundingClientRect().top });
    }} onDragEnd={() => onDrag?.(null)}>{content}</button>;
}

// free doğrulanmış müsait parçalardır. freeLabel branş ve salonu yazar, canAdd etüt eklenemeyen koçta kapalıdır.
function TimeGrid({ days, items, free, freeLabel, canAdd, notes, hours: open, onOpen, onAdd, onMove }) {
  const [drag, setDrag] = useState(null);
  const [target, setTarget] = useState(null);
  const [active, setActive] = useState('0-1');
  const [activeFree, setActiveFree] = useState(0);
  const [check] = useMoveCheck(drag?.item, target?.day, target?.start);
  const grid = useRef(null);
  const [first, last] = hourRange([...items, ...free, ...(open ? [open] : [])]);
  const hours = Array.from({ length: last - first }, (_, index) => first + index);
  const height = hours.length * HOUR;
  // Müsait saat başka öğretmenin kartıyla aynı ana denk gelirse sağda ayrı şeritte durur, kartın altında kalmaz.
  const columns = days.map(day => {
    const cards = layoutDay(items.filter(item => item.day === day));
    const slots = free.filter(slot => slot.day === day);
    const crossing = slots.some(slot => cards.some(({ item }) => item.start < slot.end && item.end > slot.start));
    return { cards, slots, gutter: crossing ? GUTTER : 0 };
  });
  const widths = columns.map(({ cards, gutter }) => gutter + Math.max(days.length === 1 ? 240 : 140, Math.max(1, ...cards.map(entry => entry.lanes)) * LANE));
  const addable = canAdd ? columns.flatMap(column => column.slots.filter(slot => slot.fits)) : [];
  const currentFree = Math.min(activeFree, addable.length - 1);
  const now = clock();
  const [activeDay, activeHour] = active.split('-').map(Number);
  const current = `${Math.min(activeDay, days.length - 1)}-${Math.min(activeHour, hours.length - 1)}`;

  // Boş saatler tek sekme durağıdır, aralarında ok tuşlarıyla gezilir.
  function walk(event, day, hour) {
    const step = { ArrowUp: [0, -1], ArrowDown: [0, 1], ArrowLeft: [-1, 0], ArrowRight: [1, 0] }[event.key];
    if (!step) return;
    event.preventDefault();
    grid.current.querySelector(`[data-slot="${day + step[0]}-${hour + step[1]}"]`)?.focus();
  }

  function walkFree(event, index) {
    const step = { ArrowUp: -1, ArrowLeft: -1, ArrowDown: 1, ArrowRight: 1 }[event.key];
    if (!step) return;
    event.preventDefault();
    grid.current.querySelector(`[data-free="${index + step}"]`)?.focus();
  }

  function freeSlot(slot, gutter) {
    const index = addable.indexOf(slot);
    const place = { top: (minutes(slot.start) - first * 60) / 60 * HOUR, height: (minutes(slot.end) - minutes(slot.start)) / 60 * HOUR,
      width: gutter || '100%' };
    const style = `absolute right-0 overflow-hidden border-b border-l-4 px-1 py-0.5 text-left text-[11px] leading-[14px] ${freeTone}`;
    if (index < 0) return <div key={slot.start} className={style} style={place}>Müsait {slot.start}–{slot.end}</div>;
    return <button key={slot.start} type="button" data-free={index} tabIndex={index === currentFree ? 0 : -1} onFocus={() => setActiveFree(index)}
      onKeyDown={event => walkFree(event, index)} onClick={() => onAdd({ day: slot.day, start: slot.start })}
      aria-label={`${formatDay(slot.day, { day: 'numeric', month: 'long', weekday: 'long' })} ${slot.start}–${slot.end} müsait, ${freeLabel}, saat ekle`}
      className={'focus-ring hover:border-emerald-800 hover:underline focus-visible:-outline-offset-2 ' + style} style={place}>
      <span className="flex flex-wrap items-center gap-x-1 font-semibold tabular-nums"><Plus size={11} aria-hidden="true" />Saat Ekle <span>{slot.start}</span></span>
      <span className="block truncate">{freeLabel}</span>
    </button>;
  }

  const timeAt = event => dropTime(event.clientY - event.currentTarget.getBoundingClientRect().top - drag.grab, HOUR, first,
    minutes(drag.item.end) - minutes(drag.item.start));

  function over(event, day) {
    if (!drag) return;
    event.preventDefault();
    event.dataTransfer.dropEffect = 'move';
    const start = timeAt(event);
    if (target?.day !== day || target.start !== start) setTarget({ day, start });
  }

  function drop(event, day) {
    if (!drag) return;
    event.preventDefault();
    const start = timeAt(event);
    const { item } = drag;
    setDrag(null);
    setTarget(null);
    if (day !== item.day || start !== item.start) onMove(item, { day, start });
  }

  return <div ref={grid} className="relative max-h-[75dvh] overflow-auto rounded-panel border border-line bg-surface" role="region" aria-label="Saatli takvim">
    <div className="grid min-w-max" style={{ gridTemplateColumns: `3.25rem ${widths.map(width => `minmax(${width}px, 1fr)`).join(' ')}` }}>
      <div className="sticky left-0 top-0 z-30 border-b border-r border-line bg-surface" />
      {days.map(day => <div key={day} className={'sticky top-0 z-20 border-b border-r border-line px-2 py-2 text-center last:border-r-0 ' + (day === today() ? 'bg-accent-soft text-accent-text' : 'bg-surface')}>
        <p className="text-xs">{weekdays[weekday(day)]}</p><p className="text-sm font-semibold tabular-nums">{formatDay(day, { day: 'numeric', month: 'short' })}</p>
        {notes.filter(note => note.day === day).map(note => <p key={note.text} className="mx-auto max-w-40 text-[11px] font-medium text-danger">{note.text}</p>)}
      </div>)}
      <div className="sticky left-0 z-20 border-r border-line bg-surface" style={{ height }}>
        {hours.map((hour, index) => <span key={hour} className="absolute right-1.5 text-[11px] tabular-nums text-ink-muted" style={{ top: index * HOUR + 2 }}>{toTime(hour * 60)}</span>)}
      </div>
      {days.map((day, dayIndex) => <div key={day} className="relative border-r border-line last:border-r-0" style={{ height }}
        onDragOver={event => over(event, day)} onDrop={event => drop(event, day)}
        onDragLeave={event => { if (!event.currentTarget.contains(event.relatedTarget)) setTarget(null); }}>
        {hours.map((hour, index) => {
          const slot = `${dayIndex}-${index}`;
          // Kart veya müsait saat değen hücrede simge yalnız hover ve odakta çıkar, kartın arkasından görünmez.
          const { cards, slots } = columns[dayIndex];
          const empty = ![...cards.map(entry => entry.item), ...slots].some(row => minutes(row.start) < (hour + 1) * 60 && minutes(row.end) > hour * 60);
          return <button key={hour} type="button" data-slot={slot} tabIndex={slot === current ? 0 : -1} onFocus={() => setActive(slot)}
            onKeyDown={event => walk(event, dayIndex, index)} onClick={() => onAdd({ day, start: toTime(hour * 60) })}
            aria-label={`${formatDay(day, { day: 'numeric', month: 'long', weekday: 'long' })} ${toTime(hour * 60)}, saat ekle`}
            className="group focus-ring absolute inset-x-0 flex items-center justify-center gap-1 border-b border-line text-xs font-medium text-ink-muted focus-visible:-outline-offset-2 hover:bg-accent/5 hover:text-accent-text focus-visible:text-accent-text"
            style={{ top: index * HOUR, height: HOUR }}><Plus size={14} aria-hidden="true" className={empty ? '' : 'hidden group-hover:block group-focus-visible:block'} />
            <span className="hidden group-hover:inline group-focus-visible:inline">Saat Ekle</span></button>;
        })}
        {columns[dayIndex].slots.map(slot => freeSlot(slot, columns[dayIndex].gutter))}
        {day === today() && minutes(now) >= first * 60 && minutes(now) < last * 60 && <span aria-hidden="true" className="pointer-events-none absolute inset-x-0 z-10 border-t-2 border-danger"
          style={{ top: (minutes(now) - first * 60) / 60 * HOUR }} />}
        {columns[dayIndex].cards.map(({ item, lane, lanes }) => <div key={item.id} className={'absolute z-10 p-px ' + (drag ? 'pointer-events-none' : '')} style={{
          top: (minutes(item.start) - first * 60) / 60 * HOUR, height: Math.max(26, (minutes(item.end) - minutes(item.start)) / 60 * HOUR),
          left: `calc((100% - ${columns[dayIndex].gutter}px) * ${lane / lanes})`, width: `calc((100% - ${columns[dayIndex].gutter}px) / ${lanes})` }}><EventCard
          item={item} lines={cardLines(minutes(item.end) - minutes(item.start), HOUR)} onOpen={onOpen} onDrag={value => {
            // Kartlar sürükleme başladıktan sonra geçirgen olur, yoksa tarayıcı sürüklemeyi keser.
            setTimeout(() => setDrag(value));
            if (!value) setTarget(null);
          }} /></div>)}
        {drag && check && target?.day === day && <div role="status" className={'pointer-events-none absolute inset-x-0.5 z-20 rounded-control border-2 border-dashed px-2 py-1 text-xs font-semibold ' + checkTones[check.tone]}
          style={{ top: (minutes(target.start) - first * 60) / 60 * HOUR, minHeight: (minutes(drag.item.end) - minutes(drag.item.start)) / 60 * HOUR }}>
          <span className="block tabular-nums">{target.start}{check.end && '–' + check.end}</span>{check.text}</div>}
      </div>)}
    </div>
  </div>;
}

function MonthGrid({ days, month, items, notes, onDay }) {
  return <div className="overflow-hidden rounded-panel border border-line bg-surface">
    <div className="grid grid-cols-7 border-b border-line text-center text-xs text-ink-muted">{weekdays.map(name => <span key={name} className="py-2">{name.slice(0, 3)}</span>)}</div>
    <div className="grid grid-cols-7 gap-px bg-line">{days.map(day => {
      const rows = items.filter(item => item.day === day);
      const note = notes.find(row => row.day === day);
      return <button key={day} type="button" onClick={() => onDay(day)} aria-label={`${formatDay(day)}, ${rows.length} kayıt${note ? ', ' + note.text : ''}`}
        className={'focus-ring flex min-h-20 min-w-0 flex-col gap-1 bg-surface p-1 text-left align-top focus-visible:-outline-offset-2 hover:bg-accent-soft md:min-h-28 md:p-1.5 ' + (day.slice(0, 7) === month ? '' : 'opacity-50')}>
        <span className={'inline-flex size-6 items-center justify-center rounded-full text-xs font-semibold tabular-nums ' + (day === today() ? 'bg-accent text-white' : '')}>{Number(day.slice(8))}</span>
        {note && <span className="w-full truncate text-[10px] font-medium text-danger">{note.text}</span>}
        {rows.slice(0, 3).map(item => <span key={item.id} className={'hidden w-full truncate rounded border-l-2 px-1 text-[11px] md:block ' + tones[item.state]}>{item.start} {item.subject}</span>)}
        {rows.length > 0 && <span className={'text-[11px] tabular-nums text-ink-muted ' + (rows.length > 3 ? '' : 'md:hidden')}><span className="md:hidden">{rows.length}</span><span className="hidden md:inline">+{rows.length - 3} kayıt</span></span>}
      </button>;
    })}</div>
  </div>;
}

function TeacherMatrix({ days, teachers, items, person, openings, freeLabel, onOpen, onAdd }) {
  const rows = teachers.map(teacher => ({ ...teacher, items: items.filter(item => item.teacher_id === teacher.id) }));
  if (!rows.length) return <EmptyState icon={Search} title="Öğretmen bulunamadı">Aramayı veya branş filtresini değiştirin.</EmptyState>;
  return <div className="overflow-auto rounded-panel border border-line bg-surface" tabIndex={0} role="region" aria-label="Öğretmen matrisi">
    <table className="w-full min-w-[900px] table-fixed text-left text-sm">
      <thead><tr className="border-b border-line text-xs text-ink-muted"><th scope="col" className="w-40 p-2 font-medium">Öğretmen</th>
        {days.map(day => <th key={day} scope="col" className="border-l border-line p-2 text-center font-medium">{weekdays[weekday(day)]}<span className="block tabular-nums">{formatDay(day, { day: 'numeric', month: 'short' })}</span></th>)}</tr></thead>
      <tbody className="divide-y divide-line">{rows.map(teacher => <tr key={teacher.id} className="align-top">
        <th scope="row" className="p-2 font-medium wrap-anywhere">{teacher.name}<span className="block text-xs font-normal text-ink-muted">{teacher.coach ? 'Öğrenci koçu' : teacher.branch || 'Branş belirtilmedi'}</span></th>
        {days.map(day => <td key={day} className="space-y-1 border-l border-line p-1">
          {teacher.items.filter(item => item.day === day).map(item => <EventCard key={item.id} item={item} onOpen={onOpen} />)}
          {!teacher.coach && teacher.id === person?.id && openings.filter(slot => slot.day === day).map(slot => <button key={slot.start} type="button"
            onClick={() => onAdd({ day, teacher: teacher.id, start: slot.start })} aria-label={`${teacher.name}, ${formatDay(day)} ${slot.start}–${slot.end} müsait, ${freeLabel}, saat ekle`}
            className={'focus-ring block w-full rounded-control border border-l-4 px-1 py-0.5 text-left text-[11px] leading-[14px] hover:underline ' + freeTone}>
            <span className="block font-semibold tabular-nums">{slot.start}–{slot.end}</span><span className="block truncate">{freeLabel}</span>
            <span className="flex items-center gap-1 font-semibold"><Plus size={11} aria-hidden="true" />Saat Ekle</span></button>)}
          {!teacher.coach && <button type="button" onClick={() => onAdd({ day, teacher: teacher.id })} aria-label={`${teacher.name}, ${formatDay(day)}, saat ekle`}
            className="focus-ring flex min-h-7 w-full items-center justify-center gap-1 rounded-control text-xs text-ink-muted hover:bg-accent-soft hover:text-accent-text"><Plus size={12} />Saat Ekle</button>}
        </td>)}
      </tr>)}</tbody>
    </table>
  </div>;
}

function MiniCalendar({ date, onDate }) {
  const [shown, setShown] = useState(date);
  useEffect(() => setShown(date), [date]);
  const month = shown.slice(0, 7);
  return <section aria-label="Tarihe git" className="rounded-panel border border-line bg-surface p-3">
    <div className="mb-2 flex items-center justify-between">
      <Button variant="quiet" icon={ChevronLeft} aria-label="Önceki ay" onClick={() => setShown(addMonths(shown, -1))} />
      <p aria-live="polite" className="text-sm font-semibold capitalize">{formatDay(month + '-01', { month: 'long', year: 'numeric' })}</p>
      <Button variant="quiet" icon={ChevronRight} aria-label="Sonraki ay" onClick={() => setShown(addMonths(shown, 1))} />
    </div>
    <div className="grid grid-cols-7 text-center text-[11px] text-ink-muted" aria-hidden="true">{weekdays.map(name => <span key={name}>{name.slice(0, 2)}</span>)}</div>
    <div className="grid grid-cols-7 justify-items-center">{monthDays(shown).map(day => <button key={day} type="button" onClick={() => onDate(day)} aria-label={formatDay(day)}
      aria-current={day === today() ? 'date' : undefined} aria-pressed={day === date}
      className={'focus-ring size-8 rounded-full text-xs tabular-nums hover:bg-accent-soft aria-pressed:bg-accent aria-pressed:text-white ' +
        (day.slice(0, 7) === month ? '' : 'text-ink-muted opacity-60 ') + (day === today() ? 'font-bold ring-1 ring-accent-text' : '')}>{Number(day.slice(8))}</button>)}</div>
  </section>;
}

function Details({ item, onClose, onMove, openAttendance, openLessons }) {
  const rows = [['Zaman', `${formatDay(item.day)} ${item.start}–${item.end}`], ['Konu', item.topic], ['Öğretmen', item.teacher], ['Branş', item.branch],
    ['Salon', item.room ? `${item.room} · ${item.capacity} kişilik` : 'Belirtilmedi'], ['Durum', stateNames[item.state]], ['Takvim uyarısı', item.blocked],
    [item.kind === 'lesson' ? 'Sınıf mevcudu' : 'Katılımcı', item.kind === 'lesson' ? `${item.people} kayıtlı öğrenci`
      : item.students.map(s => s.name + (s.class_branch ? ` (${s.class_branch})` : '')).join(', ')]];
  const started = stamp(item.day, item.start) <= stamp(today(), clock());
  return <Modal title={item.subject} onClose={onClose}>
    <dl className="space-y-2 text-sm">{rows.filter(([, value]) => value).map(([label, value]) => <div key={label} className="grid gap-x-4 sm:grid-cols-[8rem_1fr]">
      <dt className="text-ink-muted">{label}</dt><dd className="min-w-0 wrap-anywhere font-medium">{value}</dd></div>)}</dl>
    {item.state === 'pending' && <p className="mt-4 text-sm">Bu talebi öğrenci koçu onaylar. Siz onaydan önce saatini değiştirebilirsiniz.</p>}
    {item.kind === 'session' && !item.movable && <p className="mt-4 text-sm text-ink-muted">Başlamış veya yoklaması alınmış kayıtların saati değiştirilemez.</p>}
    <div className="mt-6 flex flex-wrap justify-end gap-2">
      {item.kind === 'lesson' && <Button onClick={openLessons}>Ders programını aç</Button>}
      {item.kind === 'lesson' && !item.blocked && started && <Button icon={UserCheck} onClick={() => openAttendance(item.day, item.id.split(':')[0], 'lesson')}>Yoklama</Button>}
      {item.kind === 'session' && item.state !== 'pending' && started && <Button icon={UserCheck} onClick={() => openAttendance(item.day, item.id)}>Yoklama</Button>}
      {item.movable && <Button variant="primary" onClick={() => onMove(item)}>Saatini değiştir</Button>}
    </div>
  </Modal>;
}

// Sürükleyip bırakma ve klavye aynı pencereyi kullanır. Önizleme kaydı engellemez, son sözü sunucu kilit altında söyler.
function MoveDialog({ item, target, onClose, onDone }) {
  const [day, setDay] = useState(target.day);
  const [start, setStart] = useState(target.start);
  const length = minutes(item.end) - minutes(item.start);
  const [check, recheck] = useMoveCheck(item, day, start);
  const end = check?.end;

  async function confirm() {
    if (!day || !start) return 'Yeni günü ve saati seçin.';
    if (!end) return 'Etüt aynı gün içinde bitmeli.';
    try {
      await api.patch(`/study-sessions/${item.id}/move`, { expected_start: item.start_datetime, start_datetime: stamp(day, start), end_datetime: stamp(day, end) }, { timeout: 10000 });
    } catch (error) {
      // Yanıt yoksa veya sunucu hata verdiyse sonuç belirsizdir, pencere yeniden göndermez.
      if (!(error.response?.status < 500)) throw error;
      recheck();
      return reasonOf(error, 'Saat değiştirilemedi. Günü ve saati kontrol edin.');
    }
  }

  return <ConfirmDialog title="Etüt saatini değiştir" confirmLabel="Yeni saati kaydet" onConfirm={confirm} onClose={onClose} onDone={() => onDone(day)}>
    <p className="mb-3"><strong>{item.subject}</strong> · {item.teacher} · {audience(item)}<br />Şu anki zaman: {formatDay(item.day)} {item.start}–{item.end}</p>
    <div className="grid gap-3 sm:grid-cols-2">
      <Input label="Yeni gün" type="date" required min={today()} value={day} onChange={e => setDay(e.target.value)} />
      <Input label="Yeni başlangıç (TSİ)" type="time" required value={start} onChange={e => setStart(e.target.value)} help={end ? `Bitiş ${end}, süre ${length} dakika` : undefined} />
    </div>
    <div role="status" className="mt-3">{check && <p className={'flex items-start gap-2 rounded-control border px-3 py-2 font-medium ' + checkTones[check.tone]}>
      {check.tone === 'free' ? <CircleCheck size={16} aria-hidden="true" className="mt-1 shrink-0" />
        : (check.tone === 'blocked' || check.tone === 'failed') && <TriangleAlert size={16} aria-hidden="true" className="mt-1 shrink-0" />}
      <span>{check.tone === 'blocked' && 'Bu saate taşınamaz: '}{check.text}
        {check.tone === 'failed' && <> <button type="button" className="focus-ring rounded-control underline" onClick={recheck}>Tekrar dene</button></>}</span></p>}</div>
    <p className="mt-3 text-ink-muted">Denetim gizli katmanlardaki kayıtları, tatili, müsaitliği, öğretmeni, öğrenciyi ve salonu kapsar, kaydederken yinelenir. Onaylı etütte öğretmene ve öğrenciye, bekleyen talepte yalnız öğrenciye haber verilir.</p>
  </ConfirmDialog>;
}

export default function StudyCalendar({ me, dark, focus = {}, room, setRoom, notify, openAttendance, openLessons }) {
  const [view, setView] = useState(() => focus.teacher ? 'week' : window.matchMedia('(max-width: 767px)').matches ? 'day' : 'week');
  const [date, setDate] = useState(() => focus.day || today());
  const [query, setQuery] = useState('');
  const [branch, setBranch] = useState('');
  const [chosen, setChosen] = useState(focus.teacher ? [focus.teacher] : []);
  const [freeTeacher, setFreeTeacher] = useState('');
  const [teacherQuery, setTeacherQuery] = useState('');
  const [layers, setLayers] = useState({ confirmed: true, pending: true, lesson: true, free: true });
  const [sample, setSample] = useState(false);
  const [data, setData] = useState(null);
  const [failed, setFailed] = useState(false);
  const [version, setVersion] = useState(0);
  const [openings, setOpenings] = useState(null);
  const [adding, setAdding] = useState(focus.add ? { student: focus.student, name: focus.name, subject: focus.subject } : null);
  const [detail, setDetail] = useState(null);
  const [moving, setMoving] = useState(null);
  const awaited = useRef(focus.session);

  const [first, count] = view === 'day' ? [date, 1] : view === 'month' ? [monthDays(date)[0], 42] : [weekStart(date), 7];
  const reload = () => setVersion(v => v + 1);

  useEffect(() => {
    const controller = new AbortController();
    api.get('/study-sessions/calendar', { params: { start: first, days: count }, signal: controller.signal }).then(({ data: result }) => {
      setData({ ...result, first, count });
      setFailed(false);
      // Dashboard'dan gelen talep, takvim ilk yüklendiğinde kendiliğinden açılır.
      const wanted = awaited.current && result.items.find(item => item.id === awaited.current);
      awaited.current = null;
      if (wanted) setDetail(wanted);
    }).catch(() => { if (!controller.signal.aborted) setFailed(true); });
    return () => controller.abort();
  }, [first, count, version]);

  const current = data?.first === first && data.count === count ? data : null;
  const pickedRows = (data?.teachers || []).filter(row => chosen.includes(row.id));
  const picked = data ? pickedRows.map(row => row.id) : chosen;
  // Müsaitlik tek kişiye aittir. Birden fazla öğretmen seçiliyse kimin saatlerinin gösterileceği ayrıca seçilir.
  const person = pickedRows.length === 1 ? pickedRows[0] : pickedRows.find(row => row.id === freeTeacher);
  const personId = person?.id;
  const wantsFree = layers.free && Boolean(person?.has_hours) && view !== 'month';
  const freeKey = [personId, first, count, room].join('|');
  useEffect(() => {
    setOpenings(null);
    if (!wantsFree) return;
    const controller = new AbortController();
    const key = [personId, first, count, room].join('|');
    api.get('/availability/openings', { params: { teacher_id: personId, day: first, days: count, classroom_id: room || undefined }, signal: controller.signal })
      .then(({ data: slots }) => { if (!controller.signal.aborted) setOpenings({ key, slots }); })
      .catch(() => { if (!controller.signal.aborted) setOpenings({ key, failed: true, slots: [] }); });
    return () => controller.abort();
  }, [wantsFree, personId, first, count, room, version]);

  const canSample = current && !current.has_lessons;
  const demo = canSample && sample ? range(first, count).flatMap(day => demoLessons(me.tenant_id).filter(row => row.day_of_week === weekday(day)).map(row => ({
    id: `${row.id}:${day}`, kind: 'demo', state: 'demo', day, start: row.start_time, end: row.end_time, subject: row.subject, topic: null,
    teacher: row.teacher, branch: null, room: null, students: [], people: 0, class_ids: [], movable: false, blocked: null }))) : [];
  const layerOf = item => item.state === 'completed' ? 'confirmed' : item.state;
  const items = (current?.items || []).filter(item => layers[layerOf(item)] && (!branch || item.branch === branch) &&
    (!picked.length || picked.includes(item.teacher_id)) && (!room || item.class_ids.includes(room)) && matches(item, query));
  const shown = [...items, ...demo];
  const allDays = range(first, count);
  // Yanıt başka öğretmene, salona veya haftaya aitse yeşil saat gösterilmez.
  const checkedOpenings = wantsFree && openings?.key === freeKey ? openings : null;
  const openSlots = upcoming(checkedOpenings?.slots || [], today(), clock());
  const free = freeBlocks(openSlots, me.study_minutes);
  const freeLabel = `${person?.coach ? 'Öğrenci koçu' : person?.branch || 'Branş belirtilmedi'} · ${data?.rooms.find(row => row.id === room)?.name || 'Salon seçilmedi'}`;
  // Pazar sütunu yalnız o gün kayıt veya müsait saat varsa eklenir.
  const sunday = view !== 'day' && (current?.items.some(item => item.day === allDays[6]) || openSlots.some(slot => slot.day === allDays[6]));
  const days = view === 'day' || view === 'month' ? allDays : allDays.slice(0, sunday ? 7 : 6);
  const branches = [...new Set((data?.teachers || []).map(row => row.branch).filter(Boolean))].sort((a, b) => a.localeCompare(b, 'tr'));
  const staff = (data?.teachers || []).filter(row => (!branch || row.branch === branch) &&
    row.name.toLocaleLowerCase('tr').includes(teacherQuery.trim().toLocaleLowerCase('tr')));
  const add = slot => setAdding({ teacher: person && !person.coach ? person.id : '', room, ...slot });
  const shift = step => setDate(view === 'month' ? addMonths(date, step) : addDays(date, view === 'day' ? step : 7 * step));
  const title = view === 'day' ? formatDay(date, { day: 'numeric', month: 'long', year: 'numeric', weekday: 'long' })
    : view === 'month' ? formatDay(date, { month: 'long', year: 'numeric' })
    : `${formatDay(first, { day: 'numeric', month: 'short' })} – ${formatDay(addDays(first, 5), { day: 'numeric', month: 'short', year: 'numeric' })}`;
  const filtering = Boolean(query.trim() || branch || picked.length || room);
  const toggle = id => setChosen(picked.includes(id) ? picked.filter(value => value !== id) : [...picked, id]);

  return <section className="space-y-4 text-ink">
    {adding && <Modal title="Yeni etüt" wide onClose={() => setAdding(null)}>
      <StudyAssignment embedded minutes={me.study_minutes} dark={dark} initial={adding} openAttendance={openAttendance} onCreated={result => {
        setAdding(null);
        reload();
        notify(result.student_count + ' öğrenciye etüt atandı.');
      }} />
    </Modal>}
    {detail && <Details item={detail} onClose={() => setDetail(null)} openAttendance={openAttendance} openLessons={openLessons}
      onMove={item => { setDetail(null); setMoving({ item, target: item }); }} />}
    {moving && <MoveDialog item={moving.item} target={moving.target} onClose={() => setMoving(null)} onDone={day => {
      setDate(day);
      reload();
      notify('Etüt saati değiştirildi.');
    }} />}

    <header className="flex flex-wrap items-center gap-2">
      <h1 className="mr-auto text-title">Etüt & Ders Takvimi</h1>
      <div className="relative w-full sm:w-64 print:hidden"><Search size={16} aria-hidden="true" className="pointer-events-none absolute left-3 top-1/2 -translate-y-1/2 text-ink-muted" />
        <input type="search" aria-label="Takvimde ara" placeholder="Ders, konu, kişi veya salon" value={query} onChange={e => setQuery(e.target.value)}
          className="focus-ring min-h-9 w-full rounded-control border border-line-strong bg-surface py-1.5 pl-9 pr-3 text-sm placeholder:text-ink-muted" /></div>
      <Button variant="primary" icon={Plus} onClick={() => add({ day: view === 'day' ? date : undefined })}>Yeni Etüt Ekle</Button>
    </header>

    <div className="grid items-end gap-3 sm:grid-cols-3 lg:max-w-3xl">
      <Input label="Branş" value={branch} onChange={e => {
        const next = e.target.value;
        setBranch(next);
        // Başka branştaki öğretmen seçili kalıp takvimi görünmeden süzmesin.
        if (next) setChosen(pickedRows.filter(row => row.branch === next).map(row => row.id));
      }}><option value="">Tüm branşlar</option>{branches.map(name => <option key={name}>{name}</option>)}</Input>
      <Input label="Öğretmen" value={picked.length > 1 ? 'several' : picked[0] || ''} onChange={e => setChosen(e.target.value ? [e.target.value] : [])}><option value="">Tüm öğretmenler</option>
        {picked.length > 1 && <option value="several" disabled>{picked.length} öğretmen seçili</option>}
        {(data?.teachers || []).filter(row => !branch || row.branch === branch).map(row => <option key={row.id} value={row.id}>{row.name}</option>)}</Input>
      <Input label="Sınıf" value={room} onChange={e => setRoom(e.target.value)}><option value="">Tüm sınıflar</option>{(data?.rooms || []).map(row => <option key={row.id} value={row.id}>{row.name}</option>)}</Input>
    </div>

    <div className="grid items-start gap-4 xl:grid-cols-[250px_minmax(0,1fr)]">
      <aside className="grid items-start gap-4 max-xl:order-2 sm:grid-cols-2 xl:grid-cols-1">
        <MiniCalendar date={date} onDate={setDate} />
        <WaitingLines version={version} onDay={setDate} />
        <fieldset className="space-y-2 rounded-panel border border-line bg-surface p-3 text-sm">
          <legend className="sr-only">Takvim katmanları</legend><p aria-hidden="true" className="font-semibold">Katmanlar</p>
          {layerNames.map(([key, name]) => <label key={key} className="flex cursor-pointer items-center gap-2">
            <input type="checkbox" checked={layers[key]} onChange={e => setLayers({ ...layers, [key]: e.target.checked })} className="focus-ring size-4 accent-accent" />
            <span aria-hidden="true" className={'size-2.5 rounded-sm ' + swatches[key]} />{name}</label>)}
          {canSample && <label className="flex cursor-pointer items-center gap-2"><input type="checkbox" checked={sample} onChange={e => setSample(e.target.checked)} className="focus-ring size-4 accent-accent" />
            <span aria-hidden="true" className="size-2.5 rounded-sm border border-dashed border-line-strong" />{DEMO_NAME}</label>}
          {layers.free && pickedRows.length > 1 && <Input label="Müsaitliği gösterilen öğretmen" value={personId || ''} onChange={e => setFreeTeacher(e.target.value)}>
            <option value="">Seçin</option>{pickedRows.map(row => <option key={row.id} value={row.id}>{row.name}</option>)}</Input>}
          {layers.free && <p role="status" className="text-xs text-ink-muted">{view === 'month' ? 'Müsait saatler aylık görünümde gösterilmez.'
            : !person ? pickedRows.length > 1 ? 'Seçili öğretmenlerden birinin müsait saatlerini görmek için adını seçin.' : 'Müsait saatleri görmek için öğretmen seçin.'
            : !person.has_hours ? `${person.name} için müsaitlik saatleri tanımlı değil. Doğrulanmamış saat yeşil gösterilmez.`
            : !checkedOpenings ? 'Müsait saatler yükleniyor…' : checkedOpenings.failed ? 'Müsait saatler alınamadı.' : !openSlots.length ? 'Bu aralıkta müsait saat yok.'
            : `Yeşil saatler ${person.name} için kayıtlı müsaitlikten ${room ? 'öğretmenin ve seçili salonun' : 'öğretmenin'} dolu saatleri çıkarılarak hesaplanır.${room ? '' : ' Salon doluluğu için sınıf seçin.'}`}</p>}
        </fieldset>
        <section className="space-y-2 rounded-panel border border-line bg-surface p-3 sm:col-span-2 xl:col-span-1">
          <div className="flex items-center justify-between gap-2"><h2 className="text-sm font-semibold">Öğretmenler</h2>
            <button type="button" aria-disabled={!picked.length} onClick={() => setChosen([])}
              className="focus-ring rounded-control text-xs font-medium text-accent-text aria-disabled:text-ink-muted">{picked.length ? `${picked.length} seçili · Temizle` : 'Seçim yok'}</button></div>
          <input type="search" aria-label="Öğretmen ara" placeholder="Öğretmen ara" value={teacherQuery} onChange={e => setTeacherQuery(e.target.value)}
            className="focus-ring min-h-9 w-full rounded-control border border-line-strong bg-surface px-3 text-sm placeholder:text-ink-muted" />
          <p className="text-xs tabular-nums text-ink-muted">Sayılar: {formatDay(date, { day: 'numeric', month: 'long' })}</p>
          {data && !staff.length && <p className="text-sm">Öğretmen bulunamadı.</p>}
          <ul className="max-h-72 overflow-y-auto">{staff.map(row => {
            const total = (current?.items || []).filter(item => item.teacher_id === row.id && item.day === date && !item.blocked).length;
            return <li key={row.id}><label className="flex cursor-pointer items-center gap-2 rounded-control px-2 py-1.5 text-sm hover:bg-accent-soft has-checked:bg-accent-soft has-checked:text-accent-text">
              <input type="checkbox" checked={picked.includes(row.id)} onChange={() => toggle(row.id)} className="focus-ring size-4 shrink-0 accent-accent" />
              <span className="min-w-0 flex-1"><span className="block truncate font-medium">{row.name}</span><span className="block truncate text-xs text-ink-muted">{row.coach ? 'Öğrenci koçu' : row.branch || 'Branş belirtilmedi'}</span></span>
              <span className="shrink-0 text-xs font-semibold tabular-nums">{current ? total : '—'}{current && <span className="sr-only"> ders veya etüt</span>}</span></label></li>;
          })}</ul>
        </section>
      </aside>

      <div className="min-w-0 space-y-3">
        <div className="flex flex-wrap items-center gap-2">
          <Button onClick={() => setDate(today())}>Bugün</Button>
          <div className="flex"><Button variant="quiet" icon={ChevronLeft} aria-label="Önceki" onClick={() => shift(-1)} /><Button variant="quiet" icon={ChevronRight} aria-label="Sonraki" onClick={() => shift(1)} /></div>
          <p aria-live="polite" className="mr-auto text-sm font-semibold tabular-nums">{title}</p>
          <div role="group" aria-label="Görünüm" className="flex print:hidden max-w-full overflow-x-auto rounded-control border border-line bg-surface p-0.5">{views.map(([key, name]) => <button key={key} type="button" aria-pressed={view === key} onClick={() => setView(key)}
            className="focus-ring min-h-8 shrink-0 rounded-md px-3 text-xs font-medium text-ink-muted hover:text-ink aria-pressed:bg-accent aria-pressed:text-white">{name}</button>)}</div>
        </div>
        {pickedRows.length > 0 && <p className="text-sm wrap-anywhere">Seçili öğretmenler: <strong className="font-medium">{pickedRows.map(row => row.name).join(', ')}</strong>{' '}
          <button type="button" className="focus-ring rounded-control font-medium text-accent-text underline" onClick={() => setChosen([])}>Seçimi temizle</button></p>}
        {demo.length > 0 && <p role="status" className="text-sm"><Badge>Örnek</Badge> {DEMO_NAME} gerçek değildir. Kayda geçmez ve sayımlara katılmaz.</p>}
        {failed && current && <p role="alert" className="text-sm font-medium text-danger">Takvim yenilenemedi. Ekranda önceki bilgiler duruyor. <button type="button" className="focus-ring rounded-control underline" onClick={reload}>Tekrar dene</button></p>}
        {!current ? failed ? <EmptyState role="alert" icon={TriangleAlert} title="Takvim alınamadı" action={<Button onClick={reload}>Tekrar dene</Button>}>Bağlantınızı kontrol edip tekrar deneyin.</EmptyState>
          : <div aria-busy="true"><p role="status" className="sr-only">Takvim yükleniyor…</p><Skeleton className="h-[60dvh]" /></div> : <>
          {!shown.length && <p role="status" className="text-sm text-ink-muted">{filtering && current.items.length ? 'Filtrelere uygun kayıt yok.' : 'Bu aralıkta kayıt yok.'}{' '}
            {filtering && <button type="button" className="focus-ring rounded-control font-medium text-accent-text" onClick={() => { setQuery(''); setBranch(''); setChosen([]); setRoom(''); }}>Filtreleri temizle</button>}</p>}
          {/* Saatli ızgara A4 genişliğine sığmaz. Aynı kayıtlar kağıtta gün gün yazılır. */}
          <div className="hidden space-y-3 print:block">
            {(branch || room) && <p>{[branch, data.rooms.find(row => row.id === room)?.name].filter(Boolean).join(' · ')}</p>}
            {days.filter(day => shown.some(item => item.day === day)).map(day => <section key={day}>
              <h2 className="font-semibold">{formatDay(day, { day: 'numeric', month: 'long', weekday: 'long' })}</h2>
              <ul>{shown.filter(item => item.day === day).sort((a, b) => a.start.localeCompare(b.start)).map(item => <li key={item.id} className="border-b border-line py-1 text-sm wrap-anywhere">{describe(item)}</li>)}</ul>
            </section>)}
          </div>
          {(view === 'week' || view === 'day') && <p className="text-sm text-ink-muted print:hidden">Etüt eklemek için + işaretli boş saate dokunun veya tıklayın.</p>}
          <div className="print:hidden">{view === 'month' ? <MonthGrid days={days} month={date.slice(0, 7)} items={shown} notes={current.notes} onDay={day => { setDate(day); setView('day'); }} />
            : view === 'teachers' ? <TeacherMatrix days={days} teachers={pickedRows.length ? pickedRows : staff} items={items} person={person}
              openings={openSlots.filter(slot => minutes(slot.end) - minutes(slot.start) >= me.study_minutes)} freeLabel={freeLabel} onOpen={setDetail} onAdd={add} />
            : <TimeGrid key={view} days={days} items={shown} free={free} freeLabel={freeLabel} canAdd={Boolean(person) && !person.coach} notes={current.notes} hours={current.hours} onOpen={setDetail} onAdd={add} onMove={(item, target) => setMoving({ item, target })} />}</div>
          {(view === 'week' || view === 'day') && <p className="text-xs text-ink-muted print:hidden">Başlamamış etüdü sürükleyip bırakın veya karta basıp “Saatini değiştir”i seçin. Boş saatler arasında ok tuşlarıyla gezilir.</p>}
        </>}
      </div>
    </div>
  </section>;
}
