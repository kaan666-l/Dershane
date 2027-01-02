import { useEffect, useState } from 'react';
import Badge from '../components/Badge';
import Button from '../components/Button';
import Skeleton from '../components/Skeleton';
import api from '../services/api';
import { attendanceRate, parseAttendance } from '../services/attendanceReport';
import { getAttendanceReport, getSchedule } from '../services/studySessionService';
import { Pdf } from './Homework';

const card = 'min-w-0 space-y-3 rounded-control border border-line bg-surface p-4 sm:p-5';
const homeworkStates = { PENDING: ['warn', 'Bekliyor'], COMPLETED: ['good', 'Tamamlandı'], MISSING: ['bad', 'Eksik'] };
const moment = value => new Date(value).toLocaleString('tr-TR', { timeZone: 'Europe/Istanbul', dateStyle: 'medium', timeStyle: 'short' });

// childId yalnız velide doludur. Öğrenci kendi oturumuyla okur.
const loadAttendance = async (signal, studentId, childId) => {
  const report = parseAttendance(await getAttendanceReport(childId, signal), studentId, Boolean(childId));
  return [['ders', report.lessons], ['etüt', report.records]].map(([name, rows]) => ({ name, ...attendanceRate(rows || []) })).filter(row => row.total);
};
const loadStudies = async (signal, studentId, childId) => (await getSchedule(signal, childId))
  .filter(row => row.startsAt > Date.now()).sort((a, b) => a.startsAt - b.startsAt).slice(0, 4);
const loadHomework = async (signal, studentId) => {
  const { data } = await api.get('/homeworks/student/' + studentId, { signal });
  // Önce teslim günü en yakın bekleyenler, sonra son verilenler.
  const waiting = data.filter(row => row.status === 'PENDING').sort((a, b) => Date.parse(a.due_date) - Date.parse(b.due_date));
  return [...waiting, ...data.filter(row => row.status !== 'PENDING')].slice(0, 4);
};

// Her kart kendi verisini yükler. Birinin hatası diğerlerini gizlemez.
function Card({ title, load, studentId, childId, action, children }) {
  const [state, setState] = useState({});
  const [version, setVersion] = useState(0);
  useEffect(() => {
    const controller = new AbortController();
    setState({});
    load(controller.signal, studentId, childId).then(data => { if (!controller.signal.aborted) setState({ data }); })
      .catch(() => { if (!controller.signal.aborted) setState({ failed: true }); });
    return () => controller.abort();
  }, [load, studentId, childId, version]);
  return <section className={card} aria-busy={!state.data && !state.failed}>
    <div className="flex flex-wrap items-center justify-between gap-2"><h2 className="font-semibold">{title}</h2>{action}</div>
    {state.failed ? <div role="alert" className="flex flex-wrap items-center gap-3 text-sm">Bilgiler alınamadı.
      <Button onClick={() => setVersion(v => v + 1)}>Tekrar dene</Button></div>
      : !state.data ? <><p role="status" className="sr-only">Yükleniyor…</p><Skeleton className="h-16" /></> : children(state.data)}
  </section>;
}

export default function PortalHome({ name, studentId, childId, go }) {
  const shared = { studentId, childId };
  return <div className="space-y-4 text-ink">
    <h1 className="text-title wrap-anywhere">{childId ? name : 'Merhaba, ' + name}</h1>
    <div className="grid items-start gap-4 lg:grid-cols-2">
      <Card {...shared} title="Devam özeti" load={loadAttendance} action={<Button variant="quiet" onClick={() => go('attendance')}>Ayrıntılar</Button>}>
        {rows => !rows.length ? <p className="text-sm">Henüz yoklaması alınmış ders veya etüt yok.</p> : <div className="flex flex-wrap gap-x-10 gap-y-3">{rows.map(row => <div key={row.name}>
          <p className="text-3xl font-semibold tabular-nums">%{row.rate} <span className="text-base font-medium">{row.name} katılımı</span></p>
          <p className="text-sm tabular-nums text-ink-muted">{row.total} {row.name} · {row.attended} katıldı · {row.absent} gelmedi</p>
        </div>)}</div>}
      </Card>
      <Card {...shared} title="Yaklaşan onaylı etütler" load={loadStudies} action={<Button variant="quiet" onClick={() => go('studies')}>Tümü</Button>}>
        {rows => !rows.length ? <p className="text-sm">Yaklaşan onaylı etüt yok.</p> :
          <ul className="divide-y divide-line text-sm">{rows.map(row => <li key={row.id} className="py-2.5">
            <p className="font-medium wrap-anywhere">{row.subject} · {row.topic}</p>
            <p className="tabular-nums text-ink-muted">{row.date} · {row.classroomName}</p>
          </li>)}</ul>}
      </Card>
    </div>
    <Card {...shared} title="Ödevler" load={loadHomework} action={<Button variant="quiet" onClick={() => go('homeworks')}>{childId ? 'Tümü' : 'Tümü ve teslim'}</Button>}>
      {rows => !rows.length ? <p className="text-sm">Henüz ödev yok.</p> :
        <ul className="divide-y divide-line">{rows.map(row => <li key={row.submission_id} className="space-y-2 py-3">
          <div className="flex flex-wrap items-start justify-between gap-2">
            <p className="min-w-0 font-medium wrap-anywhere">{row.homework_title}</p>
            <Badge tone={homeworkStates[row.status][0]}>{row.status === 'PENDING' && row.delivery ? 'İnceleme bekliyor' : homeworkStates[row.status][1]}</Badge>
          </div>
          <p className="text-sm tabular-nums text-ink-muted">Son teslim {moment(row.due_date)}</p>
          {row.attachment && <Pdf file={row.attachment} url={'/homeworks/' + row.homework_id + '/attachment'} />}
        </li>)}</ul>}
    </Card>
  </div>;
}
