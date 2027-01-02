import { useEffect, useState } from 'react';
import { ArrowRight, CalendarRange, ClipboardCheck, DoorOpen, Inbox, RefreshCw, TriangleAlert } from 'lucide-react';
import Badge from '../components/Badge';
import Button from '../components/Button';
import EmptyState from '../components/EmptyState';
import LineChart from '../components/LineChart';
import Skeleton from '../components/Skeleton';
import api from '../services/api';
import { clock, formatDay } from '../services/calendarLayout';

const panel = 'rounded-panel border border-line bg-surface p-4';
const zone = { timeZone: 'Europe/Istanbul' };
const moment = value => new Date(value).toLocaleString('tr-TR', { ...zone, day: 'numeric', month: 'short', hour: '2-digit', minute: '2-digit' });
const percent = (part, whole) => whole ? Math.round(100 * part / whole) : null;
const isFull = row => row.capacity > 0 && row.people >= row.capacity;

function Card({ title, icon: Icon, children, action }) {
  return <section className={panel + ' flex flex-col gap-3'}>
    <h2 className="flex items-center gap-2 text-sm font-medium text-ink-muted"><Icon size={16} aria-hidden="true" />{title}</h2>
    {children}
    {action && <div className="mt-auto pt-1">{action}</div>}
  </section>;
}

function Bar({ value, tone = 'bg-accent' }) {
  return <span aria-hidden="true" className="block h-1.5 overflow-hidden rounded-full bg-line">
    <span className={'block h-full rounded-full ' + tone} style={{ width: Math.min(100, value || 0) + '%' }} />
  </span>;
}

// Ders ve etüt ayrı sayılır. days yedi günü taşır, sonuncusu bugündür.
function Roll({ title, days, empty }) {
  const today = days[days.length - 1];
  return <div className="space-y-1.5 border-b border-line pb-3">
    <h3 className="text-sm font-semibold">{title}</h3>
    <div className="flex items-end justify-between gap-4">
      {today.total ? <div><p className="text-3xl font-semibold tabular-nums">{today.rate == null ? '—' : '%' + today.rate.toLocaleString('tr-TR')}</p>
        <p className="text-sm tabular-nums">{today.attended} gelen / {today.total} kayıt</p></div> : <p className="text-sm text-ink-muted">{empty}</p>}
      <div className="w-28 shrink-0"><LineChart label={`${title}, son 7 günün yoklama oranı`} unit="%" height={48} width={130}
        points={days.map(row => ({ key: row.day, label: formatDay(row.day, { day: 'numeric', month: 'short' }), value: row.rate }))} />
        <p className="mt-1 text-right text-xs text-ink-muted">Son 7 gün</p></div>
    </div>
    {today.total > 0 && <p className="flex flex-wrap gap-1.5 tabular-nums"><Badge tone="bad">{today.absent} yok</Badge> <Badge tone="warn">{today.excused} izinli</Badge> <Badge tone="plain">{today.unmarked} işaretlenmedi</Badge></p>}
    {today.students > 0 && <p className="text-xs tabular-nums text-ink-muted">{today.students} öğrenciden {today.students_attended} öğrenci geldi. Birden fazla saati olan bir kez sayılır.</p>}
  </div>;
}

function stateOf(item, now) {
  if (item.blocked) return [item.blocked, 'text-ink-muted'];
  if (item.state === 'pending') return [item.start <= now ? 'Onaylanmadan saati geçti' : 'Onay bekliyor', 'text-amber-700 in-[.scheme-dark]:text-amber-300'];
  if (item.start <= now && now < item.end) return ['Sürüyor', 'text-emerald-700 in-[.scheme-dark]:text-emerald-300'];
  if (now >= item.end) return [item.state === 'confirmed' ? 'Bitti, yoklama eksik' : 'Bitti', item.state === 'confirmed' ? 'text-amber-700 in-[.scheme-dark]:text-amber-300' : 'text-ink-muted'];
  return ['Planlandı', 'text-ink-muted'];
}

