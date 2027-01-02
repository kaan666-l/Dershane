import api, { API_BASE, authFetch, session } from './services/api';
import { getChildren, getSchedule, getTodayLessons } from './services/studySessionService';
import { lazy, useState, useEffect, useRef, useSyncExternalStore } from 'react';
import { ClipboardCheck, KeyRound, Sun, Moon, LogIn, MessageSquareText, Plus, Eye, TriangleAlert } from 'lucide-react';
import Badge from './components/Badge';
import Button from './components/Button';
import ConfirmDialog from './components/ConfirmDialog';
import DataTable from './components/DataTable';
import EmptyState from './components/EmptyState';
import Input from './components/Input';
import Modal from './components/Modal';
import PageBoundary from './components/PageBoundary';
import Toast from './components/Toast';
import Shell from './components/Shell';
import InstitutionSearch from './pages/InstitutionSearch';
import { today } from './services/calendarLayout';
import { linksFor } from './services/navigation';
import { plainReason, reasonOf } from './services/schoolLanguage';
import { readToken } from './services/session';
import { limitedRoles } from './services/staffScope';
import { standingNames, standingOf } from './services/terms';

// Sayfalar ilk açıldıklarında indirilir. Giriş ekranı ve menü ilk yüklemede hazırdır.
const AttendanceHistory = lazy(() => import('./pages/AttendanceHistory'));
const Booking = lazy(() => import('./pages/Booking'));
const ClassHistory = lazy(() => import('./pages/ClassHistory'));
const EnrolmentFiles = lazy(() => import('./pages/EnrolmentFiles'));
const EnrolmentWaiting = lazy(() => import('./pages/EnrolmentWaiting'));
const Exams = lazy(() => import('./pages/Exams'));
const Finance = lazy(() => import('./pages/Finance'));
const Candidates = lazy(() => import('./pages/Candidates'));
const Calls = lazy(() => import('./pages/Calls'));
const HomeworkList = lazy(() => import('./pages/Homework').then(page => ({ default: page.HomeworkList })));
const InstitutionSettings = lazy(() => import('./pages/InstitutionSettings'));
const StudentContacts = lazy(() => import('./pages/StudentContacts'));
const ManagerDashboard = lazy(() => import('./pages/ManagerDashboard'));
const MissingPapers = lazy(() => import('./pages/MissingPapers'));
const Notifications = lazy(() => import('./pages/Notifications'));
const PasswordReset = lazy(() => import('./pages/PasswordReset'));
const PdfInput = lazy(() => import('./pages/Homework').then(page => ({ default: page.PdfInput })));
const PortalHome = lazy(() => import('./pages/PortalHome'));
const Profile = lazy(() => import('./pages/Workspace').then(page => ({ default: page.Profile })));
const Risks = lazy(() => import('./pages/Workspace').then(page => ({ default: page.Risks })));
const StudentHomeworks = lazy(() => import('./pages/Homework').then(page => ({ default: page.StudentHomeworks })));
const RequiredSecondStep = lazy(() => import('./pages/SecondStep').then(page => ({ default: page.RequiredSecondStep })));
const StaffScope = lazy(() => import('./pages/StaffScope'));
const LoginCode = lazy(() => import('./pages/LoginCode'));
const StudentPapers = lazy(() => import('./pages/StudentPapers'));
const StudentTransfer = lazy(() => import('./pages/StudentTransfer'));
const StudyAssignment = lazy(() => import('./pages/StudyAssignment'));
const StudyAttendance = lazy(() => import('./pages/StudyAttendance'));
const StudyCalendar = lazy(() => import('./pages/StudyCalendar'));
const TeacherNotes = lazy(() => import('./pages/TeacherNotes'));
const TermChange = lazy(() => import('./pages/TermChange'));
const Weekly = lazy(() => import('./pages/Weekly'));

const noStudents = teacher => 'Size atanmış öğrenci yok. Müdürünüz ' + (teacher ? 'sizi ders programına ekleyebilir veya ' : '') + 'Öğretmenler sayfasından öğrenci verebilir.';

const roleNames = {
  MUDUR: 'müdür', OGRETMEN: 'öğretmen', OGRENCI: 'öğrenci', VELI: 'veli',
  OGRENCI_KOCU: 'öğrenci koçu', REHBERLIKCI: 'rehberlik',
};

// Öğrenci kaydında zorunlu alanlar, formdaki sırayla.
const studentMessages = {
  first_name: 'Öğrencinin adını yazın.',
  last_name: 'Öğrencinin soyadını yazın.',
  class_branch: 'Sınıfı veya şubeyi yazın, en çok 20 karakter.',
  email: 'Geçerli bir e-posta adresi yazın.',
  password: 'Öğrenci için bir şifre belirleyin.',
};

const staffMessages = {
  first_name: 'Personelin adını yazın.',
  last_name: 'Personelin soyadını yazın.',
  email: 'Geçerli bir e-posta adresi yazın.',
  password: 'Personel için bir şifre belirleyin.',
};

const homeworkMessages = {
  title: 'Ödev başlığını yazın.',
  due_date: 'Son teslim tarihini ve saatini seçin.',
};

// Sunucunun reddettiği alanları formdaki açıklamalarla eşleştirir.
const rejectedFields = (detail, messages) => Object.fromEntries((Array.isArray(detail) ? detail : [])
  .map(({ loc }) => loc?.at(-1)).filter(name => Object.hasOwn(messages, name)).map(name => [name, messages[name]]));

function showErrors(form, setErrors, errors) {
  setErrors(errors);
  // Hata metni alana bağlandıktan sonra odaklanır, ekran okuyucu hatayı da okur.
  setTimeout(() => form.elements[Object.keys(errors)[0]]?.focus());
}

const accountOf = user => user ? user.tenant_id + ':' + user.id : null;

export default function App() {
  const { token, active } = useSyncExternalStore(session.subscribe, session.state);
  const [loaded, setLoaded] = useState(null);
  const [error, setError] = useState('');
  const [toast, setToast] = useState(null);
  // Hesap yalnız elde tutulan anahtar ona aitse gösterilir. Çıkış ve hesap değişiminde eski bilgi aynı anda kalkar.
  const me = loaded && token && readToken(token).account === accountOf(loaded) ? loaded : null;

  useEffect(() => {
    const finish = () => session.finish().catch(() => {}); // Bağlantı yoksa işaret kalır, sonra yeniden denenir.
    finish();
    window.addEventListener('online', finish);
    return () => window.removeEventListener('online', finish);
  }, []);

  useEffect(() => {
    if (!active) return;
    let disposed = false;
    let controller;
    const renew = () => session.renew().catch(() => {
      if (!disposed) setError('Oturum yenilenemedi. Bağlantınızı kontrol edin.');
    });
    if (!token) {
      setError('');
      renew();
      return () => { disposed = true; };
    }
    const verify = () => {
      controller?.abort();
      const request = new AbortController();
      controller = request;
      authFetch(`${API_BASE}/users/me`, { signal: request.signal, cache: 'no-store' })
        .then(async res => {
          if (request.signal.aborted) return;
          if (res.status === 403) return session.close();
          if (!res.ok) throw new Error();
          const account = await res.json();
          if (!account.id || !account.tenant_id || !Object.hasOwn(roleNames, account.role)) throw new Error();
          if (request.signal.aborted) return;
          setLoaded(account);
          setError('');
        })
        .catch(() => {
          if (!request.signal.aborted) setError('Hesap bilgileri yüklenemedi.');
        });
    };
    verify();
    // Cihazın saati ileriyse yeni anahtar da süresi dolmuş görünür, alt sınır art arda yenilemeyi önler.
    const timer = setTimeout(renew, Math.max(readToken(token).expires - Date.now() - 30000, 60000));
    window.addEventListener('focus', verify);
    return () => {
      disposed = true;
      clearTimeout(timer);
      controller?.abort();
      window.removeEventListener('focus', verify);
    };
  }, [token, active]);

  if (active && !me) return (
    <main className="p-8 text-center">
      {error || 'Oturum doğrulanıyor…'}
      {error && <div className="mt-4 space-x-4">
        <button onClick={() => window.location.reload()}>Tekrar dene</button>
        <button onClick={() => session.close({ unfinished: true })}>Çıkış yap</button>
      </div>}
    </main>
  );
  if (me?.second_step_missing) return <PageBoundary dark={localStorage.getItem('theme') === 'dark'} onBack={() => session.close({ unfinished: true })}>
    <RequiredSecondStep dark={localStorage.getItem('theme') === 'dark'} onDone={() => setLoaded(account => ({ ...account, second_step_missing: false }))} />
  </PageBoundary>;
  return <Panel updateMe={setLoaded} key={me ? `${accountOf(me)}:${me.role}` : 'login'} me={me}
    toast={toast?.owner === accountOf(me) ? toast : null} setToast={setToast} />;
}

