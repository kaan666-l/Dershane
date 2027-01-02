import { useEffect, useState } from 'react';
import { Check, Clock, X, CalendarCheck, Save, RefreshCw, Search } from 'lucide-react';
import ConfirmDialog from '../components/ConfirmDialog';
import { reasonOf } from '../services/schoolLanguage';
import { getAttendance, saveAttendance } from '../services/studySessionService';

const marks = [
  ['present', 'Var', Check, 'bg-emerald-700'],
  ['late', 'Geç', Clock, 'bg-amber-700'],
  ['absent', 'Yok', X, 'bg-rose-700'],
  ['excused', 'İzinli', CalendarCheck, 'bg-indigo-600'],
];
const zone = { timeZone: 'Europe/Istanbul' };
const today = () => new Date().toLocaleDateString('sv-SE', zone);
const time = value => new Date(value).toLocaleTimeString('tr-TR', {
  ...zone, hour: '2-digit', minute: '2-digit',
});
const rowKey = row => `${row.session_id}:${row.student_id}`;
const room = row => row.class_branch || row.classroom || 'Sınıf belirtilmedi';
const label = row => `${time(row.start_datetime)} – ${time(row.end_datetime)} · ${row.subject?.trim() || 'Genel / Belirtilmemiş'}`;

export default function StudyAttendance({ userId, dark, teacher, coach, dirtyRef }) {
  const key = `attendanceDay:${userId}`;
  const [day, setDay] = useState(() => sessionStorage.getItem(key) || today());
  const [rows, setRows] = useState([]);
  const [roomName, setRoom] = useState('');
  const sessionKey = `attendanceSession:${userId}`;
  const [session, setSession] = useState(() => sessionStorage.getItem(sessionKey) || '');
  useEffect(() => {
    sessionStorage.setItem(sessionKey, session);
  }, [sessionKey, session]);
  const [search, setSearch] = useState('');
  const [filter, setFilter] = useState('');
  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);
  const [message, setMessage] = useState('');
  const [error, setError] = useState('');
  const [version, setVersion] = useState(0);
  const [nextDay, setNextDay] = useState('');

  useEffect(() => {
    sessionStorage.setItem(key, day);
    const controller = new AbortController();
    setLoading(true);
    setRows([]);
    setError('');
    setMessage('');
    getAttendance(day, controller.signal)
      .then(data => {
        if (controller.signal.aborted) return;
        setRows(data);
        setSession(old => data.some(r => r.session_id === old) ? old : data[0]?.session_id || '');
      })
      .catch(err => {
        if (!controller.signal.aborted) setError(reasonOf(err, 'Yoklama yüklenemedi. Tekrar deneyin.'));
      })
      .finally(() => { if (!controller.signal.aborted) setLoading(false); });
    return () => controller.abort();
  }, [day, version, key, userId]);

  const pending = rows.filter(row => row.dirty);
  const dirty = pending.length > 0;
  useEffect(() => {
    dirtyRef.current = dirty;
    function warn(e) { e.preventDefault(); e.returnValue = true; }
    if (dirty) window.addEventListener('beforeunload', warn);
    return () => { dirtyRef.current = false; window.removeEventListener('beforeunload', warn); };
  }, [dirty, dirtyRef]);
  const missingMark = pending.some(row => !row.status);
  const byRoom = rows.filter(row => !roomName || room(row) === roomName);
  const sessions = new Map();
  for (const row of byRoom) {
    const entry = sessions.get(row.session_id);
    if (entry) entry.count += 1;
    else sessions.set(row.session_id, { ...row, count: 1 });
  }
  const visible = byRoom.filter(row =>
    (!session || row.session_id === session) &&
    (!filter || (row.status || 'unmarked') === filter) &&
    row.student_name.toLocaleLowerCase('tr').includes(search.trim().toLocaleLowerCase('tr'))
  );
  const busy = saving || loading;
  const surface = dark ? 'bg-slate-900 border-slate-800' : 'bg-white border-slate-200';
  const input = `rounded-xl border px-3 py-2.5 text-sm min-w-0 focus:ring-2 focus:ring-indigo-500 ${surface}`;
  const change = (ids, patch) => {
    const nextCount = rows.filter(row => row.dirty || (row.editable && ids.has(rowKey(row)))).length;
    if (nextCount > 500) {
      setError('Tek seferde en fazla 500 öğrenci kaydedilebilir. Filtreyle daha az öğrenci seçin.');
      return;
    }
    setMessage('');
    setError('');
    setRows(old => old.map(row => row.editable && ids.has(rowKey(row))
      ? { ...row, ...patch, dirty: true } : row));
  };

  function reload(value) {
    if (!value) return;
    if (dirty) setNextDay(value);
    else load(value);
  }

  function load(value) {
    if (value !== day) setSession('');
    setRoom('');
    setFilter('');
    setSearch('');
    setDay(value);
    setVersion(v => v + 1);
  }

  async function submit() {
    setSaving(true);
    setMessage('');
    setError('');
    try {
      const batch = await saveAttendance(pending);
      const saved = new Map(batch.map(row => [rowKey(row), row]));
      if (pending.some(row => !saved.has(rowKey(row)))) {
        setError('Kayıtların tamamı doğrulanamadı. Değişiklikler korunuyor.');
        return;
      }
      setRows(old => old.map(row => saved.get(rowKey(row)) || row));
      setMessage(`${saved.size} yoklama kaydedildi.`);
    } catch (err) {
      setError(reasonOf(err, 'Kayıt tamamlanamadı. Bekleyen değişiklikleri tekrar deneyin.'));
    } finally {
      setSaving(false);
    }
  }

  return (
    <section className="mx-auto max-w-6xl space-y-5">
      {nextDay && <ConfirmDialog title="Kaydedilmemiş yoklama var" confirmLabel="Değişiklikleri sil"
        onClose={() => setNextDay('')} onDone={() => load(nextDay)}>
        {`Kaydedilmemiş ${pending.length} yoklama değişikliği silinsin mi? Vazgeçerseniz değişiklikler korunur.`}
      </ConfirmDialog>}
      <header className="flex flex-wrap items-center justify-between gap-4">
        <div>
          <h1 className="text-2xl font-bold tracking-tight">{coach ? 'Görüşme Yoklaması' : 'Etüt Yoklama'}</h1>
          <p className="mt-1 text-sm opacity-70">
            {coach ? 'Yalnızca kendi görüşmeleriniz' : teacher ? 'Yalnızca size atanmış etütler' : 'Kurumunuzdaki tüm öğretmenlerin etütleri'} · {day.split('-').reverse().join('.')}
          </p>
          <p className="mt-1 text-sm opacity-70">{visible.length} öğrenci kaydı · {visible.filter(r => !r.status).length} işaretlenmedi</p>
        </div>
        <button onClick={submit} disabled={busy || !pending.length || missingMark}
          className="focus-ring flex items-center gap-2 rounded-xl bg-indigo-600 px-5 py-3 text-sm font-semibold text-white hover:bg-indigo-700 disabled:opacity-50">
          <Save size={17} /> {saving ? 'Kaydediliyor…' : `Kaydet (${pending.length})`}
        </button>
      </header>
      <fieldset disabled={busy} className="space-y-4 min-w-0">
        <div className={`print:hidden grid gap-3 rounded-2xl border p-4 md:grid-cols-2 xl:grid-cols-4 ${surface}`}>
          <label className="grid gap-1 text-xs">Tarih
            <input className={input} type="date" value={day} onChange={e => reload(e.target.value)} />
          </label>
          <label className="grid gap-1 text-xs">Sınıf / derslik
            <select className={input} value={roomName} onChange={e => { setRoom(e.target.value); setSession(''); }}>
              <option value="">Tüm sınıflar</option>
              {[...new Set(rows.map(room))].map(name => <option key={name}>{name}</option>)}
            </select>
          </label>
          <label className="grid min-w-0 gap-1 text-xs xl:col-span-2">Etüt
            <select className={input} value={session} onChange={e => setSession(e.target.value)}>
              <option value="">Tüm etütler</option>
              {[...sessions.values()].map(row => <option key={row.session_id} value={row.session_id}>
                {label(row)} · {row.count === 1 ? row.student_name : `${row.count} öğrenci`} · {row.classroom || 'Derslik belirtilmedi'}
              </option>)}
            </select>
          </label>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          <label className="relative flex-1 min-w-36">
            <Search className="absolute left-3 top-3 opacity-60" size={16} />
            <input className={`${input} w-full pl-9`} placeholder="Öğrenci ara" aria-label="Öğrenci ara"
              value={search} onChange={e => setSearch(e.target.value)} />
          </label>
          <select className={input} aria-label="Durum" value={filter} onChange={e => setFilter(e.target.value)}>
            <option value="">Tüm durumlar</option>
            <option value="unmarked">İşaretlenmedi</option>
            {marks.map(([id, text]) => <option key={id} value={id}>{text}</option>)}
          </select>
          <button className={input} aria-label="Yenile" onClick={() => reload(day)}><RefreshCw size={17} /></button>
          <button className="focus-ring rounded-xl bg-emerald-700 px-4 py-2.5 text-sm font-medium text-white disabled:opacity-40"
            disabled={!visible.some(r => r.editable)}
            onClick={() => change(new Set(visible.map(rowKey)), { status: 'present' })}>
            Tümünü Var Yap ({visible.filter(r => r.editable).length})
          </button>
        </div>
        <div role="status" className="text-sm text-emerald-700 in-[.scheme-dark]:text-emerald-300">{message}</div>
        {error && <p role="alert" className="text-danger">{error}</p>}
        {missingMark && <p role="alert">Not eklediğiniz etüt için bir durum seçin.</p>}
        {loading ? <p>Etütler yükleniyor…</p> : !visible.length && !error &&
          <p className={`rounded-2xl border p-10 text-center ${surface}`}>{rows.length ? 'Filtrelere uygun etüt yok.' : 'Seçili tarihte size açık etüt yok. Etüt programından başka bir tarih seçebilirsiniz.'}</p>}
        {visible.map(row => (
          <article key={rowKey(row)} className={`flex flex-wrap items-center gap-4 rounded-2xl border p-4 ${surface}`}>
            <div className="min-w-44 flex-1">
              <h2 className="font-semibold">{row.student_name} {row.dirty && <span role="img" aria-label="Kaydedilmedi" className="text-amber-700 in-[.scheme-dark]:text-amber-300">●</span>}
                {row.dirty && <span className="hidden print:inline">(kaydedilmedi)</span>}</h2>
              <p className="mt-1 text-xs opacity-75">{label(row)} · {[row.class_branch, row.classroom].filter(Boolean).join(" · ") || room(row)}</p>
              <p className="hidden wrap-anywhere text-sm print:block"><strong>{marks.find(([id]) => id === row.status)?.[1] || 'İşaretlenmedi'}</strong>{row.note && ' · ' + row.note}</p>
              {!row.editable && <small className="text-amber-700 in-[.scheme-dark]:text-amber-300">{row.blocked_reason || 'Henüz başlamadı'}</small>}
            </div>
            <div className="flex flex-wrap gap-1" role="group" aria-label={row.student_name}>
              {marks.map(([id, text, Icon, color]) => (
                <button key={id} disabled={!row.editable} aria-pressed={row.status === id}
                  onClick={() => change(new Set([rowKey(row)]), { status: id })}
                  className={`focus-ring flex items-center gap-1 rounded-lg px-3 py-2 text-sm font-medium ${row.status === id ? color + ' text-white' : 'bg-slate-500/10 hover:bg-slate-500/20 disabled:opacity-50'}`}>
                  <Icon size={15} /> {text}
                </button>
              ))}
            </div>
            <input className={`${input} grow`} aria-label={`${row.student_name} için not`} placeholder="Not ekle (isteğe bağlı)"
              disabled={!row.editable} maxLength={500} value={row.note || ''}
              onChange={e => change(new Set([rowKey(row)]), { note: e.target.value })} />
          </article>
        ))}
      </fieldset>
    </section>
  );
}
