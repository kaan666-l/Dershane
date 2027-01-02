import { useEffect, useRef, useState } from 'react';
import { flushSync } from 'react-dom';
import { Bell, BookOpen, CalendarDays, CalendarRange, ClipboardCheck, CreditCard, FileText, GraduationCap, House,
  LayoutDashboard, LogOut, Menu, MessageSquareText, Moon, PhoneCall, Search, Settings, Sun, User, UserCog, UserPlus, Users, X } from 'lucide-react';
import Button from './Button';
import CommandPalette from './CommandPalette';
import InstitutionLogo from '../pages/InstitutionLogo';
import api from '../services/api';
import { formatDay, today } from '../services/calendarLayout';
import { isSearchShortcut, linksFor } from '../services/navigation';

const iconButton = 'focus-ring relative inline-flex size-9 shrink-0 items-center justify-center rounded-control text-ink-muted hover:bg-accent-soft hover:text-ink';

const icons = { home: House, dashboard: LayoutDashboard, students: Users, candidates: UserPlus, studies: BookOpen, exams: GraduationCap, studyAttendance: ClipboardCheck, calls: PhoneCall,
  attendance: ClipboardCheck, notes: MessageSquareText, homeworks: FileText, staff: UserCog, weekly: CalendarDays, finance: CreditCard,
  finances: CreditCard, notifications: Bell, settings: Settings };

// Müdür için şu anda süren ders ve etütler. Dakikada bir ve sekmeye dönünce yenilenir.
function LiveCount({ go }) {
  const [live, setLive] = useState(null);
  useEffect(() => {
    const controller = new AbortController();
    const load = () => {
      if (document.hidden) return;
      api.get('/dashboard/live', { signal: controller.signal }).then(({ data }) => setLive(data))
        .catch(() => { if (!controller.signal.aborted) setLive({ failed: true }); });
    };
    load();
    const timer = setInterval(load, 60000);
    document.addEventListener('visibilitychange', load);
    return () => {
      controller.abort();
      clearInterval(timer);
      document.removeEventListener('visibilitychange', load);
    };
  }, []);
  const total = live && !live.failed ? live.lessons + live.sessions : null;
  return <button type="button" onClick={() => go('dashboard')}
    title={total == null ? 'Canlı ders sayısı alınamadı' : `Şu anda ${live.lessons} ders, ${live.sessions} etüt veya görüşme sürüyor`}
    className="focus-ring hidden min-h-9 shrink-0 items-center gap-2 rounded-control border border-line px-2.5 text-xs font-medium sm:inline-flex">
    <span aria-hidden="true" className={'size-2 rounded-full ' + (total ? 'bg-emerald-500' : 'bg-line-strong')} />
    <span className="tabular-nums">{total ?? '—'} canlı ders</span>
  </button>;
}

// Sayaçları sayfa değişince, dakikada bir ve sekmeye dönünce yeniler. Okunamayan sayı eskisini göstermeye devam etmez.
function useCount(read, ...watch) {
  const [count, setCount] = useState(0);
  const key = watch.join('|');
  useEffect(() => {
    if (!read) return;
    const controller = new AbortController();
    const load = () => {
      if (document.hidden) return;
      read(controller.signal).then(value => { if (!controller.signal.aborted) setCount(value); })
        .catch(() => { if (!controller.signal.aborted) setCount(0); });
    };
    load();
    const timer = setInterval(load, 60000);
    document.addEventListener('visibilitychange', load);
    return () => {
      controller.abort();
      clearInterval(timer);
      document.removeEventListener('visibilitychange', load);
    };
  }, [read, key]);
  return count;
}

const readUnread = signal => api.get('/notifications/', { params: { unread_only: true, limit: 10 }, signal }).then(({ data }) => data.length);
const readPendingNotes = signal => api.get('/teacher-notes/pending-count', { signal }).then(({ data }) => data.count);

function NotificationBell({ active, noteVersion, go }) {
  const count = useCount(readUnread, active, noteVersion);
  const text = count > 9 ? '9+' : count;
  return <button type="button" className={iconButton} onClick={() => go('notifications')} aria-label={count ? `Bildirimler, ${text} okunmamış` : 'Bildirimler'}>
    <Bell size={18} />
    {count > 0 && <span aria-hidden="true" className="absolute right-0 top-0 min-w-4 rounded-full bg-accent px-1 text-center text-[10px] font-semibold leading-4 text-white">{text}</span>}
  </button>;
}

