import { useEffect, useState } from 'react';
import { Bell, BookOpen, CalendarDays, ClipboardCheck, CreditCard, FileText, GraduationCap,
  LayoutDashboard, LogOut, Menu, Moon, Settings, Sun, User, UserCog, Users, X } from 'lucide-react';
import api from '../services/api';
import InstitutionLogo from './InstitutionLogo';
import AccountCode from './AccountCode';

export default function Workspace({ me, role, dark, toggle, active, go, logout, children }) {
  const [expanded, setExpanded] = useState(false);
  const manager = me.role === 'MUDUR';
  const coach = me.role === 'OGRENCI_KOCU';
  const teaching = manager || me.role === 'OGRETMEN';
  const parent = me.role === 'VELI';
  const portal = parent || me.role === 'OGRENCI';
  const links = [
    !portal && ['dashboard', 'Genel Bakış', LayoutDashboard],
    !portal && ['students', 'Öğrenci Yönetimi', Users],
    (teaching || portal) && ['weekly', portal ? 'Sınıf Programı' : 'Programım', CalendarDays],
    (teaching || coach || portal) && ['studies', coach ? 'Görüşme Planla' : portal ? 'Etütler ve Görüşmeler' : 'Etüt & Derslikler', BookOpen],
    (teaching || coach) && ['studyAttendance', coach ? 'Görüşme Yoklaması' : 'Etüt Yoklama', ClipboardCheck],
    portal && ['attendance', 'Devamsızlık Takibi', ClipboardCheck],
    (teaching || portal) && ['homeworks', portal ? 'Ödevler ve Süreler' : 'Ödev & Süre Atama', FileText],
    ['exams', 'Deneme Analizi', GraduationCap],
    manager && ['finances', 'Finans Yönetimi', CreditCard],
    parent && ['finance', 'Finans & Borç Durumu', CreditCard],
    manager && ['staff', 'Rol & Personel', UserCog],
    manager && ['settings', 'Kurum Ayarları', Settings],
    ['notifications', 'Bildirimler', Bell],
    ['profile', 'Profilim', User],
  ].filter(Boolean);
  const surface = dark ? 'bg-slate-900 border-slate-800' : 'bg-white border-slate-200';
  const navigate = tab => { setExpanded(false); go(tab); };
  return <div className={'min-h-screen lg:flex ' + (dark ? 'bg-slate-950 text-slate-100 scheme-dark' : 'bg-slate-50 text-slate-900')}>
    <aside className="lg:sticky lg:top-0 lg:h-screen lg:w-64 lg:shrink-0 flex flex-col bg-slate-950 text-slate-100 border-r border-white/10 lg:overflow-y-auto">
      <div className="flex items-center gap-3 px-5 py-4 lg:py-7">
        <span className="rounded-xl bg-indigo-500 p-2"><GraduationCap size={24} /></span>
        <strong className="text-lg tracking-tight">Dershane</strong>
        <button className="lg:hidden ml-auto p-2" aria-expanded={expanded} aria-label="Menü" onClick={() => setExpanded(!expanded)}>
          {expanded ? <X /> : <Menu />}
        </button>
      </div>
      <nav className={(expanded ? 'grid' : 'hidden') + ' gap-1 p-3 lg:grid'}>
        {links.map(([key, title, Icon]) => <button key={key} aria-current={active === key ? 'page' : undefined}
          onClick={() => navigate(key)} className={'flex items-center gap-3 rounded-xl px-4 py-3 text-left text-sm font-medium ' +
            (active === key ? 'bg-indigo-600 text-white' : 'text-slate-300 hover:bg-white/10')}>
          <Icon size={18} />{title}
        </button>)}
      </nav>
      <button onClick={logout} className={(expanded ? 'flex' : 'hidden') + ' lg:flex items-center gap-3 text-sm mt-auto p-6 text-slate-300 hover:text-rose-300'}>
        <LogOut size={18} />Tüm oturumlardan çık
      </button>
    </aside>
    <div className="min-w-0 flex-1">
      <header className={'flex items-center gap-3 border-b px-4 py-4 sm:px-8 ' + surface}>
        {me.tenant_logo && <InstitutionLogo key={me.tenant_logo} logo={me.tenant_logo} />}
        <div className="min-w-0 flex-1">
          <p className="text-xs font-semibold opacity-65">{me.term || 'Kurum'}</p>
          <p className="truncate font-semibold">{me.tenant_name}</p>
        </div>
        <button onClick={toggle} aria-label={dark ? 'Açık Mod' : 'Koyu Mod'} className="p-2 rounded-full hover:bg-slate-500/10">{dark ? <Sun size={19} /> : <Moon size={19} />}</button>
        <button onClick={() => navigate('profile')} title="Profilim" className="flex max-w-[48%] gap-3 items-center text-left">
          <span className="hidden sm:block rounded-full bg-indigo-500/15 p-3 font-semibold text-sm">{me.first_name[0]}{me.last_name[0]}</span>
          <span className="min-w-0"><strong className="block truncate text-sm">{me.first_name} {me.last_name}</strong>
            <span className="block text-xs opacity-75">{role} · Profilim</span></span>
        </button>
      </header>
      <main className="mx-auto max-w-7xl p-4 md:p-8 [&_button:enabled]:cursor-pointer [&_button:disabled]:cursor-not-allowed [&_input]:min-w-0 [&_select]:min-w-0 [&_option]:bg-white [&_option]:text-slate-900">
        {children}
      </main>
    </div>
  </div>;
}

