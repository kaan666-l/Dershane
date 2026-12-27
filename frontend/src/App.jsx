import api, { API_BASE } from './services/api';
import { HomeworkList, PdfInput, StudentHomeworks } from './pages/Homework';
import PasswordReset from './pages/PasswordReset';
import StudentTransfer from './pages/StudentTransfer';
import Exams from './pages/Exams';
import Finance from './pages/Finance';
import Notifications from './pages/Notifications';
import InstitutionSettings from './pages/InstitutionSettings';
import StudyAssignment from './pages/StudyAssignment';
import AttendanceHistory from './pages/AttendanceHistory';
import { getChildren, getSchedule } from './services/studySessionService';
import StudyAttendance from './pages/StudyAttendance';
import { useState, useEffect, useRef } from 'react';
import { Sun, Moon, LogIn, Plus, Eye, TriangleAlert, X } from 'lucide-react';
import Badge from './components/Badge';
import Button from './components/Button';
import DataTable from './components/DataTable';
import EmptyState from './components/EmptyState';
import Input from './components/Input';
import Workspace, { Profile, Risks } from './pages/Workspace';
import InstitutionSearch from './pages/InstitutionSearch';
import Weekly from './pages/Weekly';
import Booking from './pages/Booking';

const authFetch = (url, options = {}) => {
  const token = localStorage.getItem('access_token');
  return fetch(url, {
    ...options,
    headers: {
      'Content-Type': 'application/json',
      ...(token ? { Authorization: `Bearer ${token}` } : {}),
      ...(options.headers || {}),
    },
  });
};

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

export default function App() {
  const [token, setToken] = useState(() => localStorage.getItem('access_token'));
  const [me, setMe] = useState(null);
  const [error, setError] = useState('');

  function changeAccount(next) {
    setMe(null);
    setError('');
    if (next) localStorage.setItem('access_token', next);
    else localStorage.removeItem('access_token');
    setToken(next);
  }

  useEffect(() => {
    function syncAccount(event) {
      if (event.key !== 'access_token' && event.key !== null) return;
      const next = localStorage.getItem('access_token');
      if (next === token) return;
      setMe(null);
      setError('');
      setToken(next);
    }
    window.addEventListener('storage', syncAccount);
    return () => window.removeEventListener('storage', syncAccount);
  }, [token]);

  useEffect(() => {
    if (!token) return;
    let controller;
    let timer;
    let renewing = false;
    let disposed = false;
    const renew = async () => {
      if (renewing || localStorage.getItem('access_token') !== token) return;
      renewing = true;
      try {
        const res = await authFetch(`${API_BASE}/auth/refresh`, { method: 'POST', credentials: 'include' });
        const data = res.ok && await res.json();
        if (!disposed && data.access_token && localStorage.getItem('access_token') === token) {
          localStorage.setItem('access_token', data.access_token);
          setToken(data.access_token);
          return;
        }
      } catch {
        if (!disposed) setError('Oturum yenilenemedi. Bağlantınızı kontrol edin.');
      } finally {
        renewing = false;
      }
      if (!disposed) verify();
    };
    const verify = () => {
      if (renewing) return;
      controller?.abort();
      const request = new AbortController();
      controller = request;
      return authFetch(`${API_BASE}/users/me`, { signal: request.signal, cache: 'no-store' })
        .then(async res => {
          if (request.signal.aborted || localStorage.getItem('access_token') !== token) return;
          if ([401, 403].includes(res.status)) return changeAccount(null);
          if (!res.ok) throw new Error();
          const account = await res.json();
          if (!account.id || !account.tenant_id || !Object.hasOwn(roleNames, account.role)) throw new Error();
          if (!request.signal.aborted && localStorage.getItem('access_token') === token) {
            setMe(account);
            setError('');
          }
        })
        .catch(() => {
          if (!request.signal.aborted) setError('Hesap bilgileri yüklenemedi.');
        });
    };
    let delay;
    try {
      const payload = token.split('.')[1].replace(/-/g, '+').replace(/_/g, '/');
      delay = JSON.parse(atob(payload)).exp * 1000 - Date.now() - 30000;
    } catch {
      return changeAccount(null);
    }
    if (!Number.isFinite(delay)) return changeAccount(null);
    if (delay <= 0) timer = setTimeout(renew, 0);
    else {
      verify();
      timer = setTimeout(renew, delay);
    }
    window.addEventListener('focus', verify);
    return () => {
      disposed = true;
      clearTimeout(timer);
      controller?.abort();
      window.removeEventListener('focus', verify);
    };
  }, [token]);

  if (token && !me) return (
    <main className="p-8 text-center">
      {error || 'Oturum doğrulanıyor…'}
      {error && <div className="mt-4 space-x-4">
        <button onClick={() => window.location.reload()}>Tekrar dene</button>
        <button onClick={() => changeAccount(null)}>Çıkış yap</button>
      </div>}
    </main>
  );
  return <Panel updateMe={setMe} key={me ? `${me.tenant_id}:${me.id}:${me.role}` : 'login'} me={me} changeAccount={changeAccount} />;
}