export default function ManagerDashboard({ room, rooms, go, openPending, openCalendar }) {
  const [data, setData] = useState(null);
  const [failed, setFailed] = useState(false);
  const [version, refresh] = useState(0);
  const [branch, setBranch] = useState('');

  useEffect(() => {
    const controller = new AbortController();
    const load = () => {
      if (document.hidden) return;
      api.get('/dashboard/', { signal: controller.signal }).then(({ data: result }) => {
        setData(result);
        setFailed(false);
      }).catch(() => { if (!controller.signal.aborted) setFailed(true); });
    };
    load();
    const timer = setInterval(load, 60000);
    return () => { controller.abort(); clearInterval(timer); };
  }, [version]);

  const header = <header className="flex flex-wrap items-center justify-between gap-2">
    <div><h1 className="text-title">Dashboard</h1>
      <p className="text-sm tabular-nums text-ink-muted">{data ? `${formatDay(data.day)} · ${new Date(data.updated_at).toLocaleTimeString('tr-TR', { ...zone, hour: '2-digit', minute: '2-digit' })} itibarıyla` : 'Günlük durum'}</p></div>
    <Button icon={RefreshCw} onClick={() => refresh(v => v + 1)}>Yenile</Button>
  </header>;

  if (!data) return <section className="space-y-4 text-ink">{header}
    {failed ? <EmptyState role="alert" icon={TriangleAlert} title="Günlük durum alınamadı" action={<Button onClick={() => refresh(v => v + 1)}>Tekrar dene</Button>}>
      Bağlantınızı kontrol edip tekrar deneyin.</EmptyState>
      : <><p role="status" className="sr-only">Günlük durum yükleniyor…</p>
        <div className="grid gap-4 lg:grid-cols-3">{[1, 2, 3].map(n => <Skeleton key={n} className="h-44" />)}</div>
        <div className="grid gap-4 lg:grid-cols-2"><Skeleton className="h-64" /><Skeleton className="h-64" /></div></>}
  </section>;

  const { pending, sessions, homework } = data;
  const now = clock();
  const branches = [...new Set([...data.teachers, ...data.flow].map(row => row.branch).filter(Boolean))].sort((a, b) => a.localeCompare(b, 'tr'));
  const chosen = branches.includes(branch) ? branch : '';
  const teachers = data.teachers.filter(teacher => !chosen || teacher.branch === chosen);
  const flow = data.flow.filter(item => (!chosen || item.branch === chosen) && (!room || item.class_ids.includes(room)));
  const halls = data.rooms.filter(row => !room || row.id === room);
  const busyRooms = data.rooms.filter(row => row.busy).length;
  const fullRooms = data.rooms.filter(isFull).length;
  const fill = percent(sessions.people, sessions.capacity);
  const roomName = rooms?.find(row => row.id === room)?.name;

  return <section className="space-y-4 text-ink">
    {header}
    {failed && <p role="alert" className="text-sm font-medium text-danger">Son yenileme başarısız oldu. Ekranda önceki bilgiler duruyor.</p>}

    <div className="grid gap-4 lg:grid-cols-3">
      <Card title="Günlük yoklama" icon={ClipboardCheck} action={<Button variant="quiet" onClick={() => go('studyAttendance')}>Yoklamayı aç <ArrowRight size={14} /></Button>}>
        <Roll title="Dersler" days={data.lessons} empty="Bugün başlamış ders yok." />
        <Roll title="Etüt ve görüşmeler" days={data.trend} empty="Bugün onaylı etüt veya görüşme yok." />
        <p className="text-xs text-ink-muted">Oran, gelenlerin gelen ve yok toplamına bölümüdür. Geç kalan gelen sayılır.</p>
      </Card>

      <Card title="Bekleyen talepler" icon={Inbox} action={pending.count > 0 && <Button variant="primary" onClick={() => openPending(pending.latest[0])}>Talepleri incele</Button>}>
        <p className="text-3xl font-semibold tabular-nums">{pending.count}</p>
        {!pending.count ? <p className="text-sm text-ink-muted">Öğrenci koçunun onayını bekleyen talep yok.</p> :
          <ul className="divide-y divide-line text-sm">{pending.latest.map(row => <li key={row.id}>
            <button type="button" onClick={() => openPending(row)} className="print-keep focus-ring flex w-full items-center justify-between gap-3 rounded-control py-1.5 text-left hover:text-accent-text">
              <span className="min-w-0"><strong className="block truncate font-medium">{row.student}</strong><span className="block truncate text-xs text-ink-muted">{row.subject}</span></span>
              <span className="shrink-0 text-right text-xs tabular-nums"><span className="block font-medium">Ders: {moment(row.start_datetime)}</span>
                <span className="block text-ink-muted">Talep: {moment(row.created_at)}</span></span>
            </button></li>)}</ul>}
      </Card>

      <Card title="Bugünkü etütler" icon={CalendarRange} action={<Button variant="quiet" onClick={() => go('studies')}>Takvimi aç <ArrowRight size={14} /></Button>}>
        <div><p className="text-3xl font-semibold tabular-nums">{sessions.active} / {sessions.planned}</p>
          <p className="text-sm">şu anda süren / bugün planlanan</p></div>
        <div className="space-y-1"><Bar value={fill} />
          <p className="text-sm tabular-nums text-ink-muted">{fill == null ? 'Derslik seçilmiş etüt olmadığı için doluluk hesaplanmadı.' : `Bugünkü kapasite doluluğu %${fill} · ${sessions.people} öğrenci / ${sessions.capacity} yer`}</p></div>
        <p className="text-sm tabular-nums text-ink-muted">Bugün {sessions.added_today} yeni kayıt eklendi.</p>
      </Card>
    </div>

    <div className="grid items-start gap-4 lg:grid-cols-2">
      <section className={panel}>
        <div className="flex items-center justify-between gap-2"><h2 className="font-semibold">Salon doluluğu</h2><DoorOpen size={16} aria-hidden="true" className="text-ink-muted" /></div>
        <p className="mb-3 text-xs text-ink-muted">Kullanımda, salonda şu an ders veya etüt sürdüğünü gösterir. Yüzde, çubuk ve Dolu uyarısı süren ders veya etüde kayıtlı kişi sayısına göredir, salona fiilen gelenleri göstermez.</p>
        {!halls.length ? <p className="text-sm">Kayıtlı derslik yok. <button type="button" className="focus-ring rounded-control font-medium text-accent-text" onClick={() => go('settings')}>Kurum ayarlarından ekleyin</button></p> :
          <ul className="max-h-96 space-y-3 overflow-y-auto">{halls.map(row => <li key={row.id} className="space-y-1.5">
            <div className="flex items-center justify-between gap-3 text-sm"><strong className="min-w-0 truncate font-medium">{row.name}</strong>
              <span className="flex shrink-0 gap-1.5">{isFull(row) && <Badge tone="bad">Dolu</Badge>}
                <Badge tone={row.busy ? 'accent' : 'plain'}>{row.busy ? 'Kullanımda' : 'Boş'}</Badge></span></div>
            <p className={'text-xs tabular-nums ' + (row.people > row.capacity ? 'font-medium text-danger' : 'text-ink-muted')}>
              Kapasite doluluğu %{percent(row.people, row.capacity) ?? 0} · {row.people} kayıtlı kişi / {row.capacity} yer{row.people > row.capacity && ' · kapasite aşıldı'}</p>
            <Bar value={percent(row.people, row.capacity)} tone={row.people > row.capacity ? 'bg-rose-600' : 'bg-accent'} />
            <p className="text-xs tabular-nums text-ink-muted">{row.busy ? `${row.subject}, ${row.until} bitiş` : 'Şu an kullanılmıyor'} · bugün {row.planned} ders veya etüt</p>
          </li>)}</ul>}
      </section>

      <section className={panel}>
        <div className="flex flex-wrap items-center justify-between gap-2"><h2 className="font-semibold">Günlük akış</h2>
          <span className="text-xs text-ink-muted">{[chosen, roomName].filter(Boolean).join(' · ') || 'Tüm dersler ve etütler'}</span></div>
        {!flow.length ? <div className="space-y-2 py-4 text-sm"><p>{data.flow.length ? 'Seçilen filtreye uygun ders veya etüt yok.' : 'Bugün için kayıtlı ders veya etüt yok.'}</p>
          {!data.flow.length && <Button onClick={() => openCalendar()}>Takvimde planla</Button>}</div> :
          <ol className="mt-3 max-h-96 divide-y divide-line overflow-y-auto">{flow.map(item => {
            const [text, tone] = stateOf(item, now);
            return <li key={item.id} className="grid grid-cols-[5.5rem_1fr] gap-3 py-2.5 text-sm">
              <span className="tabular-nums">{item.start}<span className="text-ink-muted"> – {item.end}</span></span>
              <div className="min-w-0"><div className="flex flex-wrap justify-between gap-x-3"><strong className="wrap-anywhere font-medium">{[item.subject, item.topic].filter(Boolean).join(' · ')}</strong>
                <span className={'text-xs font-medium ' + tone}>{text}</span></div>
                <p className="wrap-anywhere text-xs text-ink-muted">{item.teacher} · {item.room || 'Derslik belirtilmedi'} · {item.kind === 'lesson' ? 'Ders' : item.coaching ? 'Görüşme' : 'Etüt'}</p></div>
            </li>;
          })}</ol>}
      </section>
    </div>

    <dl className="grid grid-cols-2 gap-px overflow-hidden rounded-panel border border-line bg-line lg:grid-cols-4">
      {[['Aktif öğretmen', teachers.length, chosen || 'Hesabı açık öğretmenler', 'staff'],
        ['Geciken ödev', homework.overdue, 'Süresi geçmiş, teslim edilmemiş', 'homeworks'],
        ['Bugünkü teslim', homework.submitted_today, 'Bugün yüklenen ödevler', 'homeworks'],
        ['Kullanımdaki derslik', `${busyRooms} / ${data.rooms.length}`, data.rooms.length ? `Dersliklerin %${percent(busyRooms, data.rooms.length)} kadarında ders veya etüt sürüyor` : 'Kayıtlı derslik yok', 'studies', data.rooms.length > 0 && `Kapasitesi dolu derslik: ${fullRooms}`],
      ].map(([label, value, note, tab, extra]) =><div key={label} className="relative bg-surface p-4">
        <dt className="text-sm text-ink-muted"><button type="button" onClick={() => go(tab)} className="print-keep focus-ring rounded-control text-left after:absolute after:inset-0">{label}</button></dt>
        <dd className="mt-1 text-2xl font-semibold tabular-nums">{value}<span className="block text-xs font-normal text-ink-muted">{note}</span>
          {extra && <span className="mt-1 block text-sm font-medium">{extra}</span>}</dd>
      </div>)}
    </dl>

    {branches.length > 0 && <div role="group" aria-label="Branş filtresi" className="print:hidden flex flex-wrap items-center gap-2 text-sm">
      <span className="text-ink-muted">Branşa göre akış ve öğretmen:</span>
      {['', ...branches].map(name => <button key={name || 'all'} type="button" aria-pressed={chosen === name} onClick={() => setBranch(name)}
        className="focus-ring min-h-8 rounded-full border border-line bg-surface px-3 text-xs font-medium hover:border-line-strong aria-pressed:border-accent-text aria-pressed:bg-accent-soft aria-pressed:text-accent-text">{name || 'Tümü'}</button>)}
    </div>}
  </section>;
}