function Privacy() {
  const [state, setState] = useState(null);
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);
  useEffect(() => {
    const controller = new AbortController();
    api.get('/users/me/privacy', { signal: controller.signal })
      .then(res => setState(res.data))
      .catch(() => { if (!controller.signal.aborted) setError('Bilgilendirme alınamadı.'); });
    return () => controller.abort();
  }, []);

  async function change() {
    setError('');
    setBusy(true);
    try {
      const res = await api.post('/users/me/privacy', { version: state.version, accepted: !state.accepted });
      setState(res.data);
    } catch {
      setError('Tercih kaydedilemedi. Sayfayı yenileyip tekrar deneyin.');
    } finally {
      setBusy(false);
    }
  }

  return <section className="space-y-3 border-t border-slate-500/30 pt-4 text-sm">
    <h2 className="text-base font-semibold">Aydınlatma metni (KVKK)</h2>
    {error && <p role="alert">{error}</p>}
    {state && <>
      <p>Sürüm {state.label}{state.effective && ' · ' + state.effective.split('-').reverse().join('.')}</p>
      {!state.accepted && <p className="rounded-xl bg-amber-500/15 p-3 font-medium">Güncel metin için okuma onayınız bekleniyor.</p>}
      <p className="max-w-3xl whitespace-pre-line break-words leading-6">{state.notice}</p>
      {state.retention && <p className="break-words">Saklama süresi · {state.retention}</p>}
      {state.changed_at && <p role="status">{state.accepted ? 'Onaylandı' : 'Onay geri alındı'} · {new Date(state.changed_at).toLocaleString('tr-TR')}</p>}
      <button disabled={busy} onClick={change} className="rounded-xl bg-indigo-600 px-4 py-2 text-white disabled:opacity-50">
        {state.accepted ? 'Onayı geri al' : 'Bilgilendirmeyi okudum'}
      </button>
    </>}
  </section>;
}