function Panel({ me, changeAccount, updateMe }) {
  const settingsDirty = useRef(false);
  const [darkMode, setDarkMode] = useState(() => {
    return localStorage.getItem('theme') === 'light' ? false : true;
  });

  const isLoggedIn = Boolean(me);
  const [email, setEmail] = useState(me?.email || '');
  const [password, setPassword] = useState('');
  const [subdomain, setSubdomain] = useState('');
  const [recovery, setRecovery] = useState(null);
  const [signingIn, setSigningIn] = useState(false);
  const currentRoles = me ? [roleNames[me.role]] : [];
  const hasRole = role => currentRoles.includes(role);
  const isMudur = hasRole('müdür');
  const isTeacher = hasRole('öğretmen');
  const isStudent = hasRole('öğrenci');
  const isParent = hasRole('veli');
  const canReadNotifications = isParent || isStudent || isMudur || isTeacher || ['OGRENCI_KOCU', 'REHBERLIKCI'].includes(me?.role);
  const isCoach = me?.role === 'OGRENCI_KOCU';
  const attendanceUser = isMudur || isTeacher || isCoach ? `${me.tenant_id}:${me.id}` : null;
  const [studentError, setStudentError] = useState('');
  const scope = me ? `${me.tenant_id}:${me.id}` : '';
  const [activeTab, setActiveTab] = useState(() => {
    const saved = sessionStorage.getItem(`studyTab:${scope}`);
    if (saved === 'profile' || saved === 'exams') return saved;
    if (saved === 'weekly' && (isTeacher || isMudur || isStudent || isParent)) return saved;
    if (saved === 'finance' && isParent) return saved;
    if (saved === 'students' && !isParent && !isStudent) return saved;
    if (saved === 'homeworks' && (isStudent || isParent || isTeacher || isMudur)) return saved;
    if (saved === 'notifications' && canReadNotifications) return saved;
    if (['settings', 'finances', 'staff'].includes(saved) && isMudur) return saved;
    if (isStudent || isParent) return ['attendance', 'studies'].includes(saved) ? saved : 'profile';
    return attendanceUser && ['studyAttendance', 'studies'].includes(saved) ? saved : 'dashboard';
  });

  useEffect(() => {
    if (scope) sessionStorage.setItem(`studyTab:${scope}`, activeTab);
  }, [activeTab, scope]);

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
  const [homeworks, setHomeworks] = useState([]);
  const [portalData, setPortalData] = useState(null);
  const studentId = isStudent ? me.id : childId;

  useEffect(() => {
    if (!studentId || !['homeworks', 'finance'].includes(activeTab)) return;
    const controller = new AbortController();
    const url = activeTab === 'homeworks' ? '/homeworks/student/' + studentId :
      '/api/v1/portal/my-contracts?student_id=' + studentId;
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
  const showingSchedule = activeTab === 'studies' || activeTab === 'dashboard';

  useEffect(() => {
    if (!showingSchedule || (!attendanceUser && !isStudent && !childId)) {
      setStudySessions([]);
      return;
    }
    const controller = new AbortController();
    setScheduleError('');
    setScheduleLoading(true);
    setStudySessions([]);
    getSchedule(controller.signal, childId)
      .then(rows => { if (!controller.signal.aborted) setStudySessions(rows); })
      .catch(() => { if (!controller.signal.aborted) setScheduleError('Etüt programı yüklenemedi.'); })
      .finally(() => { if (!controller.signal.aborted) setScheduleLoading(false); });
    return () => controller.abort();
  }, [attendanceUser, isStudent, childId, scheduleVersion, showingSchedule]);

  function openAttendance(day, id) {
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
    if (!isMudur || activeTab !== 'students') return;
    const controller = new AbortController();
    api.get('/classrooms/', { signal: controller.signal }).then(({ data }) => {
      if (!controller.signal.aborted) setClassrooms(data);
    }).catch(() => { if (!controller.signal.aborted) setClassrooms(null); });
    return () => controller.abort();
  }, [isMudur, activeTab]);
  const [newPhone, setNewPhone] = useState('');

  const [hwFile, setHwFile] = useState(null);
  const [hwSaving, setHwSaving] = useState(false);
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
  const tenantName = me?.tenant_name || 'Aktif Dershane Kurumu';

  const [newStaffFirstName, setNewStaffFirstName] = useState('');
  const [newStaffLastName, setNewStaffLastName] = useState('');
  const [newStaffEmail, setNewStaffEmail] = useState('');
  const [newStaffPassword, setNewStaffPassword] = useState('');
  const [newStaffRole, setNewStaffRole] = useState('OGRETMEN'); 
  const [newStaffBranch, setNewStaffBranch] = useState('');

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
          phone: s.phone || '—',
          status: s.is_active !== false ? 'Aktif' : 'Pasif',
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
              email: u.email || '-',
              active: u.is_active,
              roles: Array.from(new Set(incomingRoles)),
            });
          }
        });

        const formattedStaff = Array.from(mergedMap.values());
        if (formattedStaff.length > 0) {
          setStaffList(formattedStaff);
        }
        setStaffError(failed ? 'Personel listesinin tamamı alınamadı. Sayfayı yenileyin.' : '');
      })
      .catch((err) => {
        console.log('Personel/diğer roller çekilemedi, mevcut liste korunuyor:', err);
        setStaffError('Personel listesi alınamadı. Sayfayı yenileyin.');
      })
      .finally(() => setStaffLoading(false));
  }, [isMudur]);

  useEffect(() => {
    if (!isMudur && !isTeacher) return;
    if (!['homeworks', 'dashboard'].includes(activeTab)) return;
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
    setSigningIn(true);
    try {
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
        }),
      });

      if (response.ok) {
        const data = await response.json();
        if (!data.access_token) throw new Error('Oturum açılamadı.');
        if (!localStorage.getItem('access_token')) changeAccount(data.access_token);
      } else {
        const errData = await response.json().catch(() => ({}));
        alert('Giriş başarısız: ' + (errData.detail || 'E-posta veya şifre hatalı.'));
      }
    } catch (err) {
      console.error('Login bağlantı hatası:', err);
      alert('Sunucuya bağlanılamadı.');
    } finally {
      setSigningIn(false);
    }
  };

  const handleAddStudent = async (e) => {
    e.preventDefault();
    if (studentSaving) return;
    const form = e.currentTarget;
    const showErrors = errors => {
      setStudentErrors(errors);
      // Hata metni alana bağlandıktan sonra odaklanır, ekran okuyucu hatayı da okur.
      setTimeout(() => form.elements[Object.keys(errors)[0]]?.focus());
    };

    const cleanFirst = newFirstName.trim();
    const cleanLast = newLastName.trim();
    const generatedEmail = newStudentEmail.trim();
    const values = { first_name: cleanFirst, last_name: cleanLast, class_branch: newClassBranch.trim(),
      email: form.elements.email.validity.typeMismatch ? '' : generatedEmail, password: newStudentPassword };
    const missing = Object.keys(studentMessages).filter(name => !values[name]);
    if (missing.length) return showErrors(Object.fromEntries(missing.map(name => [name, studentMessages[name]])));

    const parsedGrade = parseInt(newClassBranch, 10);
    const payload = {
      email: generatedEmail,
      password: newStudentPassword,
      first_name: cleanFirst,
      last_name: cleanLast,
      role: 'OGRENCI',
      phone: newPhone.trim() || null,
      class_branch: newClassBranch.trim(),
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
        const institutionLabel = tenantName || 'Aktif Dershane Kurumu';

        setStudents((prev) => [
          {
            id: added.id,
            firstName: added.first_name || cleanFirst,
            lastName: added.last_name || cleanLast,
            name: `${added.first_name || cleanFirst} ${added.last_name || cleanLast}`.trim(),
            grade: added.class_branch || '—',
            phone: added.phone || newPhone || '—',
            status: added.is_active === false ? 'Pasif' : 'Aktif',
            targetUniversity: 'Belirtilmemiş',
            targetDepartment: 'Belirtilmemiş',
            createdByName: createdByLabel,
            institutionName: institutionLabel,
          },
          ...prev,
        ]);

        setNewFirstName('');
        setNewLastName('');
        setNewClassBranch('');
        setNewPhone('');
        setNewStudentEmail('');
        setNewStudentPassword('');
        alert('Öğrenci veritabanına kaydedildi!');
      } else {
        const { detail } = await response.json().catch(() => ({}));
        const rejected = {};
        if (Array.isArray(detail)) detail.forEach(({ loc }) => {
          const name = loc?.at(-1);
          if (Object.hasOwn(studentMessages, name)) rejected[name] = studentMessages[name];
        });
        else if (response.status === 400 && typeof detail === 'string') rejected.email = detail;
        else if (response.status === 404) rejected.classroom_id = 'Bu derslik artık kayıtlı değil. Başka bir derslik seçin.';
        if (Object.keys(rejected).length) showErrors(rejected);
        else alert('Öğrenci eklenemedi: ' + (typeof detail === 'string' ? detail : 'Bilgileri kontrol edip tekrar deneyin.'));
      }
    } catch (err) {
      console.error('Öğrenci ekleme hatası:', err);
      alert('Sunucuya bağlanılamadı.');
    } finally {
      setStudentSaving(false);
    }
  };

  const handleAddHomework = async (e) => {
    e.preventDefault();
    if (!newHwTitle || !hwTargetValue) {
      alert('Lütfen ödev başlığı ve hedef alanını doldurun!');
      return;
    }

    const ids = hwTargetType === 'grade'
      ? students.filter(s => s.status === 'Aktif' && s.grade === hwTargetValue.trim() && s.grade !== '—').map(s => s.id)
      : [hwTargetValue];
    if (!ids.length) {
      alert('Bu sınıfta aktif öğrenci bulunamadı.');
      return;
    }
    if (hwSaving) return;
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
      alert(typeof detail === 'string' ? detail : 'Ödev kaydedilemedi. Öğrenciyi ve teslim tarihini kontrol edin.');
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
    alert('Ödev başarıyla atandı!');
  };

  const toggleStudentAccess = async (student) => {
    const restore = student.status === 'Pasif';
    const message = restore
      ? ' yeniden etkinleştirilsin mi? Öğrenci tekrar giriş yapabilir.'
      : ' pasifleştirilsin mi? Giriş erişimi kapanır, geçmiş kayıtlar korunur.';
    if (!isMudur || !window.confirm(student.name + message)) return;
    try {
      if (restore) await api.patch('/users/' + student.id + '/reactivate');
      else await api.delete('/users/' + student.id);
      setStudents(prev => prev.map(s => s.id === student.id ? { ...s, status: restore ? 'Aktif' : 'Pasif' } : s));
    } catch {
      alert('Öğrenci durumu değiştirilemedi. Listeyi yenileyip tekrar deneyin.');
    }
  };

  const handleToggleRole = async (staffId, roleName) => {
    const targetStaff = staffList.find((st) => st.id === staffId);
    if (!targetStaff) return;

    const uiToBackendRole = {
      müdür: 'MUDUR',
      öğretmen: 'OGRETMEN',
      rehberlik: 'REHBERLIKCI',
      öğrenci: 'OGRENCI',
      veli: 'VELI',
      'öğrenci koçu': 'OGRENCI_KOCU',
    };

    const backendToUiRole = {
      MUDUR: 'müdür',
      OGRETMEN: 'öğretmen',
      REHBERLIKCI: 'rehberlik',
      OGRENCI: 'öğrenci',
      VELI: 'veli',
      OGRENCI_KOCU: 'öğrenci koçu',
    };

    const nextBackendRole = uiToBackendRole[roleName];
    if (!nextBackendRole) return;

    try {
      const response = await authFetch(`${API_BASE}/users/${staffId}/role`, {
        method: 'PATCH',
        body: JSON.stringify({ role: nextBackendRole }),
      });

      if (response.ok) {
        const updatedUser = await response.json();
        if (updatedUser.id === me.id && updatedUser.role !== me.role) {
          window.location.reload();
          return;
        }
        const mappedRole = backendToUiRole[updatedUser.role] || roleName;
        const nextRoles = [mappedRole];

        setStaffList((prev) =>
          prev.map((st) => (st.id === staffId ? { ...st, roles: nextRoles } : st))
        );
        setSelectedStaffForRoles((prev) =>
          prev && prev.id === staffId ? { ...prev, roles: nextRoles } : prev
        );
      } else {
        const errData = await response.json().catch(() => ({}));
        alert('Rol güncellenemedi: ' + (errData.detail || response.status));
      }
    } catch (err) {
      console.error('Rol güncelleme hatası:', err);
      alert('Sunucuya bağlanılamadı.');
    }
  };

  const handleAddStaff = async (e) => {
    e.preventDefault();
    if (!newStaffFirstName.trim() || !newStaffEmail.trim()) {
      alert('Lütfen personel adı ve e-posta adresini girin!');
      return;
    }

    const cleanFirst = newStaffFirstName.trim();
    const cleanLast = newStaffLastName.trim() || 'Personel';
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

    try {
      const response = await authFetch(`${API_BASE}/users/`, {
        method: 'POST',
        body: JSON.stringify(payload),
      });

      if (response.ok) {
        const created = await response.json();
        const mappedRole = roleMap[created.role] || roleMap[newStaffRole] || 'öğretmen';
        const fullName = `${created.first_name || cleanFirst} ${created.last_name || cleanLast}`.trim();

        setStaffList((prev) => [
          {
            id: created.id,
            name: created.branch ? `${fullName} (${created.branch})` : fullName,
            email: created.email || newStaffEmail.trim(),
            roles: [mappedRole],
          },
          ...prev,
        ]);

        setNewStaffFirstName('');
        setNewStaffLastName('');
        setNewStaffEmail('');
        setNewStaffPassword('');
        setNewStaffBranch('');
        alert('Yeni personel veritabanına eklendi!');
      } else {
        const errData = await response.json().catch(() => ({}));
        alert('Personel eklenemedi: ' + (errData.detail || response.status));
      }
    } catch (err) {
      console.error('Personel ekleme hatası:', err);
      alert('Sunucuya bağlanılamadı.');
    }
  };

  const handleLogout = async () => {
    const current = localStorage.getItem('access_token');
    try {
      await api.post('/auth/logout', null, { withCredentials: true, timeout: 8000 });
    } catch (err) {
      if (err.response?.status !== 401) alert('Sunucu oturumları kapatılamadı. Yalnızca bu cihazdan çıkılıyor.');
    }
    sessionStorage.removeItem(`studyTab:${scope}`);
    if (localStorage.getItem('access_token') === current) changeAccount(null);
  };

  if (!isLoggedIn) {
    if (recovery === 'active') return <PasswordReset dark={darkMode}
      onExit={success => setRecovery(success ? 'done' : null)} />;
    return (
      <div className={`min-h-screen flex items-center justify-center p-4 ${darkMode ? 'scheme-dark bg-slate-950 text-white' : 'bg-slate-100 text-slate-900'}`}>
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
            <InstitutionSearch code={subdomain} onChange={setSubdomain} dark={darkMode} />
            <div>
              <label className="block text-xs font-semibold uppercase mb-1 opacity-75">E-posta</label>
              <input
                type="email"
                value={email}
                onChange={(e) => setEmail(e.target.value)}
                required
                placeholder="ornek@example.com"
                className={`w-full border rounded-xl px-4 py-3 text-sm ${darkMode ? 'bg-slate-950 border-slate-800 text-white' : 'bg-slate-50 border-slate-300'}`}
              />
            </div>
            <div>
              <label className="block text-xs font-semibold uppercase mb-1 opacity-75">Şifre</label>
              <input
                type="password"
                value={password}
                onChange={(e) => setPassword(e.target.value)}
                required
                placeholder="••••••••"
                className={`w-full border rounded-xl px-4 py-3 text-sm ${darkMode ? 'bg-slate-950 border-slate-800 text-white' : 'bg-slate-50 border-slate-300'}`}
              />
            </div>
            <button
              type="submit" disabled={signingIn}
              className="w-full bg-indigo-600 hover:bg-indigo-500 text-white font-medium py-3 rounded-xl shadow-lg flex items-center justify-center gap-2 mt-2"
            >
              <LogIn className="w-4 h-4" /> Giriş Yap
            </button>
          </form>
          <button type="button" className="mt-5 w-full text-sm font-medium text-indigo-700 in-[.scheme-dark]:text-indigo-300"
            disabled={signingIn} onClick={() => {
              setPassword('');
              setEmail('');
              setSubdomain('');
              setRecovery('active');
            }}>Şifremi unuttum / Parola yenile</button>
        </div>
      </div>
    );
  }

  const workspace = {
    me, role: roleNames[me.role], active: activeTab, dark: darkMode, logout: handleLogout,
    toggle: () => setDarkMode(v => !v),
    go: tab => {
      if (settingsDirty.current && tab !== activeTab && !window.confirm('Kaydedilmemiş değişiklikler var. Bu sayfadan çıkılsın mı?')) return;
      if (tab === 'studies') setScheduleVersion(v => v + 1);
      setActiveTab(tab);
    },
  };

  // ÖĞRENCİ VEYA VELİ GÖRÜNÜMÜ
  if (isStudent || isParent) {
    const person = isStudent ? me : children?.find(c => c.id === childId);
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

    return (
      <Workspace {...workspace}>
          <div className="mx-auto w-full max-w-5xl space-y-6">
            {activeTab === 'notifications' && <Notifications dark={darkMode} />}
            {isParent && activeTab !== 'notifications' && (childError ? <p role="alert">Bağlı öğrenciler yüklenemedi.</p> :
              !children ? <p>Öğrenciler yükleniyor…</p> :
              !children.length ? <p>Bu veliye bağlı öğrenci bulunamadı.</p> :
              <label className="flex items-center gap-3">Öğrenci
                <select className={`rounded-xl border p-2 ${darkMode ? 'bg-slate-900' : 'bg-white'}`} value={childId}
                  onChange={e => {
                    setPortalData(null);
                    setScheduleLoading(true);
                    setScheduleError('');
                    setStudySessions([]);
                    setChildId(e.target.value);
                    sessionStorage.setItem(`studyChild:${scope}`, e.target.value);
                  }}>
                  {children.map(c => <option key={c.id} value={c.id}>{c.first_name} {c.last_name}</option>)}
                </select>
              </label>)}
            {activeTab === 'profile' && <Profile me={me} role={roleNames[me.role]} dark={darkMode} students={children} />}
            {activeTab === 'weekly' && person && <Weekly key={studentId} me={me} childId={childId} dark={darkMode} />}
            {activeTab === 'profile' && isParent && person && (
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

            {activeTab === 'exams' && person && <Exams key={person.id} studentId={person.id} />}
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

            {activeTab === 'studies' && isStudent && <Booking minutes={me.study_minutes} />}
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
          </div>
      </Workspace>
    );
  }

  const upcoming = studySessions.filter(s => s.startsAt > Date.now()).sort((a, b) => a.startsAt - b.startsAt).slice(0, 5);
  return (
    <Workspace {...workspace}>
        {activeTab === 'profile' && <Profile me={me} role={roleNames[me.role]} dark={darkMode} />}
        {activeTab === 'weekly' && (isTeacher || isMudur) && <Weekly me={me} dark={darkMode} />}
        {activeTab === 'notifications' && canReadNotifications && <Notifications dark={darkMode} />}
        {activeTab === 'settings' && isMudur && <InstitutionSettings dirtyRef={settingsDirty} updateMe={updateMe} dark={darkMode} students={students} staff={staffList} />}
        {activeTab === 'studyAttendance' && attendanceUser && (
          <StudyAttendance userId={attendanceUser} dark={darkMode} coach={isCoach} teacher={isTeacher} />
        )}
        {activeTab === 'exams' && <Exams divisor={me.exam_divisor} students={students} />}
        {activeTab === 'dashboard' && (
          <section className="space-y-6">
            <h1 className="text-3xl font-bold">Genel Bakış</h1>
            <div className="grid gap-4 sm:grid-cols-2 xl:grid-cols-3">
              {[
                ['students', 'Aktif öğrenci', studentError ? '—' : students.filter(s => s.status === 'Aktif').length],
                (isMudur || isTeacher) && ['homeworks', 'Kayıtlı ödev', hwError || hwLoading ? '—' : homeworks.length],
                attendanceUser && ['studies', isCoach ? 'Görüşme' : 'Etüt ve görüşme', scheduleError || scheduleLoading ? '—' : studySessions.length],
              ].filter(Boolean).map(([key, label, value]) => <button key={key} onClick={() => setActiveTab(key)}
                className={'rounded-2xl border p-5 text-left transition hover:border-indigo-500 ' + (darkMode ? 'bg-slate-900 border-slate-800' : 'bg-white border-slate-200')}>
                <span className="text-sm font-medium opacity-75">{label}</span>
                <strong className="block text-3xl mt-3 tabular-nums">{value}</strong>
              </button>)}
            </div>
            {(studentError || hwError || scheduleError) && <p role="alert">{studentError || hwError || scheduleError}</p>}
            {!isTeacher && <Risks students={students} />}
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

            {isMudur && <StudentTransfer onImport={() => refreshStudents(v => v + 1)} />}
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
              searchLabel="Öğrenci ara" searchHelp="Ad, sınıf veya telefon yazın."
              searchText={s => [s.name, s.grade, s.phone, s.phone.replace(/\D/g, '')].join(' ')}
              emptyText={isMudur ? 'Yukarıdaki formla veya toplu aktarımla ilk öğrenciyi ekleyin.' : 'Kurum öğrenci eklediğinde burada listelenir.'}
              filters={[
                { key: 'grade', label: 'Sınıf / Şube', value: s => s.grade === '—' ? 'Belirtilmemiş' : s.grade },
                { key: 'status', label: 'Durum', value: s => s.status, options: ['Aktif', 'Pasif'] },
              ]}
              columns={[
                { key: 'name', label: 'Ad Soyad', value: s => s.name },
                { key: 'grade', label: 'Sınıf / Şube', className: 'tabular-nums', value: s => s.grade === '—' ? null : s.grade },
                { key: 'target', label: 'Hedef Üniversite', value: s => s.targetUniversity === 'Belirtilmemiş' ? null : s.targetUniversity,
                  render: s => s.targetUniversity },
                { key: 'status', label: 'Durum', className: 'whitespace-nowrap', value: s => s.status,
                  render: s => <span className={`inline-block rounded-full px-2 py-0.5 text-xs font-semibold ${s.status === 'Aktif' ? 'bg-emerald-500/10 text-emerald-700 in-[.scheme-dark]:text-emerald-300' : 'bg-slate-500/10'}`}>{s.status}</span> },
                { key: 'actions', label: 'İşlemler', className: 'whitespace-nowrap', render: s => <>
                  <Button variant="quiet" icon={Eye} aria-label={s.name + ' bilgileri'} onClick={() => setSelectedStudentForModal(s)} />
                  {isMudur && <Button aria-label={(s.status === 'Aktif' ? 'Pasifleştir · ' : 'Etkinleştir · ') + s.name}
                    onClick={() => toggleStudentAccess(s)}>{s.status === 'Aktif' ? 'Pasifleştir' : 'Etkinleştir'}</Button>}
                </> },
              ]} />}
          </div>
        )}

        {activeTab === 'homeworks' && (isTeacher || isMudur) && (
          <div className="space-y-6">
            <div>
              <h1 className="text-3xl font-bold">Ödev & Süre Atama Paneli</h1>
              <p className="text-sm text-slate-400 mt-1">
                Sınıfa veya yukarıdan yazarak aratıp seçtiğiniz bireysel öğrenciye süreli ödev atayın.
              </p>
            </div>

            <form
              onSubmit={handleAddHomework}
              className={`p-6 rounded-2xl border grid grid-cols-1 md:grid-cols-2 xl:grid-cols-4 gap-4 items-end shadow-sm ${darkMode ? 'bg-slate-900 border-slate-800' : 'bg-white border-slate-200'}`}
            >
              <div>
                <label className="block text-xs font-semibold uppercase mb-1 opacity-75">Ödev Başlığı</label>
                <input
                  type="text"
                  placeholder="Örn: Paragraf Denemesi"
                  value={newHwTitle}
                  onChange={(e) => setNewHwTitle(e.target.value)}
                  required
                  className={`w-full border rounded-xl px-4 py-2.5 text-sm ${darkMode ? 'bg-slate-950 border-slate-800 text-white' : 'bg-slate-50 border-slate-300'}`}
                />
              </div>
              <div>
                <label className="block text-xs font-semibold uppercase mb-1 opacity-75">Açıklama</label>
                <input
                  type="text"
                  placeholder="Örn: Sayfa 50-70 arası"
                  value={newHwDesc}
                  onChange={(e) => setNewHwDesc(e.target.value)}
                  className={`w-full border rounded-xl px-4 py-2.5 text-sm ${darkMode ? 'bg-slate-950 border-slate-800 text-white' : 'bg-slate-50 border-slate-300'}`}
                />
              </div>
              <div>
                <label className="block text-xs font-semibold uppercase mb-1 opacity-75">Son Teslim Tarihi (TSİ)</label>
                <input
                  type="datetime-local"
                  value={newHwDueDate}
                  onChange={(e) => setNewHwDueDate(e.target.value)}
                  required
                  className={`w-full border rounded-xl px-4 py-2.5 text-sm ${darkMode ? 'bg-slate-950 border-slate-800 text-white' : 'bg-slate-50 border-slate-300'}`}
                />
              </div>
              <div>
                <label className="block text-xs font-semibold uppercase mb-1 opacity-75">Atama Türü</label>
                <select
                  value={hwTargetType}
                  onChange={(e) => {
                    setHwTargetType(e.target.value);
                    setHwTargetValue('');
                  }}
                  className={`w-full border rounded-xl px-4 py-2.5 text-sm ${darkMode ? 'bg-slate-950 border-slate-800 text-white' : 'bg-slate-50 border-slate-300'}`}
                >
                  <option value="grade">Sınıfa Toplu</option>
                  <option value="student">Bireysel Öğrenci</option>
                </select>
              </div>

              <div className="relative md:col-span-2">
                <label className="block text-xs font-semibold uppercase mb-1 opacity-75">
                  {hwTargetType === 'grade' ? 'Sınıf Adı (örn: 12-A)' : 'Öğrenci İsmi Yazarak Seç'}
                </label>
                {hwTargetType === 'grade' ? (
                  <input
                    type="text"
                    placeholder="12-A"
                    value={hwTargetValue}
                    onChange={(e) => setHwTargetValue(e.target.value)}
                    required
                    className={`w-full border rounded-xl px-4 py-2.5 text-sm ${darkMode ? 'bg-slate-950 border-slate-800 text-white' : 'bg-slate-50 border-slate-300'}`}
                  />
                ) : (
                  <div>
                    <input
                      type="text"
                      placeholder="Öğrenci adı aratın..."
                      value={studentSearchQuery}
                      onChange={(e) => {
                        setStudentSearchQuery(e.target.value);
                        setHwTargetValue('');
                      }}
                      className={`w-full border rounded-xl px-4 py-2.5 text-sm ${darkMode ? 'bg-slate-950 border-slate-800 text-white' : 'bg-slate-50 border-slate-300'}`}
                    />
                    {studentSearchQuery && !hwTargetValue && (
                      <div className={`absolute left-0 right-0 mt-1 border rounded-xl shadow-2xl z-20 max-h-40 overflow-y-auto ${darkMode ? 'bg-slate-900 border-slate-800' : 'bg-white border-slate-200'}`}>
                        {students
                          .filter((s) => s.status === 'Aktif' && s.name.toLowerCase().includes(studentSearchQuery.toLowerCase()))
                          .map((s) => (
                            <div
                              key={s.id}
                              onClick={() => {
                                setHwTargetValue(s.id);
                                setStudentSearchQuery(s.name);
                              }}
                              className={`p-3 cursor-pointer text-sm font-medium ${darkMode ? 'hover:bg-slate-800' : 'hover:bg-slate-100'}`}
                            >
                              {s.name} ({s.grade})
                            </div>
                          ))}
                      </div>
                    )}
                  </div>
                )}
              </div>

              <div className="md:col-span-2 space-y-1">
                <p className="text-xs font-semibold uppercase text-slate-400">Ödev eki (isteğe bağlı)</p>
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

        {activeTab === 'studies' && attendanceUser && (
          <>
            {scheduleError && <p role="alert">{scheduleError}</p>}
            <StudyAssignment minutes={me.study_minutes} coach={isCoach} dark={darkMode} schedule={studySessions}
              onCreated={() => setScheduleVersion(v => v + 1)} openAttendance={openAttendance} />
          </>
        )}

        {activeTab === 'finances' && isMudur && <Finance students={students} />}

        {activeTab === 'staff' && isMudur && (
          <div className="space-y-6">
            <h1 className="text-title">Personel ve Rol Dağıtımı</h1>

            <form
              onSubmit={handleAddStaff}
              className={`p-6 rounded-2xl border grid sm:grid-cols-2 xl:grid-cols-3 gap-4 items-end shadow-sm ${darkMode ? 'bg-slate-900 border-slate-800' : 'bg-white border-slate-200'}`}
            >
              <div>
                <label className="block text-xs font-semibold uppercase mb-1 opacity-75">Ad</label>
                <input
                  type="text"
                  placeholder="Örn: Zeynep"
                  value={newStaffFirstName}
                  onChange={(e) => setNewStaffFirstName(e.target.value)}
                  required
                  className={`w-full border rounded-xl px-4 py-2.5 text-sm ${darkMode ? 'bg-slate-950 border-slate-800 text-white' : 'bg-slate-50 border-slate-300'}`}
                />
              </div>
              <div>
                <label className="block text-xs font-semibold uppercase mb-1 opacity-75">Soyad</label>
                <input
                  type="text"
                  placeholder="Örn: Kaya"
                  value={newStaffLastName}
                  onChange={(e) => setNewStaffLastName(e.target.value)}
                  required
                  className={`w-full border rounded-xl px-4 py-2.5 text-sm ${darkMode ? 'bg-slate-950 border-slate-800 text-white' : 'bg-slate-50 border-slate-300'}`}
                />
              </div>
              <div>
                <label className="block text-xs font-semibold uppercase mb-1 opacity-75">E-posta</label>
                <input
                  type="email"
                  placeholder="ornek@example.com"
                  value={newStaffEmail}
                  onChange={(e) => setNewStaffEmail(e.target.value)}
                  required
                  className={`w-full border rounded-xl px-4 py-2.5 text-sm ${darkMode ? 'bg-slate-950 border-slate-800 text-white' : 'bg-slate-50 border-slate-300'}`}
                />
              </div>
              <div>
                <label className="block text-xs font-semibold uppercase mb-1 opacity-75">Rol</label>
                <select
                  value={newStaffRole}
                  onChange={(e) => setNewStaffRole(e.target.value)}
                  className={`w-full border rounded-xl px-4 py-2.5 text-sm ${darkMode ? 'bg-slate-950 border-slate-800 text-white' : 'bg-slate-50 border-slate-300'}`}
                >
                  <option value="OGRETMEN">Öğretmen</option>
                  <option value="MUDUR">Müdür</option>
                  <option value="VELI">Veli</option>
                  <option value="REHBERLIKCI">Rehberlik</option>
                  <option value="OGRENCI_KOCU">Öğrenci Koçu</option>
                </select>
              </div>
              <div>
                {newStaffRole === 'OGRETMEN' && (
                  <label>Branş
                  <input
                    type="text"
                    placeholder="Örn: Matematik"
                    value={newStaffBranch}
                    onChange={(e) => setNewStaffBranch(e.target.value)}
                    className={`w-full border rounded-xl px-4 py-2.5 text-sm ${darkMode ? 'bg-slate-950 border-slate-800 text-white' : 'bg-slate-50 border-slate-300'}`}
                  />
                  </label>
                )}
                <label>Şifre
                  <input type="password" required autoComplete="new-password"
                    value={newStaffPassword}
                    onChange={(e) => setNewStaffPassword(e.target.value)}
                    className={`w-full border rounded-xl px-4 py-2.5 text-sm ${darkMode ? 'bg-slate-950 border-slate-800 text-white' : 'bg-slate-50 border-slate-300'}`}
                  />
                </label>
              </div>
              <button
                type="submit"
                className="bg-indigo-600 hover:bg-indigo-500 text-white font-medium py-2.5 px-4 rounded-xl shadow-lg flex items-center justify-center gap-2"
              >
                <Plus className="w-4 h-4" /> Personel Ekle
              </button>
            </form>

            {staffError && <p role="alert" className="text-sm font-medium text-danger">{staffError}</p>}
            {(staffList.length > 0 || !staffError) && <DataTable label="Personel listesi" rows={staffList} loading={staffLoading && !staffList.length}
              searchLabel="Personel ara" searchHelp="Ad veya e-posta yazın."
              searchText={st => st.name + ' ' + st.email} emptyText="Yukarıdaki formla ilk personeli ekleyin."
              filters={[{ key: 'role', label: 'Rol', value: st => st.roles }]}
              columns={[
                { key: 'name', label: 'Personel', value: st => st.name },
                { key: 'email', label: 'E-posta', value: st => st.email === '-' ? null : st.email },
                { key: 'roles', label: 'Rol', className: 'whitespace-nowrap', value: st => st.roles.join(', '),
                  render: st => <span className="flex flex-wrap gap-1 max-md:justify-end">{st.roles.map(r => <Badge key={r}>{r}</Badge>)}</span> },
                { key: 'actions', label: 'İşlemler', className: 'whitespace-nowrap',
                  render: st => <Button aria-label={'Rolleri Düzenle · ' + st.name} onClick={() => setSelectedStaffForRoles(st)}>Rolleri Düzenle</Button> },
              ]} />}
          </div>
        )}

        {/* MODALLAR */}
        {selectedStudentForModal && (
          <div className="fixed inset-0 bg-black/60 backdrop-blur-sm flex items-center justify-center p-4 z-50">
            <div className={`border rounded-2xl w-full max-w-lg p-6 shadow-2xl relative ${darkMode ? 'bg-slate-900 border-slate-800 text-white' : 'bg-white border-slate-200 text-slate-900'}`}>
              <button
                onClick={() => setSelectedStudentForModal(null)}
                className="absolute top-4 right-4 p-2 rounded-xl text-slate-400 hover:bg-slate-800"
              >
                <X className="w-5 h-5" />
              </button>
              <h2 className="text-xl font-bold mb-4">{selectedStudentForModal.name} - Detay</h2>
              <div className="space-y-3 text-sm">
                <p>
                  <strong>Sınıf / Şube:</strong> {selectedStudentForModal.grade}
                </p>
                <p>
                  <strong>Telefon:</strong> {selectedStudentForModal.phone}
                </p>
                <p>
                  <strong>Hedef Üniversite:</strong> {selectedStudentForModal.targetUniversity}
                </p>
                <p>
                  <strong>Hedef Bölüm:</strong> {selectedStudentForModal.targetDepartment}
                </p>
                <p>
                  <strong>Kurum:</strong> {selectedStudentForModal.institutionName || tenantName}
                </p>
                {selectedStudentForModal.createdByName && <p>
                  <strong>Kayıt Eden</strong> {selectedStudentForModal.createdByName}
                </p>}
              </div>
            </div>
          </div>
        )}

        {selectedStaffForRoles && (() => {
          const activeStaff =
            staffList.find((st) => st.id === selectedStaffForRoles.id) ||
            selectedStaffForRoles;

          return (
            <div className="fixed inset-0 bg-black/60 backdrop-blur-sm flex items-center justify-center p-4 z-50">
              <div className={`border rounded-2xl w-full max-w-md p-6 shadow-2xl relative ${darkMode ? 'bg-slate-900 border-slate-800 text-white' : 'bg-white border-slate-200 text-slate-900'}`}>
                <button
                  onClick={() => setSelectedStaffForRoles(null)}
                  className="absolute top-4 right-4 p-2 rounded-xl text-slate-400 hover:bg-slate-800"
                >
                  <X className="w-5 h-5" />
                </button>
                <h2 className="text-xl font-bold mb-4">{activeStaff.name} - Rolleri Düzenle</h2>
                <div className="space-y-2">
                  {['müdür', 'öğretmen', 'rehberlik', 'öğrenci koçu', 'öğrenci', 'veli'].map((role) => (
                    <label
                      key={role}
                      className={`flex items-center justify-between p-3 rounded-xl border cursor-pointer ${activeStaff.roles.includes(role) ? 'border-indigo-600 bg-indigo-600/10 text-indigo-400' : 'border-slate-800 bg-slate-950 text-slate-400'}`}
                    >
                      <span className="uppercase text-xs font-bold">{role}</span>
                      <input
                        type="checkbox"
                        checked={activeStaff.roles.includes(role)}
                        onChange={() => handleToggleRole(activeStaff.id, role)}
                        className="w-4 h-4 text-indigo-600 rounded"
                      />
                    </label>
                  ))}
                </div>
              </div>
            </div>
          );
        })()}
    </Workspace>
  );
}