function Panel({ me, updateMe, toast, setToast }) {
  const unsaved = useRef(false);
  const leaving = useRef(false);
  const notify = (text, error = false, owner = accountOf(me)) => setToast({ text, error, owner });
  const [confirming, setConfirming] = useState(null);
  const [loginError, setLoginError] = useState('');
  const [darkMode, setDarkMode] = useState(() => {
    return localStorage.getItem('theme') === 'dark';
  });

  const isLoggedIn = Boolean(me);
  const [email, setEmail] = useState(me?.email || '');
  const [password, setPassword] = useState('');
  const [subdomain, setSubdomain] = useState('');
  const [recovery, setRecovery] = useState(null);
  const [signingIn, setSigningIn] = useState(false);
  const [secondCode, setSecondCode] = useState(null); // Hesap kod istiyorsa metin, istemiyorsa null.
  const currentRoles = me ? [roleNames[me.role]] : [];
  const hasRole = role => currentRoles.includes(role);
  const isMudur = hasRole('müdür');
  const isTeacher = hasRole('öğretmen');
  const isStudent = hasRole('öğrenci');
  const isParent = hasRole('veli');
  const canReadNotifications = isParent || isStudent || isMudur || isTeacher || ['OGRENCI_KOCU', 'REHBERLIKCI'].includes(me?.role);
  const isCoach = me?.role === 'OGRENCI_KOCU';
  const canCall = isMudur || isCoach || me?.role === 'REHBERLIKCI';
  const attendanceUser = isMudur || isTeacher || isCoach ? `${me.tenant_id}:${me.id}` : null;
  const [studentError, setStudentError] = useState('');
  const scope = me ? `${me.tenant_id}:${me.id}` : '';
  const [activeTab, setActiveTab] = useState(() => {
    const saved = sessionStorage.getItem(`studyTab:${scope}`);
    if (saved === 'profile' || saved === 'exams') return saved;
    if (saved === 'weekly' && (isTeacher || isMudur || isStudent || isParent)) return saved;
    if (saved === 'finance' && isParent) return saved;
    if (saved === 'notes' && (isTeacher || isMudur || isParent)) return saved;
    if (saved === 'students' && !isParent && !isStudent) return saved;
    if (saved === 'homeworks' && (isStudent || isParent || isTeacher || isMudur)) return saved;
    if (saved === 'notifications' && canReadNotifications) return saved;
    if (['settings', 'finances', 'staff', 'candidates'].includes(saved) && isMudur) return saved;
    if (saved === 'calls' && canCall) return saved;
    if (isStudent || isParent) return ['attendance', 'studies'].includes(saved) ? saved : 'home';
    return attendanceUser && ['studyAttendance', 'studies'].includes(saved) ? saved : 'dashboard';
  });

  useEffect(() => {
    if (scope) sessionStorage.setItem(`studyTab:${scope}`, activeTab);
  }, [activeTab, scope]);

  // Tarayıcı bu başlığı sekmede ve baskının kenarında gösterir.
  const pageName = me && (activeTab === 'profile' ? 'Profilim' : linksFor(me.role).find(([key]) => key === activeTab)?.[1]);
  const institution = me?.tenant_name;
  useEffect(() => {
    document.title = [pageName, institution].filter(Boolean).join(' · ') || 'Dershane';
  }, [pageName, institution]);

  const [children, setChildren] = useState(null);
  const [childId, setChildId] = useState('');
  const [childError, setChildError] = useState(false);
  useEffect(() => {
    if (!isParent) return;
    const controller = new AbortController();
    getChildren(controller.signal).then(list => {
      if (controller.signal.aborted) return;
      const previous = sessionStorage.getItem(`studyChild:${scope}`);
      setChildren(list);
      setChildId(list.find(c => c.id === previous)?.id || list[0]?.id || '');
    }).catch(() => { if (!controller.signal.aborted) setChildError(true); });
    return () => controller.abort();
  }, [isParent, scope]);

  const [staffList, setStaffList] = useState([]);
  const [staffLoading, setStaffLoading] = useState(true);
  const [staffError, setStaffError] = useState('');

  const [students, setStudents] = useState([]);
  const [studentsLoading, setStudentsLoading] = useState(true);
  const [studentVersion, refreshStudents] = useState(0);
  const [enrolmentVersion, refreshEnrolments] = useState(0);
  const [paperVersion, refreshPapers] = useState(0);
  const [homeworks, setHomeworks] = useState([]);
  const [portalData, setPortalData] = useState(null);
  // Taksitleri yalnız ödeme sorumlusu, öğrencinin diğer bilgilerini yalnız yetkili veli açar.
  const opens = (child, tab) => tab === 'finance' ? child.payer : ['profile', 'notifications'].includes(tab) || child.guardian;
  const child = isParent ? children?.find(c => c.id === childId) : null;
  const openChild = child && opens(child, activeTab) ? child.id : '';
  const studentId = isStudent ? me.id : openChild;

  useEffect(() => {
    if (!studentId || !['homeworks', 'finance'].includes(activeTab)) return;
    const controller = new AbortController();
    const url = activeTab === 'homeworks' ? '/homeworks/student/' + studentId :
      '/portal/my-contracts?student_id=' + studentId;
    setPortalData(null);
    api.get(url, { signal: controller.signal }).then(({ data }) => {
      if (controller.signal.aborted) return;
      if (!Array.isArray(data) || (activeTab === 'finance' && data.some(c => c.student_id !== studentId))) {
        throw new Error('Öğrenci verisi eşleşmedi.');
      }
      setPortalData({ studentId, tab: activeTab, rows: data });
    }).catch(() => {
      if (!controller.signal.aborted) setPortalData({ studentId, tab: activeTab, error: true });
    });
    return () => controller.abort();
  }, [studentId, activeTab]);

  const [scheduleLoading, setScheduleLoading] = useState(true);
  const [studySessions, setStudySessions] = useState([]);
  const [scheduleVersion, setScheduleVersion] = useState(0);
  const [scheduleError, setScheduleError] = useState('');
  // Müdürün takvimi ve günlük durumu kendi verisini yükler.
  const showingSchedule = !isMudur && (activeTab === 'studies' || activeTab === 'dashboard');
  const [calendarFocus, setCalendarFocus] = useState({ key: 0 });
  const [roomFilter, setRoomFilter] = useState('');
  const [noteVersion, setNoteVersion] = useState(0);
  const [studySubject, setStudySubject] = useState('');

  useEffect(() => {
    if (!showingSchedule || (!attendanceUser && !isStudent && !openChild)) {
      setStudySessions([]);
      return;
    }
    const controller = new AbortController();
    setScheduleError('');
    setScheduleLoading(true);
    setStudySessions([]);
    getSchedule(controller.signal, openChild)
      .then(rows => { if (!controller.signal.aborted) setStudySessions(rows); })
      .catch(() => { if (!controller.signal.aborted) setScheduleError('Etüt programı yüklenemedi.'); })
      .finally(() => { if (!controller.signal.aborted) setScheduleLoading(false); });
    return () => controller.abort();
  }, [attendanceUser, isStudent, openChild, scheduleVersion, showingSchedule]);

  const [todayLessons, setTodayLessons] = useState(null);
  useEffect(() => {
    if (!isTeacher || activeTab !== 'dashboard') return;
    const controller = new AbortController();
    setTodayLessons(null);
    getTodayLessons(controller.signal)
      .then(rows => { if (!controller.signal.aborted) setTodayLessons({ rows }); })
      .catch(() => { if (!controller.signal.aborted) setTodayLessons({ rows: [], failed: true }); });
    return () => controller.abort();
  }, [isTeacher, activeTab]);

  function openAttendance(day, id, kind = 'study') {
    sessionStorage.setItem(`attendanceKind:${attendanceUser}`, kind);
    sessionStorage.setItem(`attendanceDay:${attendanceUser}`, day);
    sessionStorage.setItem(`attendanceSession:${attendanceUser}`, id);
    setActiveTab('studyAttendance');
  }

  // Öğrenci & Ödev Form State'leri
  const [newFirstName, setNewFirstName] = useState('');
  const [newLastName, setNewLastName] = useState('');
  const [newClassBranch, setNewClassBranch] = useState('');
  const [classrooms, setClassrooms] = useState([]);
  useEffect(() => {
    if (!isMudur) return;
    const controller = new AbortController();
    api.get('/classrooms/', { signal: controller.signal }).then(({ data }) => {
      if (!controller.signal.aborted) setClassrooms(data);
    }).catch(() => { if (!controller.signal.aborted) setClassrooms(null); });
    return () => controller.abort();
  }, [isMudur, activeTab]);
  const [newPhone, setNewPhone] = useState('');
  const [newNumber, setNewNumber] = useState('');

  const [hwFile, setHwFile] = useState(null);
  const [hwSaving, setHwSaving] = useState(false);
  const [hwErrors, setHwErrors] = useState({});
  const [hwError, setHwError] = useState('');
  const [hwLoading, setHwLoading] = useState(false);
  const [newHwTitle, setNewHwTitle] = useState('');
  const [newHwDesc, setNewHwDesc] = useState('');
  const [newHwDueDate, setNewHwDueDate] = useState('');
  const [hwTargetType, setHwTargetType] = useState('grade');
  const [hwTargetValue, setHwTargetValue] = useState('');
  const [studentSearchQuery, setStudentSearchQuery] = useState('');

  const [studentErrors, setStudentErrors] = useState({});
  const [studentSaving, setStudentSaving] = useState(false);
  const [selectedStudentForModal, setSelectedStudentForModal] = useState(null);
  const [selectedStaffForRoles, setSelectedStaffForRoles] = useState(null);
  const [newStudentEmail, setNewStudentEmail] = useState('');
  const [newStudentPassword, setNewStudentPassword] = useState('');
  const currentUserName = me ? [me.first_name, me.last_name].join(' ').trim() || me.email : '';
  const tenantName = me?.tenant_name || '';

  const [newStaffFirstName, setNewStaffFirstName] = useState('');
  const [newStaffLastName, setNewStaffLastName] = useState('');
  const [newStaffEmail, setNewStaffEmail] = useState('');
  const [newStaffPassword, setNewStaffPassword] = useState('');
  const [newStaffRole, setNewStaffRole] = useState('OGRETMEN'); 
  const [newStaffBranch, setNewStaffBranch] = useState('');
  const [staffErrors, setStaffErrors] = useState({});
  const [staffSaving, setStaffSaving] = useState(false);
  const [staffVersion, refreshStaff] = useState(0);
  const [scopeFor, setScopeFor] = useState(null);
  const [loginCode, setLoginCode] = useState(null);

  useEffect(() => {
    localStorage.setItem('theme', darkMode ? 'dark' : 'light');
  }, [darkMode]);

  // Öğrenci listesini çekme
  useEffect(() => {
    if (!isMudur && !isTeacher && !['OGRENCI_KOCU', 'REHBERLIKCI'].includes(me?.role)) return;
    setStudentError('');
    setStudentsLoading(true);
    authFetch(`${API_BASE}/users/?role=OGRENCI`, { method: 'GET' })
      .then((res) => {
        if (!res.ok) throw new Error(`HTTP error! status: ${res.status}`);
        return res.json();
      })
      .then((data) => {
        const formatted = data.map((s) => ({
          id: s.id || s.user_id,
          firstName: s.first_name || 'İsimsiz',
          lastName: s.last_name || '',
          name: `${s.first_name || ''} ${s.last_name || ''}`.trim() || 'Öğrenci',
          grade: s.class_branch || (s.grade_level ? `${s.grade_level}. Sınıf` : '—'),
          number: s.student_number || '',
          email: s.email,
          phone: s.phone || '—',
          status: s.is_active !== false ? 'Aktif' : 'Pasif',
          standing: standingOf(s), // Listede görünen durum: Aktif, Mezun, Ayrıldı, Dondurdu veya Pasif.
          erased: s.erased, // Adı yalnız süresi dolmayan sözleşmesi için duruyor, hesap yeniden açılamaz.
          targetUniversity: s.target_university || 'Belirtilmemiş',
          targetDepartment: s.target_department || 'Belirtilmemiş',
          exams: `Hedef: ${s.target_university || 'Seçilmedi'} / ${s.target_department || 'Seçilmedi'}`,
        }));
        setStudents(formatted);
      })
      .catch(() => setStudentError('Öğrenci listesi alınamadı. Sayfayı yenileyin.'))
      .finally(() => setStudentsLoading(false));
  }, [isMudur, isTeacher, me?.role, studentVersion]);

  useEffect(() => {
    if (!isMudur) return;
    let failed = false;
    let stale = false;

    const rolesToFetch = [
      { queryRole: 'OGRETMEN', label: 'öğretmen' },
      { queryRole: 'MUDUR', label: 'müdür' },
      { queryRole: 'VELI', label: 'veli' },
      { queryRole: 'REHBERLIKCI', label: 'rehberlik' },
      { queryRole: 'OGRENCI_KOCU', label: 'öğrenci koçu' },
    ];

    Promise.all(
      rolesToFetch.map(({ queryRole, label }) =>
        authFetch(`${API_BASE}/users/?role=${queryRole}`, { method: 'GET' })
          .then((res) => {
            if (!res.ok) throw new Error(`HTTP error! status: ${res.status}`);
            return res.json();
          })
          .then((list) => list.map((u) => ({ ...u, _roleLabel: label })))
          .catch(() => {
            failed = true;
            return [];
          })
      )
    )
      .then((results) => {
        if (stale) return;
        const mergedMap = new Map();

        results.flat().forEach((u) => {
          const userId = u.id || u.user_id || u.email;
          if (!userId) return;

          const fullName =
            `${u.first_name || ''} ${u.last_name || ''}`.trim() ||
            u.full_name ||
            u.name ||
            u.email ||
            'Personel';

          const incomingRoles =
            Array.isArray(u.roles) && u.roles.length > 0
              ? u.roles.map((r) => String(r).toLowerCase())
              : [roleNames[u.role] || u._roleLabel].filter(Boolean);

          if (mergedMap.has(userId)) {
            const existing = mergedMap.get(userId);
            existing.roles = Array.from(new Set([...existing.roles, ...incomingRoles]));
          } else {
            mergedMap.set(userId, {
              id: u.id || u.user_id,
              name: fullName,
              email: u.erased ? 'Verileri silindi' : u.email || '-',
              active: u.is_active,
              roles: Array.from(new Set(incomingRoles)),
              branch: u.branch || '',
              secondStep: u.second_step,
              scope: u.scope,
            });
          }
        });

        const formattedStaff = Array.from(mergedMap.values());
        if (formattedStaff.length > 0) {
          setStaffList(formattedStaff);
        }
        setStaffError(failed ? 'Personel listesinin tamamı alınamadı. Sayfayı yenileyin.' : '');
      })
      .catch(() => {
        setStaffError('Personel listesi alınamadı. Sayfayı yenileyin.');
      })
      .finally(() => setStaffLoading(false));
    return () => { stale = true; };
  }, [isMudur, staffVersion]);

  useEffect(() => {
    if (!isMudur && !isTeacher) return;
    if (activeTab !== 'homeworks' && (isMudur || activeTab !== 'dashboard')) return;
    const controller = new AbortController();
    setHwLoading(true);
    setHwError('');
    api.get('/homeworks/', { signal: controller.signal }).then(({ data }) => {
      if (!controller.signal.aborted) setHomeworks(data);
    }).catch(() => {
      if (!controller.signal.aborted) setHwError('Ödevler alınamadı. Sayfayı yenileyip tekrar deneyin.');
    }).finally(() => {
      if (!controller.signal.aborted) setHwLoading(false);
    });
    return () => controller.abort();
  }, [isMudur, isTeacher, me?.role, activeTab]);

  const handleLogin = async (e) => {
    e.preventDefault();
    if (signingIn) return;
    setRecovery(null);
    setLoginError('');
    setSigningIn(true);
    try {
      await session.open(async () => {
        const response = await fetch(`${API_BASE}/auth/login`, {
          method: 'POST',
          credentials: 'include',
          headers: {
            'Content-Type': 'application/json',
          },
          body: JSON.stringify({
            email,
            password,
            subdomain: subdomain.trim() || undefined,
            second_code: secondCode?.trim() || undefined,
          }),
          signal: AbortSignal.timeout(20000),
        });

        if (response.ok) {
          const data = await response.json();
          if (!data.access_token) throw new Error('Oturum açılamadı.');
          setToast(null);
          return data.access_token;
        }
        const errData = await response.json().catch(() => ({}));
        if (response.status === 428 && secondCode === null) {
          setSecondCode('');
          return null;
        }
        setLoginError(plainReason(errData.detail, response.status,
          response.status === 401 ? 'E-posta veya şifre hatalı.' : 'Giriş yapılamadı. Bilgileri kontrol edip biraz sonra tekrar deneyin.'));
        return null;
      });
    } catch (err) {
      console.error('Login bağlantı hatası:', err);
      setLoginError('Giriş yapılamadı. İnternet bağlantınızı kontrol edip tekrar deneyin.');
    } finally {
      setSigningIn(false);
    }
  };

  const handleAddStudent = async (e) => {
    e.preventDefault();
    if (studentSaving) return;
    const form = e.currentTarget;

    const cleanFirst = newFirstName.trim();
    const cleanLast = newLastName.trim();
    const generatedEmail = newStudentEmail.trim();
    const values = { first_name: cleanFirst, last_name: cleanLast, class_branch: newClassBranch.trim(),
      email: form.elements.email.validity.typeMismatch ? '' : generatedEmail, password: newStudentPassword };
    const missing = Object.keys(studentMessages).filter(name => !values[name]);
    if (missing.length) return showErrors(form, setStudentErrors, Object.fromEntries(missing.map(name => [name, studentMessages[name]])));

    const parsedGrade = parseInt(newClassBranch, 10);
    const payload = {
      email: generatedEmail,
      password: newStudentPassword,
      first_name: cleanFirst,
      last_name: cleanLast,
      role: 'OGRENCI',
      phone: newPhone.trim() || null,
      class_branch: newClassBranch.trim(),
      student_number: newNumber.trim() || null,
      classroom_id: new FormData(form).get('classroom_id') || null,
      grade_level: Number.isNaN(parsedGrade) ? null : parsedGrade,
    };

    setStudentErrors({});
    setStudentSaving(true);
    try {
      const response = await authFetch(`${API_BASE}/users/`, {
        method: 'POST',
        body: JSON.stringify(payload),
      });

      if (response.ok) {
        const added = await response.json();
        const createdByLabel = currentUserName || email || 'Yönetici';

        setStudents((prev) => [
          {
            id: added.id,
            firstName: added.first_name || cleanFirst,
            lastName: added.last_name || cleanLast,
            name: `${added.first_name || cleanFirst} ${added.last_name || cleanLast}`.trim(),
            grade: added.class_branch || '—',
            number: added.student_number || '',
            phone: added.phone || newPhone || '—',
            status: added.is_active === false ? 'Pasif' : 'Aktif',
            standing: standingOf(added),
            targetUniversity: 'Belirtilmemiş',
            targetDepartment: 'Belirtilmemiş',
            createdByName: createdByLabel,
            institutionName: tenantName,
          },
          ...prev,
        ]);

        setNewFirstName('');
        setNewLastName('');
        setNewClassBranch('');
        setNewPhone('');
        setNewNumber('');
        setNewStudentEmail('');
        setNewStudentPassword('');
        notify('Öğrenci kaydedildi.');
      } else {
        const { detail } = await response.json().catch(() => ({}));
        const rejected = rejectedFields(detail, { ...studentMessages, student_number: 'Numarayı harf veya rakamla başlatın. Boşluk kullanmayın.' });
        if (response.status === 400 && typeof detail === 'string') rejected.email = plainReason(detail, 400, 'Bu e-posta adresi kullanılamadı. Adresi kontrol edin.');
        else if (response.status === 409) rejected.student_number = plainReason(detail, 409, 'Bu öğrenci numarası kullanılamadı.');
        else if (response.status === 404) rejected.classroom_id = 'Bu derslik artık kayıtlı değil. Başka bir derslik seçin.';
        if (Object.keys(rejected).length) showErrors(form, setStudentErrors, rejected);
        else notify('Öğrenci eklenemedi. ' + plainReason(detail, response.status, 'Bilgileri kontrol edip tekrar deneyin.'), true);
      }
    } catch (err) {
      console.error('Öğrenci ekleme hatası:', err);
      notify('Kaydın sonucu doğrulanamadı. Tekrar eklemeden önce sayfayı yenileyip listeyi kontrol edin.', true);
    } finally {
      setStudentSaving(false);
    }
  };

  const handleAddHomework = async (e) => {
    e.preventDefault();
    if (hwSaving) return;
    const form = e.currentTarget;
    const errors = {};
    if (!newHwTitle.trim()) errors.title = homeworkMessages.title;
    if (!newHwDueDate) errors.due_date = homeworkMessages.due_date;
    if (!hwTargetValue.trim()) errors.target = hwTargetType === 'grade' ? 'Sınıfın adını yazın.' : 'Öğrenciyi arayıp listeden seçin.';
    if (Object.keys(errors).length) return showErrors(form, setHwErrors, errors);
    // Geçersiz PDF'in açıklaması alanın yanında durur. Seçim düzeltilmeden ödev eksiz gönderilmez.
    const pdf = form.querySelector('input[type=file]');
    if (!pdf.validity.valid) return pdf.focus();

    const ids = hwTargetType === 'grade'
      ? students.filter(s => s.status === 'Aktif' && s.grade === hwTargetValue.trim() && s.grade !== '—').map(s => s.id)
      : [hwTargetValue];
    if (!ids.length) return showErrors(form, setHwErrors, { target: 'Bu sınıfta aktif öğrenci bulunamadı.' });
    setHwErrors({});
    setHwSaving(true);
    try {
      const payload = {
        title: newHwTitle, description: newHwDesc, student_ids: ids,
        due_date: newHwDueDate + ':00+03:00',
      };
      const { data } = hwFile
        ? await api.postForm('/homeworks/with-attachment', { payload: JSON.stringify(payload), file: hwFile })
        : await api.post('/homeworks/', payload);
      setHomeworks(prev => [data, ...prev.filter(hw => hw.id !== data.id)]);
    } catch (error) {
      const detail = error.response?.data?.detail;
      const rejected = rejectedFields(detail, homeworkMessages);
      if (error.response?.status === 404 && typeof detail === 'string') rejected.target = plainReason(detail, 404, 'Seçilen öğrenci bulunamadı.');
      if (Object.keys(rejected).length) showErrors(form, setHwErrors, rejected);
      else notify(reasonOf(error, error.response
        ? 'Ödev kaydedilemedi. Öğrenciyi ve teslim tarihini kontrol edin.'
        : 'Kaydın sonucu doğrulanamadı. Tekrar atamadan önce sayfayı yenileyip listeyi kontrol edin.'), true);
      return;
    } finally {
      setHwSaving(false);
    }

    setHwFile(null);
    setNewHwTitle('');
    setNewHwDesc('');
    setNewHwDueDate('');
    setHwTargetValue('');
    setStudentSearchQuery('');
    notify('Ödev atandı.');
  };

  const toggleStudentAccess = (student) => {
    if (!isMudur) return;
    const restore = student.status === 'Pasif';
    setConfirming({
      title: restore ? 'Öğrenciyi etkinleştir' : 'Öğrenciyi pasifleştir',
      confirmLabel: restore ? 'Etkinleştir' : 'Pasifleştir',
      children: student.name + (restore
        ? ' yeniden etkinleştirilsin mi? Öğrenci tekrar giriş yapabilir.'
        : ' pasifleştirilsin mi? Giriş erişimi kapanır, geçmiş kayıtlar korunur. Listede “Ayrıldı” görünür. Mezun olan veya kaydını donduran öğrenci için Yeni döneme geçiş bölümünü kullanın.'),
      onConfirm: async () => {
        try {
          if (restore) await api.patch('/users/' + student.id + '/reactivate', undefined, { timeout: 10000 });
          else await api.delete('/users/' + student.id, { timeout: 10000 });
          setStudents(prev => prev.map(s => s.id === student.id ? { ...s, status: restore ? 'Aktif' : 'Pasif', standing: restore ? 'Aktif' : 'Ayrıldı' } : s));
        } catch (err) {
          // Yanıt yoksa veya sunucu hata verdiyse sonuç belirsizdir, pencere yeniden göndermez.
          if (!(err.response?.status < 500)) throw err;
          return 'Öğrenci durumu değiştirilemedi. Listeyi yenileyip tekrar deneyin.';
        }
      },
      onDone: () => notify(restore ? 'Öğrenci etkinleştirildi.' : 'Öğrenci pasifleştirildi.'),
    });
  };

  const askLoginCode = person => {
    let given;
    setConfirming({
      title: 'Giriş kodu ver',
      confirmLabel: 'Kod oluştur',
      children: person.name + ' e-posta alamıyorsa veya ilk kez giriyorsa kullanın. Önce kişinin kimliğinden emin olun, kodu yalnız kendisine verin. '
        + 'Kişi bu kodla yeni şifresini belirler. Daha önce verilen kod geçersiz olur.',
      onConfirm: async () => {
        try {
          given = (await api.post(`/users/${person.id}/login-code`, undefined, { timeout: 10000 })).data;
        } catch (err) {
          if (!(err.response?.status < 500)) throw err;
          return reasonOf(err, 'Kod oluşturulamadı. Listeyi yenileyip tekrar deneyin.');
        }
      },
      onDone: () => setLoginCode({ ...person, ...given }),
    });
  };

  const askSecondStepReset = person => setConfirming({
    title: 'İki adımlı doğrulamayı sıfırla',
    confirmLabel: 'Sıfırla',
    children: person.name + ' telefonunu ve kurtarma kodlarını kaybettiyse kullanın. Önce kişinin kimliğinden emin olun. '
      + 'Açık oturumları kapanır, sonraki girişinde yalnız şifre istenir ve doğrulamayı yeniden kurabilir.',
    onConfirm: async () => {
      try {
        await api.delete(`/users/${person.id}/second-step`, { timeout: 10000 });
      } catch (err) {
        if (!(err.response?.status < 500)) throw err;
        if (err.response.status !== 404) return 'Doğrulama sıfırlanamadı. Listeyi yenileyip tekrar deneyin.';
      }
      setStaffList(prev => prev.map(st => st.id === person.id ? { ...st, secondStep: false } : st));
    },
    onDone: () => notify('İki adımlı doğrulama sıfırlandı.'),
  });

  // Hata metni döndürürse rol yeniden denenebilir. Hata fırlatırsa sonuç belirsizdir, pencere yeniden göndermez.
  const changeRole = async ({ id: staffId, role, current }) => {
    if (role === current) return 'Kaydetmek için farklı bir rol seçin.';
    try {
      const response = await authFetch(`${API_BASE}/users/${staffId}/role`, {
        method: 'PATCH',
        body: JSON.stringify({ role }),
        signal: AbortSignal.timeout(10000),
      });
      if (response.status >= 500) throw new Error('Sunucu hatası: ' + response.status);

      if (response.ok) {
        const updatedUser = await response.json();
        if (updatedUser.id === me.id && updatedUser.role !== me.role) {
          window.location.reload();
          return;
        }
        const nextRoles = [roleNames[updatedUser.role]];
        setStaffList((prev) =>
          prev.map((st) => (st.id === staffId ? { ...st, roles: nextRoles, scope: null } : st))
        );
        refreshStaff(v => v + 1);
      } else {
        const { detail } = await response.json().catch(() => ({}));
        return 'Rol güncellenemedi. ' + plainReason(detail, response.status, 'Listeyi yenileyip tekrar deneyin.');
      }
    } catch (err) {
      console.error('Rol güncelleme hatası:', err);
      throw err;
    }
  };

  const handleAddStaff = async (e) => {
    e.preventDefault();
    if (staffSaving) return;
    const form = e.currentTarget;
    const cleanFirst = newStaffFirstName.trim();
    const cleanLast = newStaffLastName.trim();
    const values = { first_name: cleanFirst, last_name: cleanLast, password: newStaffPassword,
      email: form.elements.email.validity.typeMismatch ? '' : newStaffEmail.trim() };
    const missing = Object.keys(staffMessages).filter(name => !values[name]);
    if (missing.length) return showErrors(form, setStaffErrors, Object.fromEntries(missing.map(name => [name, staffMessages[name]])));
    const roleMap = {
      OGRETMEN: 'öğretmen',
      MUDUR: 'müdür',
      VELI: 'veli',
      REHBERLIKCI: 'rehberlik',
      OGRENCI_KOCU: 'öğrenci koçu',
    };

    const payload = {
      email: newStaffEmail.trim(),
      password: newStaffPassword,
      first_name: cleanFirst,
      last_name: cleanLast,
      role: newStaffRole,
      ...(newStaffRole === 'OGRETMEN' ? { branch: newStaffBranch.trim() || 'Genel' } : {}),
    };

    setStaffErrors({});
    setStaffSaving(true);
    try {
      const response = await authFetch(`${API_BASE}/users/`, {
        method: 'POST',
        body: JSON.stringify(payload),
      });

      if (response.ok) {
        const created = await response.json();
        const mappedRole = roleMap[created.role] || roleMap[newStaffRole] || 'öğretmen';
        const fullName = `${created.first_name || cleanFirst} ${created.last_name || cleanLast}`.trim();

        const added = {
          id: created.id,
          name: created.branch ? `${fullName} (${created.branch})` : fullName,
          email: created.email || newStaffEmail.trim(),
          active: created.is_active,
          roles: [mappedRole],
          branch: created.branch || '',
          scope: limitedRoles.includes(mappedRole) ? { everyone: false, students: 0 } : null,
        };
        setStaffList((prev) => [added, ...prev]);

        setNewStaffFirstName('');
        setNewStaffLastName('');
        setNewStaffEmail('');
        setNewStaffPassword('');
        setNewStaffBranch('');
        notify('Personel kaydedildi.' + (added.scope ? ' Sorumlu olduğu öğrencileri seçin.' : ''));
        if (added.scope) setScopeFor(added);
      } else {
        const { detail } = await response.json().catch(() => ({}));
        const rejected = rejectedFields(detail, staffMessages);
        if (response.status === 400 && typeof detail === 'string') rejected.email = plainReason(detail, 400, 'Bu e-posta adresi kullanılamadı. Adresi kontrol edin.');
        if (Object.keys(rejected).length) showErrors(form, setStaffErrors, rejected);
        else notify('Personel eklenemedi. ' + plainReason(detail, response.status, 'Bilgileri kontrol edip tekrar deneyin.'), true);
      }
    } catch (err) {
      console.error('Personel ekleme hatası:', err);
      notify('Kaydın sonucu doğrulanamadı. Tekrar eklemeden önce sayfayı yenileyip listeyi kontrol edin.', true);
    } finally {
      setStaffSaving(false);
    }
  };

  const handleLogout = async () => {
    if (leaving.current) return;
    leaving.current = true;
    let failed = false;
    try {
      await api.post('/auth/logout', null, { withCredentials: true, timeout: 8000 });
    } catch (err) {
      failed = err.response?.status !== 401;
    }
    leaving.current = false;
    sessionStorage.removeItem(`studyTab:${scope}`);
    // Bu sırada başka sekmede başka hesap açıldıysa o oturuma dokunulmaz.
    const signedOut = readToken(session.state().token).account === scope;
    if (signedOut) session.close({ unfinished: failed });
    if (failed) notify(signedOut ? 'Bu cihazdan çıkıldı. Bağlantı kurulunca oturumunuz sunucuda da kapatılacak.'
      : 'Oturumlar kapatılamadı. Tekrar deneyin.', true, signedOut ? null : undefined);
  };

  const askToLeave = (children, onDone) => setConfirming({
    title: 'Kaydedilmemiş değişiklikler var', confirmLabel: 'Kaydetmeden çık', children, onDone,
  });

  const openTab = tab => {
    if (tab === 'studies') {
      setStudySubject('');
      setScheduleVersion(v => v + 1);
    }
    // Önceki öğrenci ve konu, sayfadan çıkınca etüt formunda kalmaz.
    setCalendarFocus(prev => ({ key: prev.key + 1 }));
    setActiveTab(tab);
  };

  // Aramadan veya günlük durumdan gelen seçim, sayfa açıldıktan sonra uygulanır.
  const go = (tab, then) => {
    const open = () => {
      openTab(tab);
      // Ders programı değişince personelin gördüğü öğrenci sayısı da değişir.
      if (tab === 'staff') refreshStaff(v => v + 1);
      then?.();
    };
    if (unsaved.current && tab !== activeTab) askToLeave('Bu sayfadan çıkarsanız değişiklikler silinir.', open);
    else open();
  };
  const openCalendar = (focus = {}, nextRoom = '') => go('studies', () => {
    setCalendarFocus(prev => ({ ...focus, key: prev.key + 1 }));
    setRoomFilter(nextRoom);
  });
  const openPending = row => openCalendar({ session: row.id,
    day: new Date(row.start_datetime).toLocaleDateString('sv-SE', { timeZone: 'Europe/Istanbul' }) });

  // Arama yalnız bu hesabın zaten açabildiği listelerden beslenir.
  const canListStudents = isMudur || isTeacher || ['OGRENCI_KOCU', 'REHBERLIKCI'].includes(me?.role);
  const searchGroups = [
    canListStudents && { title: 'Öğrenciler', items: students.map(s => ({ id: 'student-' + s.id, label: s.name, hint: s.grade,
      run: () => go('students', () => setSelectedStudentForModal(s)) })) },
    isMudur && { title: 'Öğretmenler', items: staffList.filter(st => st.active !== false && st.roles.includes(roleNames.OGRETMEN))
      .map(st => ({ id: 'teacher-' + st.id, label: st.name, hint: st.branch, run: () => openCalendar({ teacher: st.id }) })) },
    isMudur && { title: 'Sınıflar', items: (classrooms || []).map(row => ({ id: 'room-' + row.id, label: row.name, hint: row.capacity + ' kişilik',
      run: () => openCalendar({}, row.id) })) },
    isMudur && { title: 'İşlemler', always: true, items: [
      { id: 'add-study', label: 'Yeni etüt ekle', run: () => openCalendar({ add: true }) },
      { id: 'upload-exam', label: 'Deneme sonucu yükle', run: () => go('exams') },
      { id: 'mark-attendance', label: 'Yoklama al', run: () => go('studyAttendance') },
    ] },
  ].filter(Boolean);
  const searchNotice = (canListStudents && studentError) || (isMudur && (staffError || (!classrooms && 'Derslikler alınamadı.'))) || '';

  if (!isLoggedIn) {
    if (recovery === 'active') return <PageBoundary dark={darkMode} onBack={() => setRecovery(null)}>
      <PasswordReset dark={darkMode} onExit={success => setRecovery(success ? 'done' : null)} />
    </PageBoundary>;
    return (
      <div className={`min-h-screen flex items-center justify-center p-4 ${darkMode ? 'scheme-dark bg-slate-950 text-white' : 'bg-slate-100 text-slate-900'}`}>
        <Toast toast={toast} setToast={setToast} />
        <button
          onClick={() => setDarkMode(!darkMode)}
          className="absolute top-6 right-6 p-3 rounded-xl border flex items-center gap-2 text-sm font-medium shadow-sm"
        >
          {darkMode ? <Sun className="w-4 h-4 text-amber-400" /> : <Moon className="w-4 h-4" />}{' '}
          {darkMode ? 'Açık Mod' : 'Koyu Mod'}
        </button>
        <div className={`border rounded-2xl w-full max-w-md p-8 shadow-2xl ${darkMode ? 'bg-slate-900 border-slate-800' : 'bg-white border-slate-200'}`}>
          <div className="text-center mb-8">
            <h1 className="text-3xl font-bold tracking-tight">Dershane</h1>
            <p className="mt-2 text-sm opacity-75">Kurum hesabınızla giriş yapın</p>
          </div>
          {recovery === 'done' && <p role="status" className="mb-4 rounded-xl bg-emerald-500/10 p-3 text-sm">
            Parolanız güncellendi. Yeni parolanızla giriş yapın.
          </p>}
          <form onSubmit={handleLogin} className="space-y-4">
            {secondCode !== null ? <>
              <p>Bu hesapta iki adımlı doğrulama açık. Telefonunuzdaki uygulamanın gösterdiği kodu yazın.</p>
              <Input key="second" label="Doğrulama kodu" help="Telefonunuz yanınızda değilse kurtarma kodlarınızdan birini yazın." required autoFocus
                autoComplete="one-time-code" maxLength={20} value={secondCode} onChange={e => setSecondCode(e.target.value)} />
            </> : <>
            <InstitutionSearch code={subdomain} onChange={setSubdomain} dark={darkMode} />
            <Input label="E-posta" type="email" required autoComplete="username" placeholder="ornek@example.com"
              value={email} onChange={e => setEmail(e.target.value)} />
            <Input label="Şifre" type="password" required autoComplete="current-password" placeholder="••••••••"
              value={password} onChange={e => setPassword(e.target.value)} />
            </>}
            {loginError && <p role="alert" className="text-sm font-medium text-danger">{loginError}</p>}
            <button
              type="submit" disabled={signingIn}
              className="w-full bg-indigo-600 hover:bg-indigo-500 text-white font-medium py-3 rounded-xl shadow-lg flex items-center justify-center gap-2 mt-2"
            >
              <LogIn className="w-4 h-4" /> Giriş Yap
            </button>
          </form>
          {secondCode !== null ? <button type="button" className="mt-5 w-full text-sm font-medium text-indigo-700 in-[.scheme-dark]:text-indigo-300"
            disabled={signingIn} onClick={() => {
              setSecondCode(null);
              setPassword('');
              setLoginError('');
            }}>Başka hesapla giriş yap</button>
          : <button type="button" className="mt-5 w-full text-sm font-medium text-indigo-700 in-[.scheme-dark]:text-indigo-300"
            disabled={signingIn} onClick={() => {
              setPassword('');
              setEmail('');
              setSubdomain('');
              setLoginError('');
              setRecovery('active');
            }}>Şifremi unuttum / Parola yenile</button>}
        </div>
      </div>
    );
  }

  const workspace = {
    me, role: roleNames[me.role], active: activeTab, dark: darkMode,
    toggle: () => setDarkMode(v => !v),
    logout: () => {
      if (unsaved.current) askToLeave('Oturumu kapatırsanız bu sayfadaki değişiklikler silinir.', handleLogout);
      else handleLogout();
    },
    go, search: searchGroups, searchNotice, rooms: classrooms, room: roomFilter, setRoom: setRoomFilter, noteVersion,
    // Velinin hiçbir öğrencisi için açamadığı sayfa menüde de aramada da görünmez.
    shows: tab => !children?.length || children.some(c => opens(c, tab)),
  };

  // ÖĞRENCİ VEYA VELİ GÖRÜNÜMÜ
  if (isStudent || isParent) {
    const person = isStudent ? me : openChild && child;
    const selected = portalData?.studentId === studentId && portalData.tab === activeTab ? portalData : null;
    const contracts = activeTab === 'finance' ? selected?.rows : null;
    const studentProfile = {
      name: person ? [person.first_name, person.last_name].join(' ') : '',
      grade: person?.class_branch || person?.classroom_name || person?.grade_level || '—',
      phone: person?.phone || '—',
      status: person?.is_active === false ? 'Pasif' : 'Aktif',
      targetUniversity: person?.target_university || '—',
      targetDepartment: person?.target_department || '—',
      totalDebt: contracts?.reduce((sum, c) => sum + Number(c.total_amount), 0),
      paidAmount: contracts?.flatMap(c => c.installments).filter(i => i.status === 'PAID')
        .reduce((sum, i) => sum + Number(i.amount), 0),
    };

    // Çocuk seçim düğmeleri basılmaz, çıktının kime ait olduğu üst kimlikte yazar.
    const printed = person && activeTab !== 'notifications'
      ? [studentProfile.name, studentProfile.grade !== '—' && studentProfile.grade].filter(Boolean).join(' · ') : '';
    return (
      <Shell {...workspace} student={printed}>
          <Toast toast={toast} setToast={setToast} />
          {confirming && <ConfirmDialog {...confirming} onClose={() => setConfirming(null)} />}
          <div className="mx-auto w-full max-w-5xl space-y-6">
            {isParent && activeTab !== 'notifications' && (childError ? <p role="alert">Bağlı öğrenciler yüklenemedi.</p> :
              !children ? <p>Öğrenciler yükleniyor…</p> :
              !children.length ? <p>Bu veliye bağlı öğrenci bulunamadı.</p> :
              <div role="group" aria-label="Öğrenci" className="flex flex-wrap gap-2">
                {children.map(c => <button key={c.id} type="button" aria-pressed={c.id === childId} onClick={() => {
                  if (c.id === childId) return;
                  setPortalData(null);
                  setScheduleLoading(true);
                  setScheduleError('');
                  setStudySessions([]);
                  setChildId(c.id);
                  sessionStorage.setItem(`studyChild:${scope}`, c.id);
                }} className="focus-ring min-h-9 rounded-full border border-line-strong bg-surface px-4 py-1.5 text-sm font-medium wrap-anywhere aria-pressed:border-accent aria-pressed:bg-accent aria-pressed:text-white">
                  {c.first_name} {c.last_name}</button>)}
              </div>)}
            <PageBoundary key={activeTab}>
            {child && !openChild && <EmptyState icon={TriangleAlert} title="Bu bölümü görme yetkiniz yok"
              action={child.payer && <Button onClick={() => go('finance')}>Taksitleri aç</Button>}>
              {child.payer ? `Bu hesapla ${child.first_name} için yalnız sözleşme ve taksitleri görebilirsiniz.`
                : `${child.first_name} için sözleşme ve taksitleri ödeme sorumlusu görür.`} Değişiklik için kurumla görüşün.
            </EmptyState>}
            {activeTab === 'notifications' && <Notifications dark={darkMode} />}
            {activeTab === 'home' && person && <PortalHome key={studentId} name={isStudent ? person.first_name : studentProfile.name}
              studentId={studentId} childId={childId} go={go} />}
            {activeTab === 'notes' && isParent && person && <TeacherNotes role={me.role} childId={childId}
              onDecision={() => setNoteVersion(v => v + 1)} />}
            {activeTab === 'profile' && <Profile me={me} role={roleNames[me.role]} dark={darkMode} students={children} updateMe={updateMe} />}
            {activeTab === 'weekly' && person && <Weekly key={studentId} me={me} childId={childId} dark={darkMode} />}
            {activeTab === 'profile' && isParent && person?.guardian && (
              <div className={`p-8 rounded-2xl border shadow-sm ${darkMode ? 'bg-slate-900 border-slate-800' : 'bg-white border-slate-200'}`}>
                <h2 className="text-xl font-bold mb-6">Seçili öğrenci</h2>
                <div className="flex items-center gap-4 pb-6 border-b border-slate-800">
                  <div className="bg-emerald-600 text-white w-14 h-14 rounded-2xl flex items-center justify-center font-bold text-xl">
                    {studentProfile.name.charAt(0)}
                  </div>
                  <div>
                    <h2 className="text-xl font-bold">{studentProfile.name}</h2>
                    <p className="text-sm opacity-80">
                      Sınıf/Şube: {studentProfile.grade} • Durum:{' '}
                      <span className="text-emerald-700 in-[.scheme-dark]:text-emerald-300 font-semibold">{studentProfile.status}</span>
                    </p>
                  </div>
                </div>
                <div className="grid sm:grid-cols-2 gap-4 pt-6 text-sm">
                  <div className={`p-4 rounded-2xl border ${darkMode ? 'bg-slate-950 border-slate-800' : 'bg-slate-50 border-slate-200'}`}>
                    <span className="text-xs opacity-75 uppercase">Öğrenci Telefon</span>
                    <p className="font-bold mt-1">{studentProfile.phone}</p>
                  </div>
                  <div className={`p-4 rounded-2xl border ${darkMode ? 'bg-slate-950 border-slate-800' : 'bg-slate-50 border-slate-200'}`}>
                    <span className="text-xs opacity-75 uppercase">Hedef Üniversite / Bölüm</span>
                    <p className="font-bold mt-1 text-emerald-700 in-[.scheme-dark]:text-emerald-300">
                      {studentProfile.targetUniversity} - {studentProfile.targetDepartment}
                    </p>
                  </div>
                </div>
              </div>
            )}

            {activeTab === 'exams' && person && <Exams key={person.id} studentId={person.id} dirtyRef={unsaved}
              onStudy={isStudent ? subject => go('studies', () => setStudySubject(subject)) : undefined} />}
            {activeTab === 'attendance' && person && (
              <AttendanceHistory key={person.id} studentId={person.id} childId={childId} />
            )}

            {person && ['homeworks', 'finance'].includes(activeTab) && (
              !selected ? <p>Öğrenci bilgileri yükleniyor…</p> :
              selected.error ? <p role="alert">Öğrenci bilgileri alınamadı.</p> :
              selected.rows.length === 0 && <p>{studentProfile.name} için {activeTab === 'finance' ? 'sözleşme' : 'ödev'} bulunamadı.</p>
            )}
            {activeTab === 'homeworks' && person && selected?.rows?.length > 0 && (
              <StudentHomeworks key={studentId} rows={selected.rows} onSubmit={isStudent ? result =>
                setPortalData(prev => prev?.studentId === studentId && prev.tab === 'homeworks'
                  ? { ...prev, rows: prev.rows.map(row => row.submission_id === result.submission_id
                    ? { ...row, ...result } : row) } : prev) : undefined} />
            )}

            {activeTab === 'studies' && isStudent && <PageBoundary section>
              <Booking key={studySubject} minutes={me.study_minutes} subject={studySubject} />
            </PageBoundary>}
            {activeTab === 'studies' && person && (
              <div className={`border rounded-2xl overflow-x-auto shadow-sm ${darkMode ? 'bg-slate-900 border-slate-800' : 'bg-white border-slate-200'}`}>
                <div className="p-6 border-b border-slate-800">
                  <h1 className="text-xl font-bold">Planlanan Etüt Programı · {studentProfile.name}</h1>
                  {scheduleError && <p role="alert">{scheduleError}</p>}
                </div>
                <table className="w-full text-left text-sm">
                  <thead className="max-sm:sr-only">
                    <tr className={`border-b text-xs uppercase ${darkMode ? 'border-slate-800 text-slate-400 bg-slate-950' : 'border-slate-200 text-slate-500 bg-slate-50'}`}>
                      <th className="p-4">Konu</th>
                      <th className="p-4">Ders</th>
                      <th className="p-4">Derslik</th>
                      {isParent && <th className="p-4">Yoklama</th>}
                      <th className="p-4 text-right">Tarih / Saat</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-slate-500/20">
                    {scheduleLoading && <tr><td className="p-5" colSpan={isParent ? 5 : 4}>Program yükleniyor…</td></tr>}
                    {!scheduleLoading && !studySessions.length && !scheduleError && <tr><td colSpan={isParent ? 5 : 4} className="p-5">Henüz onaylı etüt veya görüşme yok.</td></tr>}
                    {studySessions.map((session) => (
                      <tr key={session.id} className="max-sm:grid max-sm:grid-cols-2 max-sm:gap-1.5 max-sm:p-4">
                        <td className="sm:p-4 max-sm:col-span-2 break-words font-semibold">{session.topic}</td>
                        <td className="sm:p-4 max-sm:col-span-2 break-words">{session.subject}</td>
                        <td className="sm:p-4 text-sm opacity-75 max-sm:col-span-2">{session.classroomName}</td>
                        {isParent && <td className="sm:p-4">
                          <span className="sm:hidden">Yoklama · </span>
                          {{ present: 'Var', absent: 'Yok', late: 'Geç', excused: 'İzinli' }[session.attendance] || 'İşaretlenmedi'}
                        </td>}
                        <td className="sm:p-4 sm:text-right tabular-nums text-indigo-700 in-[.scheme-dark]:text-indigo-300 font-semibold">{session.date}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}

            {activeTab === 'finance' && isParent && person && contracts?.length > 0 && (
              <div className="grid sm:grid-cols-2 xl:grid-cols-3 gap-6">
                <div className={`p-6 rounded-2xl border shadow-sm ${darkMode ? 'bg-slate-900 border-slate-800' : 'bg-white border-slate-200'}`}>
                  <p className="text-xs font-semibold opacity-75 uppercase">Toplam Tutar</p>
                  <h3 className="text-3xl font-bold tabular-nums mt-2 text-indigo-700 in-[.scheme-dark]:text-indigo-300">
                    {studentProfile.totalDebt?.toLocaleString() ?? '—'} TL
                  </h3>
                </div>
                <div className={`p-6 rounded-2xl border shadow-sm ${darkMode ? 'bg-slate-900 border-slate-800' : 'bg-white border-slate-200'}`}>
                  <p className="text-xs font-semibold opacity-75 uppercase">Ödenen</p>
                  <h3 className="text-3xl font-bold tabular-nums mt-2 text-emerald-700 in-[.scheme-dark]:text-emerald-300">
                    {studentProfile.paidAmount?.toLocaleString() ?? '—'} TL
                  </h3>
                </div>
                <div className={`p-6 rounded-2xl border shadow-sm ${darkMode ? 'bg-slate-900 border-slate-800' : 'bg-white border-slate-200'}`}>
                  <p className="text-xs font-semibold opacity-75 uppercase">Kalan Borç</p>
                  <h3 className="text-3xl font-bold tabular-nums mt-2 text-amber-700 in-[.scheme-dark]:text-amber-300">
                    {studentProfile.totalDebt == null || studentProfile.paidAmount == null ? '—' : (studentProfile.totalDebt - studentProfile.paidAmount).toLocaleString()} TL
                  </h3>
                </div>
              </div>
            )}
            </PageBoundary>
          </div>
      </Shell>
    );
  }

  const daily = [...studySessions.filter(s => s.day === today()), ...(isTeacher && todayLessons?.rows || [])]
    .sort((a, b) => a.startsAt - b.startsAt);
  const flowReady = attendanceUser && !scheduleLoading && (isTeacher ? todayLessons : !scheduleError);
  const upcoming = studySessions.filter(s => s.startsAt > Date.now()).sort((a, b) => a.startsAt - b.startsAt).slice(0, 5);
  return (
    <Shell {...workspace}>
        <Toast toast={toast} setToast={setToast} />
        {confirming && <ConfirmDialog {...confirming} onClose={() => setConfirming(null)} />}
        <PageBoundary key={activeTab}>
        {activeTab === 'profile' && <Profile me={me} role={roleNames[me.role]} dark={darkMode} updateMe={updateMe} />}
        {activeTab === 'weekly' && (isTeacher || isMudur) && <Weekly me={me} dark={darkMode} openCalendar={day => openCalendar({ day })} />}
        {activeTab === 'notifications' && canReadNotifications && <Notifications dark={darkMode} />}
        {activeTab === 'settings' && isMudur && <InstitutionSettings me={me} dirtyRef={unsaved} updateMe={updateMe} dark={darkMode} staff={staffList}
          onErased={() => { refreshStudents(v => v + 1); refreshStaff(v => v + 1); }} />}
        {activeTab === 'studyAttendance' && attendanceUser && (
          <StudyAttendance me={me} dirtyRef={unsaved} userId={attendanceUser} coach={isCoach} teacher={isTeacher} />
        )}
        {activeTab === 'exams' && <Exams dirtyRef={unsaved} students={students}
          onPlan={attendanceUser ? (student, subject) => openCalendar({ add: true, student: student.id, name: student.name, subject }) : undefined} />}
        {activeTab === 'notes' && (isTeacher || isMudur) && <TeacherNotes role={me.role} dirtyRef={unsaved}
          onDecision={() => setNoteVersion(v => v + 1)} />}
        {activeTab === 'dashboard' && isMudur && <div className="space-y-4">
          <ManagerDashboard room={roomFilter} rooms={classrooms} go={go} openPending={openPending} openCalendar={() => openCalendar()} />
          <PageBoundary section><Risks students={students} /></PageBoundary>
        </div>}
        {activeTab === 'dashboard' && !isMudur && (
          <section className="space-y-6">
            <div className="flex flex-wrap items-center justify-between gap-3">
              <h1 className="text-3xl font-bold">Genel Bakış</h1>
              {isTeacher && <Button icon={MessageSquareText} onClick={() => go('notes')}>Veli Notları</Button>}
            </div>
            <div className="grid gap-4 sm:grid-cols-2 xl:grid-cols-3">
              {[
                ['students', 'Aktif öğrenci', studentError ? '—' : students.filter(s => s.status === 'Aktif').length],
                (isMudur || isTeacher) && ['homeworks', 'Kayıtlı ödev', hwError || hwLoading ? '—' : homeworks.length],
                attendanceUser && ['studies', isCoach ? 'Görüşme' : 'Etüt ve görüşme', scheduleError || scheduleLoading ? '—' : studySessions.length],
              ].filter(Boolean).map(([key, label, value]) => <button key={key} onClick={() => setActiveTab(key)}
                className={'print-keep rounded-2xl border p-5 text-left transition hover:border-indigo-500 ' + (darkMode ? 'bg-slate-900 border-slate-800' : 'bg-white border-slate-200')}>
                <span className="text-sm font-medium opacity-75">{label}</span>
                <strong className="block text-3xl mt-3 tabular-nums">{value}</strong>
              </button>)}
            </div>
            {(studentError || hwError || scheduleError) && <p role="alert">{studentError || hwError || scheduleError}</p>}
            {!studentsLoading && !studentError && !students.length && <p role="status" className="rounded-control border border-line bg-surface p-4 text-sm">{noStudents(isTeacher)}</p>}
            {!isTeacher && <PageBoundary section><Risks students={students} /></PageBoundary>}
            {flowReady && <section className="space-y-3">
              <h2 className="font-bold text-lg">Bugünün akışı</h2>
              {isTeacher && todayLessons.failed && <p role="alert" className="text-sm font-medium text-danger">Bugünkü sınıf dersleri alınamadı. Sayfayı yenileyin.</p>}
              {!daily.length ? !scheduleError && !(isTeacher && todayLessons.failed) && <p className="opacity-75 text-sm">
                {isTeacher ? 'Bugün planlanmış ders, etüt veya görüşme yok.' : 'Bugün planlanmış etüt veya görüşme yok.'}</p> :
                <ul className="divide-y divide-line rounded-control border border-line bg-surface">{daily.map(s =>
                  <li key={s.id} className="flex flex-wrap items-center justify-between gap-3 p-4">
                    <div className="min-w-0"><strong className="wrap-anywhere">{s.subject} · {s.topic}</strong>
                      <p className="text-sm tabular-nums text-ink-muted">{s.date} · {s.classroomName}</p></div>
                    {s.blocked ? <Badge tone="warn">{s.blocked}</Badge>
                      : s.startsAt <= Date.now() ? <Button variant="primary" icon={ClipboardCheck} aria-label={`Yoklama al · ${s.subject} · ${s.date}`}
                      onClick={() => openAttendance(s.day, s.id, s.lesson ? 'lesson' : 'study')}>Yoklama al</Button>
                      : <span className="text-sm text-ink-muted">Henüz başlamadı</span>}
                  </li>)}</ul>}
            </section>}
            {attendanceUser && !scheduleLoading && !scheduleError && <section className="space-y-3">
              <h2 className="font-bold text-lg">Yaklaşan oturumlar</h2>
              {!upcoming.length && <p className="opacity-75 text-sm">Yaklaşan etüt veya görüşme yok.</p>}
              {upcoming.map(s => <div key={s.id} className="flex flex-wrap justify-between gap-2 rounded-xl p-4 bg-slate-500/10">
                <strong>{s.subject} · {s.topic}</strong><span className="tabular-nums">{s.date} · {s.classroomName}</span>
              </div>)}
            </section>}
          </section>
        )}

        {activeTab === 'students' && (
          <div className="space-y-6">
            <h1 className="text-title">Öğrenci Yönetimi</h1>
            {studentError && students.length > 0 && <p role="alert" className="text-sm font-medium text-danger">{studentError}</p>}

            {isMudur && <PageBoundary section><StudentTransfer onImport={() => { refreshStudents(v => v + 1); refreshStaff(v => v + 1); }} /></PageBoundary>}
            {isMudur && <PageBoundary section><EnrolmentWaiting students={students} version={enrolmentVersion}
              onOpen={setSelectedStudentForModal} /></PageBoundary>}
            {isMudur && students.length > 0 && <PageBoundary section><MissingPapers students={students} version={paperVersion}
              onOpen={setSelectedStudentForModal} /></PageBoundary>}
            {isMudur && students.length > 0 && <PageBoundary section><TermChange students={students} classrooms={classrooms}
              onDone={() => { refreshStudents(v => v + 1); refreshEnrolments(v => v + 1); }} /></PageBoundary>}
            {isMudur && <form
              onSubmit={handleAddStudent} noValidate aria-label="Öğrenci kayıt formu"
              onChange={e => setStudentErrors(prev => ({ ...prev, [e.target.name]: undefined }))}
              className="grid items-start gap-4 rounded-panel border border-line bg-surface p-4 sm:grid-cols-2 sm:p-6 xl:grid-cols-3"
            >
              <Input label="Ad" name="first_name" required maxLength={100} placeholder="Örn. Ayşe" error={studentErrors.first_name}
                value={newFirstName} onChange={e => setNewFirstName(e.target.value)} />
              <Input label="Soyad" name="last_name" required maxLength={100} placeholder="Örn. Demir" error={studentErrors.last_name}
                value={newLastName} onChange={e => setNewLastName(e.target.value)} />
              <Input label="Kayıtlı derslik" name="classroom_id"
                error={studentErrors.classroom_id || (!classrooms && 'Derslikler alınamadı. Öğrenciyi dersliksiz kaydedebilirsiniz.')}>
                <option value="">Derslik seçilmedi</option>
                {classrooms?.map(room => <option key={room.id} value={room.id}>{room.name}</option>)}
              </Input>
              <Input label="Sınıf / Şube" name="class_branch" required maxLength={20} placeholder="Örn. 12-A" error={studentErrors.class_branch}
                value={newClassBranch} onChange={e => setNewClassBranch(e.target.value)} />
              <Input label="Öğrenci numarası" name="student_number" maxLength={20} help="İsteğe bağlı. Kurumda bir kez kullanılır." error={studentErrors.student_number}
                value={newNumber} onChange={e => setNewNumber(e.target.value)} />
              <Input label="Telefon" name="phone" type="tel" placeholder="0555 000 0000" help="İsteğe bağlı."
                value={newPhone} onChange={e => setNewPhone(e.target.value)} />
              <Input label="E-posta" name="email" type="email" required maxLength={320} placeholder="ornek@example.com" error={studentErrors.email}
                help="Öğrenci bu adresle giriş yapar." value={newStudentEmail} onChange={e => setNewStudentEmail(e.target.value)} />
              <Input label="Şifre" name="password" type="password" required autoComplete="new-password" error={studentErrors.password}
                value={newStudentPassword} onChange={e => setNewStudentPassword(e.target.value)} />
              <div className="col-span-full flex justify-end">
                <Button type="submit" variant="primary" icon={Plus} aria-disabled={studentSaving}>{studentSaving ? 'Kaydediliyor…' : 'Öğrenci Ekle'}</Button>
              </div>
            </form>}

            {studentError && !students.length ? <EmptyState role="alert" icon={TriangleAlert} title="Öğrenci listesi alınamadı"
              action={<Button onClick={() => refreshStudents(v => v + 1)}>Tekrar dene</Button>}>
              Bağlantınızı kontrol edip tekrar deneyin.
            </EmptyState> : <DataTable label="Öğrenci listesi" rows={students} loading={studentsLoading && !students.length}
              searchLabel="Öğrenci ara" searchHelp="Ad, numara, sınıf veya telefon yazın."
              searchText={s => [s.name, s.number, s.grade, s.phone, s.phone.replace(/\D/g, '')].join(' ')}
              emptyText={isMudur ? 'Yukarıdaki formla veya toplu aktarımla ilk öğrenciyi ekleyin.' : noStudents(isTeacher)}
              filters={[
                { key: 'grade', label: 'Sınıf / Şube', value: s => s.grade === '—' ? 'Belirtilmemiş' : s.grade },
                { key: 'status', label: 'Durum', value: s => s.standing, options: standingNames },
              ]}
              columns={[
                { key: 'name', label: 'Ad Soyad', value: s => s.name },
                { key: 'number', label: 'No', className: 'tabular-nums', value: s => s.number || null },
                { key: 'grade', label: 'Sınıf / Şube', className: 'tabular-nums', value: s => s.grade === '—' ? null : s.grade },
                { key: 'target', label: 'Hedef Üniversite', value: s => s.targetUniversity === 'Belirtilmemiş' ? null : s.targetUniversity,
                  render: s => s.targetUniversity },
                { key: 'status', label: 'Durum', className: 'whitespace-nowrap', value: s => s.standing,
                  render: s => <span className={`inline-block rounded-full px-2 py-0.5 text-xs font-semibold ${s.status === 'Aktif' ? 'bg-emerald-500/10 text-emerald-700 in-[.scheme-dark]:text-emerald-300' : 'bg-slate-500/10'}`}>{s.erased ? 'Verileri silindi' : s.standing}</span> },
                { key: 'actions', label: 'İşlemler', className: 'whitespace-nowrap', render: s => <>
                  <Button variant="quiet" icon={Eye} aria-label={s.name + ' bilgileri'} onClick={() => setSelectedStudentForModal(s)} />
                  {isMudur && s.status === 'Aktif' && <Button variant="quiet" icon={KeyRound} title="Giriş kodu ver" aria-label={'Giriş kodu ver · ' + s.name}
                    onClick={() => askLoginCode(s)} />}
                  {isMudur && !s.erased && <Button aria-label={(s.status === 'Aktif' ? 'Pasifleştir · ' : 'Etkinleştir · ') + s.name}
                    onClick={() => toggleStudentAccess(s)}>{s.status === 'Aktif' ? 'Pasifleştir' : 'Etkinleştir'}</Button>}
                </> },
              ]} />}
          </div>
        )}

        {activeTab === 'homeworks' && (isTeacher || isMudur) && (
          <div className="space-y-6">
            <div>
              <h1 className="text-3xl font-bold">Ödev & Süre Atama Paneli</h1>
              <p className="text-sm text-ink-muted mt-1 print:hidden">
                Sınıfa veya yukarıdan yazarak aratıp seçtiğiniz bireysel öğrenciye süreli ödev atayın.
              </p>
            </div>

            <form
              onSubmit={handleAddHomework} noValidate aria-label="Ödev atama formu"
              onChange={e => setHwErrors(prev => ({ ...prev, [e.target.name === 'target_type' ? 'target' : e.target.name]: undefined }))}
              className={`p-4 sm:p-6 rounded-2xl border grid grid-cols-1 md:grid-cols-2 xl:grid-cols-4 gap-4 items-start shadow-sm ${darkMode ? 'bg-slate-900 border-slate-800' : 'bg-white border-slate-200'}`}
            >
              <Input label="Ödev Başlığı" name="title" required placeholder="Örn: Paragraf Denemesi" error={hwErrors.title}
                value={newHwTitle} onChange={e => setNewHwTitle(e.target.value)} />
              <Input label="Açıklama" name="description" placeholder="Örn: Sayfa 50-70 arası"
                value={newHwDesc} onChange={e => setNewHwDesc(e.target.value)} />
              <Input label="Son Teslim Tarihi (TSİ)" name="due_date" type="datetime-local" required error={hwErrors.due_date}
                value={newHwDueDate} onChange={e => setNewHwDueDate(e.target.value)} />
              <Input label="Atama Türü" name="target_type" value={hwTargetType} onChange={e => {
                setHwTargetType(e.target.value);
                setHwTargetValue('');
              }}>
                <option value="grade">Sınıfa Toplu</option>
                <option value="student">Bireysel Öğrenci</option>
              </Input>

              <div className="relative min-w-0 md:col-span-2">
                {hwTargetType === 'grade' ? (
                  <Input key="grade" label="Sınıf Adı (örn: 12-A)" name="target" required placeholder="12-A" error={hwErrors.target}
                    value={hwTargetValue} onChange={e => setHwTargetValue(e.target.value)} />
                ) : (
                  <div>
                    <Input key="student" label="Öğrenci İsmi Yazarak Seç" name="target" required autoComplete="off"
                      placeholder="Öğrenci adı aratın..." error={hwErrors.target} value={studentSearchQuery}
                      onChange={e => {
                        setStudentSearchQuery(e.target.value);
                        setHwTargetValue('');
                      }} />
                    {studentSearchQuery && !hwTargetValue && (
                      <div className={`absolute left-0 right-0 mt-1 border rounded-xl shadow-2xl z-20 max-h-40 overflow-y-auto ${darkMode ? 'bg-slate-900 border-slate-800' : 'bg-white border-slate-200'}`}>
                        {students
                          .filter((s) => s.status === 'Aktif' && s.name.toLowerCase().includes(studentSearchQuery.toLowerCase()))
                          .map((s) => (
                            <button
                              key={s.id} type="button"
                              onClick={e => {
                                // Liste seçimle kapanır, odak arama alanına döner.
                                e.currentTarget.form.elements.target.focus();
                                setHwTargetValue(s.id);
                                setStudentSearchQuery(s.name);
                                setHwErrors(prev => ({ ...prev, target: undefined }));
                              }}
                              className={`focus-ring focus-visible:-outline-offset-2 block w-full p-3 text-left cursor-pointer text-sm font-medium ${darkMode ? 'hover:bg-slate-800' : 'hover:bg-slate-100'}`}
                            >
                              {s.name} ({s.grade})
                            </button>
                          ))}
                      </div>
                    )}
                  </div>
                )}
              </div>

              <div className="md:col-span-2 space-y-1">
                <p className="text-xs font-semibold uppercase text-ink-muted">Ödev eki (isteğe bağlı)</p>
                <PdfInput file={hwFile} disabled={hwSaving} onChange={setHwFile} />
              </div>
              <button type="submit" disabled={hwSaving || hwLoading}
                className="bg-indigo-600 hover:bg-indigo-500 disabled:opacity-50 text-white font-medium py-2.5 px-4 rounded-xl flex items-center justify-center gap-2">
                <Plus className="w-4 h-4" /> {hwSaving ? 'Kaydediliyor…' : 'Ödev Ata'}
              </button>
            </form>
            {hwError && <p role="alert">{hwError}</p>}
            {hwLoading ? <p>Ödevler yükleniyor…</p> : !hwError && !homeworks.length && <p>Henüz ödev atanmadı.</p>}
            <HomeworkList homeworks={homeworks} me={me}
              onChange={updated => setHomeworks(prev => prev.map(hw => hw.id === updated.id ? updated : hw))} />
          </div>
        )}

        {activeTab === 'studies' && isMudur && <StudyCalendar key={calendarFocus.key} focus={calendarFocus} me={me} dark={darkMode}
          room={roomFilter} setRoom={setRoomFilter} notify={notify} openAttendance={openAttendance} openLessons={() => go('weekly')} />}
        {activeTab === 'studies' && attendanceUser && !isMudur && (
          <>
            {scheduleError && <p role="alert">{scheduleError}</p>}
            <StudyAssignment key={`${calendarFocus.student}:${calendarFocus.subject}`} minutes={me.study_minutes} coach={isCoach} dark={darkMode} schedule={studySessions}
              initial={{ student: calendarFocus.student, name: calendarFocus.name, subject: calendarFocus.subject }}
              onCreated={() => setScheduleVersion(v => v + 1)} openAttendance={openAttendance} />
          </>
        )}

        {activeTab === 'finances' && isMudur && <Finance students={students} />}
        {activeTab === 'calls' && canCall && <Calls manager={isMudur} />}
        {activeTab === 'candidates' && isMudur && <Candidates rooms={classrooms} onRegistered={() => { refreshStudents(v => v + 1); refreshStaff(v => v + 1); }}
          onOpenStudent={id => go('students', () => setSelectedStudentForModal(students.find(s => s.id === id) || null))} />}

        {activeTab === 'staff' && isMudur && (
          <div className="space-y-6">
            <h1 className="text-title">Öğretmenler ve Personel</h1>

            <form
              onSubmit={handleAddStaff} noValidate aria-label="Personel kayıt formu"
              onChange={e => setStaffErrors(prev => ({ ...prev, [e.target.name]: undefined }))}
              className="grid items-start gap-4 rounded-panel border border-line bg-surface p-4 sm:grid-cols-2 sm:p-6 xl:grid-cols-3"
            >
              <Input label="Ad" name="first_name" required placeholder="Örn: Zeynep" error={staffErrors.first_name}
                value={newStaffFirstName} onChange={e => setNewStaffFirstName(e.target.value)} />
              <Input label="Soyad" name="last_name" required placeholder="Örn: Kaya" error={staffErrors.last_name}
                value={newStaffLastName} onChange={e => setNewStaffLastName(e.target.value)} />
              <Input label="E-posta" name="email" type="email" required placeholder="ornek@example.com" error={staffErrors.email}
                value={newStaffEmail} onChange={e => setNewStaffEmail(e.target.value)} />
              <Input label="Rol" name="role" value={newStaffRole} onChange={e => setNewStaffRole(e.target.value)}>
                <option value="OGRETMEN">Öğretmen</option>
                <option value="MUDUR">Müdür</option>
                <option value="VELI">Veli</option>
                <option value="REHBERLIKCI">Rehberlik</option>
                <option value="OGRENCI_KOCU">Öğrenci Koçu</option>
              </Input>
              {newStaffRole === 'OGRETMEN' && <Input label="Branş" name="branch" placeholder="Örn: Matematik"
                value={newStaffBranch} onChange={e => setNewStaffBranch(e.target.value)} />}
              <Input key="password" label="Şifre" name="password" type="password" required autoComplete="new-password" error={staffErrors.password}
                value={newStaffPassword} onChange={e => setNewStaffPassword(e.target.value)} />
              <div className="col-span-full flex justify-end">
                <Button type="submit" variant="primary" icon={Plus} aria-disabled={staffSaving}>{staffSaving ? 'Kaydediliyor…' : 'Personel Ekle'}</Button>
              </div>
            </form>

            {staffError && <p role="alert" className="text-sm font-medium text-danger">{staffError}</p>}
            {(staffList.length > 0 || !staffError) && <DataTable label="Personel listesi" rows={staffList} loading={staffLoading && !staffList.length}
              searchLabel="Personel ara" searchHelp="Ad veya e-posta yazın."
              searchText={st => st.name + ' ' + st.email} emptyText="Yukarıdaki formla ilk personeli ekleyin."
              filters={[{ key: 'role', label: 'Rol', value: st => st.roles }]}
              columns={[
                { key: 'name', label: 'Personel', value: st => st.name },
                { key: 'branch', label: 'Branş', value: st => st.branch || null },
                { key: 'email', label: 'E-posta', value: st => st.email === '-' ? null : st.email },
                { key: 'roles', label: 'Rol', className: 'whitespace-nowrap', value: st => st.roles.join(', '),
                  render: st => <span className="flex flex-wrap gap-1 max-md:justify-end">{st.roles.map(r => <Badge key={r}>{r}</Badge>)}</span> },
                { key: 'scope', label: 'Sorumlu olduğu öğrenci', className: 'whitespace-nowrap tabular-nums', value: st => st.scope?.students ?? null,
                  render: st => !st.scope ? '—' : st.scope.everyone ? <Badge tone="warn">Bütün kurum</Badge>
                    : st.scope.students ? st.scope.students + ' öğrenci' : <Badge tone="warn">Atanmadı</Badge> },
                ...(staffList.some(st => st.secondStep && st.id !== me.id) ? [{ key: 'secondStep', label: 'İki adımlı doğrulama', className: 'whitespace-nowrap',
                  value: st => st.secondStep ? 'Açık' : 'Kapalı',
                  render: st => st.secondStep && st.id !== me.id
                    ? <Button aria-label={'İki adımlı doğrulamayı sıfırla · ' + st.name} onClick={() => askSecondStepReset(st)}>Sıfırla</Button>
                    : st.secondStep ? 'Açık' : 'Kapalı' }] : []),
                { key: 'actions', label: 'İşlemler', className: 'whitespace-nowrap',
                  render: st => <span className="inline-flex flex-wrap justify-end gap-2">
                    {st.scope && <Button aria-label={'Öğrencileri seç · ' + st.name} onClick={() => setScopeFor(st)}>Öğrencileri seç</Button>}
                    <Button aria-label={'Rolleri Düzenle · ' + st.name} onClick={() => {
                      const current = Object.keys(roleNames).find(role => st.roles.includes(roleNames[role]));
                      setSelectedStaffForRoles({ ...st, current, role: current });
                    }}>Rolleri Düzenle</Button>
                    {st.active !== false && st.id !== me.id && <Button variant="quiet" icon={KeyRound} title="Giriş kodu ver"
                      aria-label={'Giriş kodu ver · ' + st.name} onClick={() => askLoginCode(st)} />}
                  </span> },
              ]} />}
          </div>
        )}

        </PageBoundary>

        {/* MODALLAR */}
        {selectedStudentForModal && <Modal wide title={selectedStudentForModal.name + ' - Detay'} onClose={() => setSelectedStudentForModal(null)}>
          <dl className="space-y-3 text-sm">
            {[['Sınıf / Şube', selectedStudentForModal.grade], ['Telefon', selectedStudentForModal.phone],
              ['Hedef Üniversite', selectedStudentForModal.targetUniversity], ['Hedef Bölüm', selectedStudentForModal.targetDepartment],
              ['Kurum', selectedStudentForModal.institutionName || tenantName], ['Kayıt Eden', selectedStudentForModal.createdByName],
            ].filter(([, value]) => value).map(([label, value]) => <div key={label} className="grid gap-x-4 sm:grid-cols-[10rem_1fr]">
              <dt className="text-ink-muted">{label}</dt><dd className="min-w-0 wrap-anywhere font-medium">{value}</dd>
            </div>)}
          </dl>
          {(isMudur || me.role === 'REHBERLIKCI') && <PageBoundary section><StudentContacts student={selectedStudentForModal} manager={isMudur} onNumber={() => refreshStudents(v => v + 1)}
            parents={staffList.filter(st => st.roles.includes(roleNames.VELI) && st.active !== false)} /></PageBoundary>}
          {isMudur && <PageBoundary section><StudentPapers student={selectedStudentForModal} onChange={() => refreshPapers(v => v + 1)} /></PageBoundary>}
          {isMudur && <PageBoundary section><ClassHistory student={selectedStudentForModal} /></PageBoundary>}
          {isMudur && <PageBoundary section><EnrolmentFiles student={selectedStudentForModal} onChange={() => refreshEnrolments(v => v + 1)} /></PageBoundary>}
        </Modal>}

        {loginCode && <PageBoundary section><LoginCode person={loginCode} onClose={() => setLoginCode(null)} /></PageBoundary>}

        {scopeFor && <PageBoundary section><StaffScope person={scopeFor} onClose={() => setScopeFor(null)} onSaved={() => {
          setScopeFor(null);
          refreshStaff(v => v + 1);
          notify('Sorumluluk kaydedildi.');
        }} /></PageBoundary>}

        {selectedStaffForRoles && <ConfirmDialog title={selectedStaffForRoles.name + ' - Rolü Düzenle'} confirmLabel="Rolü kaydet"
          onConfirm={() => changeRole(selectedStaffForRoles)} onDone={() => {
            const role = roleNames[selectedStaffForRoles.role];
            const limited = limitedRoles.includes(role);
            notify('Rol güncellendi.' + (limited ? ' Sorumlu olduğu öğrencileri seçin.' : ''));
            if (limited) setScopeFor({ ...selectedStaffForRoles, roles: [role] });
          }}
          onClose={() => setSelectedStaffForRoles(null)}>
          <div role="radiogroup" aria-label="Rol" className="space-y-2">
            {Object.entries(roleNames).map(([role, name]) => <label key={role}
              className={'flex cursor-pointer items-center justify-between gap-3 rounded-control border p-3 ' +
                (selectedStaffForRoles.role === role ? 'border-accent-text bg-accent-soft text-accent-text' : 'border-line-strong')}>
              <span className="font-medium capitalize">{name}</span>
              <input type="radio" name="role" checked={selectedStaffForRoles.role === role} className="focus-ring size-4 accent-accent"
                onChange={() => setSelectedStaffForRoles(prev => ({ ...prev, role }))} />
            </label>)}
          </div>
          {selectedStaffForRoles.id === me.id && <p className="mt-3">Bu sizin hesabınız. Rolünüzü değiştirirseniz yönetim ekranlarına erişiminiz kapanır.</p>}
        </ConfirmDialog>}
    </Shell>
  );
}