export default function Shell({ me, role, dark, toggle, active, go, logout, search = [], searchNotice, rooms, room, setRoom, noteVersion, student, shows, children }) {
  const [expanded, setExpanded] = useState(false);
  const [searching, setSearching] = useState(false);
  const menu = useRef(null);
  const drawer = useRef(null);
  const main = useRef(null);
  const shown = useRef(active);
  const manager = me.role === 'MUDUR';
  const pendingNotes = useCount(manager ? readPendingNotes : null, active, noteVersion);
  const links = linksFor(me.role).filter(([key]) => shows(key));
  const navigate = tab => { setExpanded(false); go(tab); };

  useEffect(() => {
    function shortcut(event) {
      if (!isSearchShortcut(event)) return;
      event.preventDefault();
      // Açık bir pencerenin üstüne ikinci pencere gelmez.
      if (document.querySelector('dialog[open]')) return;
      // Önce mobil menü kapanır ve odak menü düğmesine döner. Arama kapanınca da oraya dönülür.
      flushSync(() => setExpanded(false));
      setSearching(true);
    }
    window.addEventListener('keydown', shortcut);
    return () => window.removeEventListener('keydown', shortcut);
  }, []);

  useEffect(() => {
    if (!expanded) return;
    const toggleButton = menu.current;
    const panel = drawer.current;
    const focusLink = () => panel.querySelector('[aria-current=page], nav button')?.focus();
    focusLink();
    const wide = window.matchMedia('(min-width: 1024px)');
    const close = () => setExpanded(false);
    const escape = event => { if (event.key === 'Escape') close(); };
    wide.addEventListener('change', close);
    window.addEventListener('keydown', escape);
    return () => {
      wide.removeEventListener('change', close);
      window.removeEventListener('keydown', escape);
      // Menü kapanınca odak menü düğmesine döner. Geniş ekranda o düğme gizlidir, odak görünen menüde kalır.
      if (document.activeElement !== document.body && !panel.contains(document.activeElement)) return;
      toggleButton.focus();
      if (document.activeElement !== toggleButton) focusLink();
    };
  }, [expanded]);

  // Odaktaki öğe eski sayfayla birlikte kalktıysa odak yeni sayfaya geçer.
  useEffect(() => {
    if (shown.current === active) return;
    shown.current = active;
    if (document.activeElement === document.body) main.current.focus({ preventScroll: true });
  }, [active]);

  const pages = { title: 'Sayfalar', always: true, items: [...links, ['profile', 'Profilim', User]].map(([key, label]) => ({
    id: 'page-' + key, label, run: () => navigate(key) })) };
  const roomFilter = className => manager && rooms?.length > 0 && ['dashboard', 'studies'].includes(active) && <select aria-label="Sınıf filtresi"
    title="Bu sayfayı seçilen sınıfa göre süzer" value={room} onChange={e => setRoom(e.target.value)}
    className={'focus-ring min-h-9 rounded-control border border-line bg-surface px-2 text-sm ' + className}>
    <option value="">Tüm sınıflar</option>
    {rooms.map(row => <option key={row.id} value={row.id}>{row.name}</option>)}
  </select>;

  return <div className={'min-h-screen bg-canvas text-ink lg:flex ' + (dark ? 'scheme-dark' : '')}>
    {searching && <CommandPalette groups={[...search, pages]} notice={searchNotice} onClose={() => setSearching(false)} />}
    {expanded && <button type="button" tabIndex={-1} aria-label="Menüyü kapat" onClick={() => setExpanded(false)} className="fixed inset-0 z-40 bg-black/50 lg:hidden" />}
    <aside ref={drawer} className={'z-50 w-[215px] shrink-0 flex-col border-r border-line bg-surface lg:sticky lg:top-0 lg:flex lg:h-screen ' +
      (expanded ? 'fixed inset-y-0 left-0 flex' : 'hidden')}>
      <div className="flex h-16 shrink-0 items-center gap-2.5 border-b border-line px-4">
        <span className="rounded-control bg-accent p-1.5 text-white"><GraduationCap size={18} /></span>
        <strong className="font-semibold tracking-tight">Dershane</strong>
        <button type="button" className={iconButton + ' ml-auto lg:hidden'} aria-label="Menüyü kapat" onClick={() => setExpanded(false)}><X size={18} /></button>
      </div>
      <nav aria-label="Ana menü" className="flex-1 space-y-0.5 overflow-y-auto p-2">
        {links.map(([key, title]) => {
          const Icon = manager && key === 'studies' ? CalendarRange : icons[key];
          return <button key={key} type="button" aria-current={active === key ? 'page' : undefined} onClick={() => navigate(key)}
            className={'focus-ring flex min-h-9 w-full cursor-pointer items-center gap-2.5 rounded-control px-3 py-1.5 text-left text-[13px] font-medium ' +
              (active === key ? 'bg-accent-soft text-accent-text' : 'text-ink-muted hover:bg-canvas hover:text-ink')}>
            <Icon size={16} className="shrink-0" />{title}
            {key === 'notes' && pendingNotes > 0 && <span className="ml-auto min-w-5 rounded-full bg-accent px-1.5 text-center text-[11px] font-semibold leading-5 tabular-nums text-white">
              {pendingNotes}<span className="sr-only"> not onay bekliyor</span></span>}
          </button>;
        })}
      </nav>
      <div className="flex shrink-0 items-center gap-1 border-t border-line p-2">
        <button type="button" onClick={() => navigate('profile')} aria-current={active === 'profile' ? 'page' : undefined}
          className="focus-ring flex min-w-0 flex-1 cursor-pointer items-center gap-2 rounded-control p-1.5 text-left hover:bg-canvas aria-[current=page]:bg-accent-soft">
          <span aria-hidden="true" className="flex size-8 shrink-0 items-center justify-center rounded-full bg-accent-soft text-xs font-semibold text-accent-text">{me.first_name[0]}{me.last_name[0]}</span>
          <span className="min-w-0"><strong className="block truncate text-[13px] font-medium">{me.first_name} {me.last_name}</strong>
            <span className="block truncate text-xs capitalize text-ink-muted">{role}</span></span>
        </button>
        <button type="button" onClick={() => { setExpanded(false); logout(); }} aria-label="Tüm oturumlardan çık" title="Çıkış · tüm oturumlardan çıkılır" className={iconButton + ' cursor-pointer hover:text-danger'}><LogOut size={16} /></button>
      </div>
    </aside>
    <div className="min-w-0 flex-1" inert={expanded ? '' : undefined}>
      <header className="sticky top-0 z-30 border-b border-line bg-surface">
        {/* Baskıda da bu kimlik kullanılır, logo ikinci kez istenmez. */}
        <div className="flex min-h-16 items-center gap-2 px-3 py-1 sm:gap-3 sm:px-5">
          <button ref={menu} type="button" className={iconButton + ' lg:hidden'} aria-expanded={expanded} aria-label="Menüyü aç" onClick={() => setExpanded(true)}><Menu size={19} /></button>
          {me.tenant_logo && <span className="shrink-0 max-[359px]:hidden print:block [&>img]:size-9"><InstitutionLogo key={me.tenant_logo} logo={me.tenant_logo} /></span>}
          <div className="min-w-0 flex-1 xl:max-w-56 xl:flex-none print:max-w-none print:flex-1">
            <p className="line-clamp-2 text-sm font-semibold leading-5 wrap-anywhere print:line-clamp-none print:text-base" title={me.tenant_name}>{me.tenant_name}</p>
            <p className={'truncate text-xs text-ink-muted ' + (me.term ? '' : 'print:hidden')}>
              {me.term && <span className="hidden print:inline">Eğitim dönemi </span>}{me.term || 'Kurum'}</p>
            {student && <p className="hidden text-sm wrap-anywhere print:block">Öğrenci: <strong>{student}</strong></p>}
          </div>
          {roomFilter('hidden max-w-44 md:block')}
          <button type="button" onClick={() => setSearching(true)} aria-keyshortcuts="Control+K Meta+K"
            className="focus-ring hidden min-h-9 cursor-pointer items-center gap-2 rounded-control border border-line bg-canvas px-3 text-sm text-ink-muted hover:border-line-strong md:flex xl:mx-auto xl:w-80">
            <Search size={15} className="shrink-0" /><span className="mr-auto">Ara</span><kbd className="hidden rounded border border-line bg-surface px-1.5 font-sans text-[11px] xl:block">Ctrl K</kbd>
          </button>
          <button type="button" className={iconButton + ' md:hidden'} aria-label="Ara" onClick={() => setSearching(true)}><Search size={18} /></button>
          {manager && <LiveCount go={navigate} />}
          <time dateTime={today()} className="hidden shrink-0 text-xs tabular-nums text-ink-muted lg:block print:hidden">{formatDay(today(), { day: 'numeric', month: 'long', weekday: 'long' })}</time>
          <NotificationBell active={active} noteVersion={noteVersion} go={navigate} />
          <button type="button" onClick={toggle} aria-label={dark ? 'Açık Mod' : 'Koyu Mod'} className={iconButton}>{dark ? <Sun size={18} /> : <Moon size={18} />}</button>
        </div>
        {roomFilter('mx-3 mb-2 block w-[calc(100%-1.5rem)] md:hidden')}
      </header>
      <main ref={main} tabIndex={-1} className="focus-ring mx-auto max-w-[1440px] p-3 sm:p-5 [&_button:enabled]:cursor-pointer [&_button:disabled]:cursor-not-allowed [&_input]:min-w-0 [&_select]:min-w-0 [&_option]:bg-surface [&_option]:text-ink">
        {me.notice_unread && active !== 'profile' && <div className="mb-4 flex flex-wrap items-center justify-between gap-3 rounded-panel border border-line bg-surface p-3 text-sm print:hidden">
          <p>Kurumunuzun kişisel verilerinizi nasıl kullandığını anlatan aydınlatma metnini okuyun.</p>
          <Button onClick={() => navigate('profile')}>Metni aç</Button>
        </div>}
        {children}
      </main>
    </div>
  </div>;
}