export function Profile({ me, role, students, dark }) {
  const fields = [['Ad soyad', me.first_name + ' ' + me.last_name], ['E-posta', me.email],
    ['Rol', role], ['Kurum', me.tenant_name], ['Eğitim dönemi', me.term],
    ['Kurum telefonu', me.office_phone], ['Kurum adresi', me.address], ['Destek e-postası', me.contact], ['Hesap durumu', me.is_active ? 'Aktif' : 'Pasif'],
    ['Branş', me.branch], ['Sınıf', me.class_branch || me.classroom_name || me.grade_level], ['Telefon', me.phone]];
  return <section className={'space-y-5 rounded-2xl border p-5 md:p-7 ' + (dark ? 'bg-slate-900 border-slate-800' : 'bg-white border-slate-200')}>
    <h1 className="text-2xl font-bold">Profilim</h1>
    <dl className="grid gap-5 sm:grid-cols-2 lg:grid-cols-3">
      {fields.filter(([, value]) => value).map(([label, value]) => <div key={label}>
        <dt className="text-sm opacity-70">{label}</dt><dd className="font-semibold break-words">{value}</dd>
      </div>)}
    </dl>
    <Privacy />
    {me.email_verified ? <p className="text-sm">E-posta doğrulandı.</p> : <AccountCode verify />}
    {students?.length > 0 && <div className="border-t border-slate-500/20 pt-4 space-y-2">
      <h2 className="font-bold">Bağlı öğrenciler</h2>
      {students.map(s => <p key={s.id}>{s.first_name} {s.last_name} {(s.class_branch || s.classroom_name) && '· ' + (s.class_branch || s.classroom_name)}</p>)}
    </div>}
  </section>;
}

export function Risks({ students }) {
  const [risks, setRisks] = useState(null);
  const [resolved, setResolved] = useState(false);
  const [saving, setSaving] = useState(false);
  async function resolve(event, id) {
    event.preventDefault();
    setSaving(true);
    try {
      const note = new FormData(event.currentTarget).get('note');
      await api.patch('/api/v1/guidance/risks/' + id + '/resolve', { note });
      setRisks(rows => rows.filter(row => row.id !== id));
    } catch {
      setFailed(true);
    } finally {
      setSaving(false);
    }
  }
  const [failed, setFailed] = useState(false);
  useEffect(() => {
    const controller = new AbortController();
    api.get('/api/v1/guidance/risks', { params: { resolved }, signal: controller.signal })
      .then(({ data }) => { if (!controller.signal.aborted) setRisks(data); })
      .catch(() => { if (!controller.signal.aborted) setFailed(true); });
    return () => controller.abort();
  }, [resolved]);
  return <section className="space-y-3 rounded-2xl border border-slate-500/20 p-5">
    <div className="flex flex-wrap items-center justify-between gap-2">
      <h2 className="text-lg font-bold">Rehberlik · {resolved ? 'Çözülen' : 'Açık'} risk kayıtları</h2>
      <button disabled={saving} onClick={() => { setRisks(null); setFailed(false); setResolved(!resolved); }}
        className="rounded-lg bg-slate-500/10 px-3 py-2 text-sm">{resolved ? 'Açık kayıtlar' : 'Çözülenler'}</button>
    </div>
    {failed ? <p role="alert">Risk kayıtları alınamadı.</p> : !risks ? <p>Yükleniyor…</p> :
      !risks.length ? <p>Bu listede kayıt yok.</p> : risks.map(r => <div key={r.id} className="grid gap-1 border-t border-slate-500/20 pt-3 text-sm sm:grid-cols-[1fr_6rem_2fr]">
        <strong>{students.find(s => s.id === r.student_id)?.name || 'Öğrenci'}</strong>
        <span className="font-medium text-amber-600">{{ LOW: 'Düşük', MEDIUM: 'Orta', HIGH: 'Yüksek', CRITICAL: 'Kritik' }[r.risk_level] || r.risk_level}</span>
        <span className="break-words">{r.reason}</span>
        {resolved ? <p className="sm:col-span-3 break-words">{r.resolution} {r.resolved_at && new Date(r.resolved_at).toLocaleString('tr-TR')}</p>
          : <form onSubmit={event => resolve(event, r.id)} className="sm:col-span-3 flex flex-wrap gap-2 py-2">
            <input name="note" required maxLength={500} placeholder="Çözüm notu" aria-label="Çözüm notu"
              className="min-w-0 flex-1 rounded-lg border border-slate-500 p-2" />
            <button disabled={saving} className="rounded-lg bg-indigo-600 px-4 text-white">Çözüldü</button>
          </form>}
      </div>)}
  </section>;
}
