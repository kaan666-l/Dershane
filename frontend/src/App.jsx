import StudyAttendance from './pages/StudyAttendance';
import React, { useState, useEffect } from 'react';
import {
  Sun, Moon, LogIn, Users, CreditCard, LayoutDashboard, Plus, Trash2,
  Search, LogOut, Eye, X, BookOpen, UserCheck, UserCog, DollarSign,
  FileText, User, Clock, Calendar
} from 'lucide-react';

const API_BASE = 'http://localhost:8000';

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

const resolveRolesFromEmail = (mail = '') => {
  const normalized = mail.toLowerCase();
  if (normalized.includes('ogrenci')) return ['öğrenci'];
  if (normalized.includes('veli')) return ['veli'];
  if (normalized.includes('ogretmen')) return ['öğretmen'];
  return ['müdür', 'finans', 'öğretmen'];
};
const resolveClassroomName = (session, roomList = []) => {
  if (session?.classroom_name) return session.classroom_name;
  if (session?.classroom?.name) return session.classroom.name;
  const roomId = session?.classroom_id ?? session?.classroomId;
  const matched = roomList.find((r) => String(r.id) === String(roomId));
  return matched ? matched.name : roomId ? `Derslik #${roomId}` : 'Derslik Belirtilmedi';
};

export default function App() {
  const [darkMode, setDarkMode] = useState(() => {
    return localStorage.getItem('theme') === 'light' ? false : true;
  });

  const [isLoggedIn, setIsLoggedIn] = useState(false);
  const [email, setEmail] = useState('');
  const [password, setPassword] = useState('');

  const [currentRoles, setCurrentRoles] = useState(['müdür', 'finans', 'öğretmen']);
  const [activeTab, setActiveTab] = useState('dashboard');
  const [attendanceUser, setAttendanceUser] = useState(null);

  // Restore only the attendance screen, after checking the live account.
  useEffect(() => {
    if (isLoggedIn || !sessionStorage.getItem('attendanceUser') || !localStorage.getItem('access_token')) return;
    const controller = new AbortController();
    authFetch(`${API_BASE}/users/me`, { signal: controller.signal })
      .then(res => res.ok ? res.json() : null)
      .then(me => {
        if (controller.signal.aborted || !me || me.id !== sessionStorage.getItem('attendanceUser')) return;
        if (!['MUDUR', 'OGRETMEN'].includes(me.role)) return;
        setCurrentRoles([me.role === 'MUDUR' ? 'müdür' : 'öğretmen']);
        setAttendanceUser(me.id);
        setActiveTab('studyAttendance');
        setIsLoggedIn(true);
      })
      .catch(() => {});
    return () => controller.abort();
  }, [isLoggedIn]);

  useEffect(() => {
    if (isLoggedIn && activeTab !== 'studyAttendance') sessionStorage.removeItem('attendanceUser');
  }, [activeTab, isLoggedIn]);

  const [staffList, setStaffList] = useState([
    { id: 1, name: 'Ahmet Yılmaz (Müdür)', email: 'mudur@dershane.com', roles: ['müdür', 'finans', 'öğretmen'] },
    { id: 2, name: 'Ayşe Demir', email: 'ogretmen@dershane.com', roles: ['öğretmen'] },
    { id: 3, name: 'Mehmet Aksoy', email: 'veli@dershane.com', roles: ['veli'] },
    { id: 4, name: 'Caner Öğrenci', email: 'ogrenci@dershane.com', roles: ['öğrenci'] },
  ]);

  const [students, setStudents] = useState([]);
  const [homeworks, setHomeworks] = useState([
    {
      id: 1,
      title: 'Matematik İntegral Testi',
      description: 'Limit ve İntegral fasikülü çözülecek.',
      due_date: '2026-11-15 23:59',
      targetType: 'grade',
      targetValue: '12-A',
      assignedBy: 'Ayşe Demir',
      status: 'Bekliyor',
    },
  ]);

  const [classrooms, setClassrooms] = useState([
    { id: 1, name: 'Derslik 101', capacity: 24 },
    { id: 2, name: 'Derslik 102', capacity: 20 },
  ]);

  const [studySessions, setStudySessions] = useState([
    {
      id: 1,
      topic: 'TYT Matematik Soru Çözümü',
      subject: 'Matematik',
      classroomId: 1,
      classroomName: 'Derslik 101',
      date: '2026-12-06 14:00',
      status: 'Planlandı',
    },
  ]);

  // Öğrenci & Ödev Form State'leri
  const [newFirstName, setNewFirstName] = useState('');
  const [newLastName, setNewLastName] = useState('');
  const [newClassBranch, setNewClassBranch] = useState('');
  const [newPhone, setNewPhone] = useState('');

  const [newHwTitle, setNewHwTitle] = useState('');
  const [newHwDesc, setNewHwDesc] = useState('');
  const [newHwDueDate, setNewHwDueDate] = useState('');
  const [hwTargetType, setHwTargetType] = useState('grade');
  const [hwTargetValue, setHwTargetValue] = useState('');
  const [studentSearchQuery, setStudentSearchQuery] = useState('');

  // Etüt Form State'leri
  const [newStudyTopic, setNewStudyTopic] = useState('');
  const [newStudySubject, setNewStudySubject] = useState('');
  const [newStudyDate, setNewStudyDate] = useState('');
  const [newStudyClassroomId, setNewStudyClassroomId] = useState('');

  const [searchTerm, setSearchTerm] = useState('');
  const [selectedStudentForModal, setSelectedStudentForModal] = useState(null);
  const [selectedStaffForRoles, setSelectedStaffForRoles] = useState(null);
  const [newStudentEmail, setNewStudentEmail] = useState('');
  const [newStudentPassword, setNewStudentPassword] = useState('');
  const [currentUserName, setCurrentUserName] = useState('');
  const [tenantName, setTenantName] = useState('Kurum Paneli');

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
    authFetch(`${API_BASE}/users/?role=OGRENCI`, { method: 'GET' })
      .then((res) => {
        if (!res.ok) throw new Error(`HTTP error! status: ${res.status}`);
        return res.json();
      })
      .then((data) => {
        if (Array.isArray(data)) {
          const formatted = data.map((s) => ({
            id: s.id || s.user_id,
            firstName: s.first_name || 'İsimsiz',
            lastName: s.last_name || '',
            name: `${s.first_name || ''} ${s.last_name || ''}`.trim() || 'Öğrenci',
            grade: s.class_branch || (s.grade_level ? `${s.grade_level}. Sınıf` : '12-A'),
            phone: s.phone || '0555 000 0000',
            status: s.is_active !== false ? 'Aktif' : 'Pasif',
            targetUniversity: s.target_university || 'Belirtilmemiş',
            targetDepartment: s.target_department || 'Belirtilmemiş',
            totalDebt: s.total_debt || 40000,
            paidAmount: s.paid_amount || 0,
            exams: `Hedef: ${s.target_university || 'Seçilmedi'} / ${s.target_department || 'Seçilmedi'}`,
            attendance: s.attendance || { Matematik: 1, Fizik: 0, Kimya: 1, Türkçe: 0 },
          }));
          setStudents(formatted);
        }
      })
      .catch((err) => {
        console.log('Backend bağlantı uyarısı (Token veya 403/404), test verileri yükleniyor:', err);
        setStudents([
          {
            id: 1,
            firstName: 'Caner',
            lastName: 'Öğrenci',
            name: 'Caner Öğrenci',
            grade: '12-A',
            phone: '0555 111 2233',
            status: 'Aktif',
            targetUniversity: 'Boğaziçi Üniv.',
            targetDepartment: 'Bilgisayar Müh.',
            totalDebt: 40000,
            paidAmount: 15000,
            exams: 'TYT: 80 Net',
            attendance: { Matematik: 0, Fizik: 1 },
          },
          {
            id: 2,
            firstName: 'Zeynep',
            lastName: 'Kaya',
            name: 'Zeynep Kaya',
            grade: '11-B',
            phone: '0555 444 5566',
            status: 'Aktif',
            targetUniversity: 'Hacettepe Üniv.',
            targetDepartment: 'Tıp',
            totalDebt: 45000,
            paidAmount: 45000,
            exams: '11. Sınıf Ort: 90',
            attendance: { Matematik: 0, Fizik: 0 },
          },
        ]);
      });
  }, [isLoggedIn]);

  useEffect(() => {
    if (!isLoggedIn) return;

    const rolesToFetch = [
      { queryRole: 'OGRETMEN', label: 'öğretmen' },
      { queryRole: 'MUDUR', label: 'müdür' },
      { queryRole: 'VELI', label: 'veli' },
      { queryRole: 'FINANS', label: 'finans' },
    ];

    Promise.all(
      rolesToFetch.map(({ queryRole, label }) =>
        authFetch(`${API_BASE}/users/?role=${queryRole}`, { method: 'GET' })
          .then((res) => (res.ok ? res.json() : []))
          .then((list) => (Array.isArray(list) ? list.map((u) => ({ ...u, _roleLabel: label })) : []))
          .catch(() => [])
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
              : [String(u.role || u._roleLabel || '').toLowerCase()].filter(Boolean);

          if (mergedMap.has(userId)) {
            const existing = mergedMap.get(userId);
            existing.roles = Array.from(new Set([...existing.roles, ...incomingRoles]));
          } else {
            mergedMap.set(userId, {
              id: u.id || u.user_id,
              name: fullName,
              email: u.email || '-',
              roles: Array.from(new Set(incomingRoles)),
            });
          }
        });

        const formattedStaff = Array.from(mergedMap.values());
        if (formattedStaff.length > 0) {
          setStaffList(formattedStaff);
        }
      })
      .catch((err) => {
        console.log('Personel/diğer roller çekilemedi, mevcut liste korunuyor:', err);
      });
  }, [isLoggedIn]);

useEffect(() => {
    if (!isLoggedIn) return;

    const controller = new AbortController();
    authFetch(`${API_BASE}/users/me`, { method: 'GET', signal: controller.signal })
      .then((res) => (res.ok ? res.json() : null))
      .then((me) => {
        if (!me || controller.signal.aborted) return;
        const allowed = ['MUDUR', 'OGRETMEN'].includes(me.role);
        setAttendanceUser(allowed ? me.id : null);
        if (allowed) setCurrentRoles([me.role === 'MUDUR' ? 'müdür' : 'öğretmen']);
        const fullName = `${me.first_name || ''} ${me.last_name || ''}`.trim() || me.email || '';
        if (fullName) setCurrentUserName(fullName);
        if (me.tenant_name) {
          setTenantName(me.tenant_name);
        } else if (me.tenant_id) {
          setTenantName('Aktif Dershane Kurumu');
        }
      })
      .catch(() => {});
    return () => controller.abort();
  }, [isLoggedIn]);

  // Ödev, Derslik ve Etüt verilerini çekme
useEffect(() => {
    if (!isLoggedIn) return;

    authFetch(`${API_BASE}/homework/`, { method: 'GET' })
      .then((res) => (res.ok ? res.json() : null))
      .then((data) => {
        if (Array.isArray(data) && data.length > 0) {
          const formattedHw = data.map((h) => ({
            id: h.id,
            title: h.title || 'Başlıksız Ödev',
            description: h.description || 'Açıklama girilmedi',
            due_date: h.due_date ? String(h.due_date).replace('T', ' ').slice(0, 16) : 'Belirtilmedi',
            targetType: h.target_type || (h.student_id ? 'student' : 'grade'),
            targetValue: h.target_value || h.class_branch || h.student_name || '12-A',
            assignedBy: h.assigned_by || h.teacher_name || 'Öğretmen',
            status: h.status || (h.is_completed ? 'Tamamlandı' : 'Bekliyor'),
          }));
          setHomeworks(formattedHw);
        }
      })
      .catch((err) => console.log('Ödev listesi çekilemedi, mevcut liste korunuyor:', err));

    const roomsPromise = authFetch(`${API_BASE}/classrooms/`, { method: 'GET' })
      .then((res) => (res.ok ? res.json() : null))
      .then((data) => {
        if (Array.isArray(data) && data.length > 0) {
          const formattedRooms = data.map((c) => ({
            id: c.id,
            name: c.name || c.title || `Derslik #${c.id}`,
            capacity: c.capacity ?? 20,
          }));
          setClassrooms(formattedRooms);
          setNewStudyClassroomId((prev) => prev || String(formattedRooms[0].id));
          return formattedRooms;
        }
        return classrooms;
      })
      .catch((err) => {
        console.log('Derslik listesi çekilemedi:', err);
        return classrooms;
      });

    Promise.all([
      roomsPromise,
      authFetch(`${API_BASE}/study_sessions/`, { method: 'GET' })
        .then((res) => (res.ok ? res.json() : null))
        .catch((err) => {
          console.log('Etüt listesi çekilemedi:', err);
          return null;
        }),
    ]).then(([resolvedRooms, data]) => {
      if (Array.isArray(data) && data.length > 0) {
        const formattedSessions = data.map((s) => ({
          id: s.id,
          topic: s.topic || s.title || 'Etüt Seansı',
          subject: s.subject || 'Genel',
          classroomId: s.classroom_id,
          classroomName: resolveClassroomName(s, resolvedRooms),
          date: s.session_date || s.date || 'Planlandı',
          status: s.status || 'Planlandı',
        }));
        setStudySessions(formattedSessions);
      }
    });
  }, [isLoggedIn]);
  const handleLogin = async (e) => {
    e.preventDefault();
    try {
      const response = await fetch(`${API_BASE}/auth/login`, {
        method: 'POST',
        headers: {
          'Content-Type': 'application/json',
        },
        body: JSON.stringify({
          email,
          password,
        }),
      });

      if (response.ok) {
        const data = await response.json();
        if (data.access_token) {
          localStorage.setItem('access_token', data.access_token);
        }
        const roles = Array.isArray(data.roles) && data.roles.length > 0
          ? data.roles
          : resolveRolesFromEmail(email);
        setCurrentRoles(roles);
        setIsLoggedIn(true);
        setActiveTab(roles.includes('öğrenci') || roles.includes('veli') ? 'profile' : 'dashboard');
      } else {
        const errData = await response.json().catch(() => ({}));
        alert('Giriş başarısız: ' + (errData.detail || 'E-posta veya şifre hatalı.'));
      }
    } catch (err) {
      console.error('Login bağlantı hatası:', err);
      alert('Sunucuya bağlanılamadı.');
    }
  };

  const hasRole = (role) => currentRoles.includes(role);
  const isMudur = hasRole('müdür');
  const isTeacher = hasRole('öğretmen');
  const isStudent = hasRole('öğrenci');
  const isParent = hasRole('veli');

const handleAddStudent = async (e) => {
    e.preventDefault();
    if (!newFirstName || !newClassBranch) return;

    const cleanFirst = newFirstName.trim();
    const cleanLast = newLastName.trim();
    const generatedEmail =
      newStudentEmail.trim() ||
      `${cleanFirst.toLowerCase().replace(/[^a-z0-9]/g, '')}.${
        cleanLast.toLowerCase().replace(/[^a-z0-9]/g, '') || 'ogrenci'
      }.${Date.now().toString().slice(-4)}@dershane.local`;

    const parsedGrade = parseInt(newClassBranch, 10);
    const payload = {
      email: generatedEmail,
      password: newStudentPassword || 'Dershane123!',
      first_name: cleanFirst,
      last_name: cleanLast || 'Öğrenci',
      role: 'OGRENCI',
      phone: newPhone || '0555 000 0000',
      grade_level: Number.isNaN(parsedGrade) ? 12 : parsedGrade,
    };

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
            id: added.id || Date.now(),
            firstName: added.first_name || cleanFirst,
            lastName: added.last_name || cleanLast,
            name: `${added.first_name || cleanFirst} ${added.last_name || cleanLast}`.trim(),
            grade:
              newClassBranch ||
              (added.grade_level ? `${added.grade_level}. Sınıf` : '12-A'),
            phone: added.phone || newPhone || '0555 000 0000',
            status: added.is_active === false ? 'Pasif' : 'Aktif',
            targetUniversity: 'Belirtilmemiş',
            targetDepartment: 'Belirtilmemiş',
            totalDebt: 40000,
            paidAmount: 0,
            createdByName: createdByLabel,
            institutionName: institutionLabel,
            attendance: {},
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
        const errData = await response.json().catch(() => ({}));
        alert('Öğrenci veritabanına eklenemedi: ' + (errData.detail || response.status));
      }
    } catch (err) {
      console.error('Öğrenci ekleme hatası:', err);
      alert('Sunucuya bağlanılamadı.');
    }
  };

  const handleAddHomework = async (e) => {
    e.preventDefault();
    if (!newHwTitle || !hwTargetValue) {
      alert('Lütfen ödev başlığı ve hedef alanını doldurun!');
      return;
    }

    const fallbackDueDate = newHwDueDate || '2026-11-20 23:59';
    const localHw = {
      id: Date.now(),
      title: newHwTitle,
      description: newHwDesc || 'Açıklama girilmedi',
      due_date: fallbackDueDate,
      targetType: hwTargetType,
      targetValue: hwTargetValue,
      assignedBy: email || 'Öğretmen',
      status: 'Bekliyor',
    };

    try {
      const res = await authFetch(`${API_BASE}/homework/`, {
        method: 'POST',
        body: JSON.stringify({
          title: newHwTitle,
          description: newHwDesc || 'Açıklama girilmedi',
          due_date: fallbackDueDate,
          target_type: hwTargetType,
          target_value: hwTargetValue,
        }),
      });

      if (res.ok) {
        const created = await res.json();
        setHomeworks((prev) => [
          {
            ...localHw,
            id: created.id || localHw.id,
            title: created.title || localHw.title,
            description: created.description || localHw.description,
            due_date: created.due_date
              ? String(created.due_date).replace('T', ' ').slice(0, 16)
              : localHw.due_date,
          },
          ...prev,
        ]);
      } else {
        setHomeworks((prev) => [localHw, ...prev]);
      }
    } catch {
      setHomeworks((prev) => [localHw, ...prev]);
    }

    setNewHwTitle('');
    setNewHwDesc('');
    setNewHwDueDate('');
    setHwTargetValue('');
    setStudentSearchQuery('');
    alert('Ödev başarıyla atandı!');
  };

  const handleAddStudySession = async (e) => {
    e.preventDefault();
    if (!newStudyTopic || !newStudyDate) {
      alert('Lütfen etüt konusu ve tarih/saat bilgisini girin!');
      return;
    }

    const roomId = newStudyClassroomId || classrooms[0]?.id || '';
    const resolvedClassroomName = resolveClassroomName({ classroom_id: roomId }, classrooms);
    const localSession = {
      id: Date.now(),
      topic: newStudyTopic,
      subject: newStudySubject || 'Genel',
      classroomId: roomId,
      classroomName: resolvedClassroomName,
      date: newStudyDate,
      status: 'Planlandı',
    };

    try {
      const res = await authFetch(`${API_BASE}/study_sessions/`, {
        method: 'POST',
        body: JSON.stringify({
          topic: newStudyTopic,
          subject: newStudySubject || 'Genel',
          classroom_id: roomId,
          session_date: newStudyDate,
        }),
      });

      if (res.ok) {
        const created = await res.json();
        const finalRoomId = created.classroom_id ?? created.classroomId ?? roomId;
        setStudySessions((prev) => [
          {
            ...localSession,
            id: created.id || localSession.id,
            topic: created.topic || created.title || localSession.topic,
            subject: created.subject || localSession.subject,
            classroomId: finalRoomId,
            classroomName: resolveClassroomName(
              { ...created, classroom_id: finalRoomId },
              classrooms
            ),
            date: created.session_date
              ? String(created.session_date).replace('T', ' ').slice(0, 16)
              : created.date || localSession.date,
            status: created.status || localSession.status,
          },
          ...prev,
        ]);
      } else {
        setStudySessions((prev) => [localSession, ...prev]);
      }
    } catch {
      setStudySessions((prev) => [localSession, ...prev]);
    }

    setNewStudyTopic('');
    setNewStudySubject('');
    setNewStudyDate('');
    alert('Etüt seansı planlandı!');
  };
  
  const handleDeleteStudent = async (id) => {
    if (!isMudur) return alert('Sadece Müdür silebilir!');
    try {
      await authFetch(`${API_BASE}/users/${id}`, { method: 'DELETE' });
    } catch {}
    setStudents((prev) => prev.filter((s) => s.id !== id));
  };

  const handlePayInstallment = (studentId) => {
    setStudents((prev) =>
      prev.map((s) => (s.id === studentId ? { ...s, paidAmount: s.totalDebt } : s))
    );
  };

  const handleToggleRole = async (staffId, roleName) => {
    const targetStaff = staffList.find((st) => st.id === staffId);
    if (!targetStaff) return;

    const uiToBackendRole = {
      müdür: 'MUDUR',
      öğretmen: 'OGRETMEN',
      finans: 'FINANS',
      rehberlik: 'REHBERLIKCI',
      öğrenci: 'OGRENCI',
      veli: 'VELI',
      'öğrenci koçu': 'OGRENCI_KOCU',
    };

    const backendToUiRole = {
      MUDUR: 'müdür',
      OGRETMEN: 'öğretmen',
      FINANS: 'finans',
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
      FINANS: 'finans',
      VELI: 'veli',
      REHBERLIKCI: 'rehberlik',
      OGRENCI_KOCU: 'öğrenci koçu',
    };

    const payload = {
      email: newStaffEmail.trim(),
      password: newStaffPassword || 'Personel123!',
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
            id: created.id || Date.now(),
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

  const handleLogout = () => {
    sessionStorage.removeItem('attendanceUser');
    setAttendanceUser(null);
    localStorage.removeItem('access_token');
    setIsLoggedIn(false);
  };

  const filteredStudents = students.filter((s) => {
    const query = searchTerm.toLowerCase();
    return (
      (s.firstName && s.firstName.toLowerCase().includes(query)) ||
      (s.lastName && s.lastName.toLowerCase().includes(query)) ||
      (s.name && s.name.toLowerCase().includes(query)) ||
      (s.grade && s.grade.toLowerCase().includes(query)) ||
      (s.phone && s.phone.includes(query))
    );
  });

  if (!isLoggedIn) {
    return (
      <div className={`min-h-screen flex items-center justify-center p-4 ${darkMode ? 'bg-slate-950 text-white' : 'bg-slate-100 text-slate-900'}`}>
        <button
          onClick={() => setDarkMode(!darkMode)}
          className="absolute top-6 right-6 p-3 rounded-xl border flex items-center gap-2 text-sm font-medium shadow-sm"
        >
          {darkMode ? <Sun className="w-4 h-4 text-amber-400" /> : <Moon className="w-4 h-4" />}{' '}
          {darkMode ? 'Açık Mod' : 'Koyu Mod'}
        </button>
        <div className={`border rounded-3xl w-full max-w-md p-8 shadow-2xl ${darkMode ? 'bg-slate-900 border-slate-800' : 'bg-white border-slate-200'}`}>
          <div className="text-center mb-8">
            <h1 className="text-2xl font-bold">Dershane SaaS Giriş</h1>
            <p className="text-xs text-slate-400 mt-1">
              mudur@dershane.com, ogretmen@dershane.com, ogrenci@dershane.com, veli@dershane.com
            </p>
          </div>
          <form onSubmit={handleLogin} className="space-y-4">
            <div>
              <label className="block text-xs font-semibold uppercase mb-1 text-slate-400">E-posta</label>
              <input
                type="email"
                value={email}
                onChange={(e) => setEmail(e.target.value)}
                required
                placeholder="mudur@dershane.com"
                className={`w-full border rounded-xl px-4 py-3 text-sm ${darkMode ? 'bg-slate-950 border-slate-800 text-white' : 'bg-slate-50 border-slate-300'}`}
              />
            </div>
            <div>
              <label className="block text-xs font-semibold uppercase mb-1 text-slate-400">Şifre</label>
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
              type="submit"
              className="w-full bg-indigo-600 hover:bg-indigo-500 text-white font-medium py-3 rounded-xl shadow-lg flex items-center justify-center gap-2 mt-2"
            >
              <LogIn className="w-4 h-4" /> Giriş Yap
            </button>
          </form>
        </div>
      </div>
    );
  }

  // ÖĞRENCİ VEYA VELİ GÖRÜNÜMÜ
  if (isStudent || isParent) {
    const studentProfile = students[0] || {
      name: 'Caner Öğrenci',
      grade: '12-A',
      phone: '0555 111 2233',
      parentName: 'Mehmet Aksoy',
      parentPhone: '0532 999 8877',
      targetUniversity: 'Boğaziçi',
      targetDepartment: 'Bilgisayar',
      totalDebt: 40000,
      paidAmount: 15000,
      attendance: { Matematik: 1 },
    };

    return (
      <div className={`min-h-screen flex ${darkMode ? 'bg-slate-950 text-white' : 'bg-slate-100 text-slate-900'}`}>
        <aside className={`w-72 border-r flex flex-col justify-between p-6 shadow-xl ${darkMode ? 'bg-slate-900 border-slate-800' : 'bg-white border-slate-200'}`}>
          <div>
            <div className="flex items-center gap-3 mb-8">
              <div className="bg-emerald-600 p-3 rounded-2xl text-white font-bold">{isStudent ? 'ÖG' : 'VL'}</div>
              <div>
                <h2 className="font-bold text-base">{isStudent ? 'Öğrenci Portalı' : 'Veli Portalı'}</h2>
                <span className="text-[10px] bg-emerald-500/10 text-emerald-400 px-2.5 py-0.5 rounded-full font-semibold uppercase">
                  {isStudent ? 'Öğrenci' : 'Veli'}
                </span>
              </div>
            </div>
            <nav className="space-y-2">
              <button
                onClick={() => setActiveTab('profile')}
                className={`w-full flex items-center gap-3 px-4 py-3 rounded-xl text-sm font-medium ${activeTab === 'profile' ? 'bg-emerald-600 text-white shadow-lg' : 'text-slate-400 hover:bg-slate-800'}`}
              >
                <User className="w-4 h-4" /> {isStudent ? 'Kişisel Bilgilerim' : 'Öğrenci Durumu'}
              </button>
              <button
                onClick={() => setActiveTab('attendance')}
                className={`w-full flex items-center gap-3 px-4 py-3 rounded-xl text-sm font-medium ${activeTab === 'attendance' ? 'bg-emerald-600 text-white shadow-lg' : 'text-slate-400 hover:bg-slate-800'}`}
              >
                <UserCheck className="w-4 h-4" /> Devamsızlık Takibi
              </button>
              <button
                onClick={() => setActiveTab('homeworks')}
                className={`w-full flex items-center gap-3 px-4 py-3 rounded-xl text-sm font-medium ${activeTab === 'homeworks' ? 'bg-emerald-600 text-white shadow-lg' : 'text-slate-400 hover:bg-slate-800'}`}
              >
                <FileText className="w-4 h-4" /> Ödevler ve Süreler
              </button>
              <button
                onClick={() => setActiveTab('studies')}
                className={`w-full flex items-center gap-3 px-4 py-3 rounded-xl text-sm font-medium ${activeTab === 'studies' ? 'bg-emerald-600 text-white shadow-lg' : 'text-slate-400 hover:bg-slate-800'}`}
              >
                <Calendar className="w-4 h-4" /> Etüt Programı
              </button>
              {isParent && (
                <button
                  onClick={() => setActiveTab('finance')}
                  className={`w-full flex items-center gap-3 px-4 py-3 rounded-xl text-sm font-medium ${activeTab === 'finance' ? 'bg-emerald-600 text-white shadow-lg' : 'text-slate-400 hover:bg-slate-800'}`}
                >
                  <CreditCard className="w-4 h-4" /> Finans & Borç Durumu
                </button>
              )}
            </nav>
          </div>
          <button
            onClick={handleLogout}
            className="w-full flex items-center gap-3 px-4 py-2.5 rounded-xl text-sm font-medium text-rose-500 hover:bg-rose-500/10"
          >
            <LogOut className="w-4 h-4" /> Çıkış Yap
          </button>
        </aside>

        <main className="flex-1 p-10 overflow-y-auto flex justify-center">
          <div className="w-full max-w-4xl space-y-6">
            {activeTab === 'profile' && (
              <div className={`p-8 rounded-3xl border shadow-xl ${darkMode ? 'bg-slate-900 border-slate-800' : 'bg-white border-slate-200'}`}>
                <h1 className="text-2xl font-bold mb-6">{isStudent ? 'Kişisel Bilgilerim' : 'Öğrenci Bilgilendirme Ekranı'}</h1>
                <div className="flex items-center gap-4 pb-6 border-b border-slate-800">
                  <div className="bg-emerald-600 text-white w-14 h-14 rounded-2xl flex items-center justify-center font-bold text-xl">
                    {studentProfile.name.charAt(0)}
                  </div>
                  <div>
                    <h2 className="text-xl font-bold">{studentProfile.name}</h2>
                    <p className="text-sm text-slate-400">
                      Sınıf/Şube: {studentProfile.grade} • Durum:{' '}
                      <span className="text-emerald-500 font-semibold">{studentProfile.status}</span>
                    </p>
                  </div>
                </div>
                <div className="grid grid-cols-2 gap-4 pt-6 text-sm">
                  <div className={`p-4 rounded-2xl border ${darkMode ? 'bg-slate-950 border-slate-800' : 'bg-slate-50 border-slate-200'}`}>
                    <span className="text-xs text-slate-400 uppercase">Öğrenci Telefon</span>
                    <p className="font-bold mt-1">{studentProfile.phone}</p>
                  </div>
                  <div className={`p-4 rounded-2xl border ${darkMode ? 'bg-slate-950 border-slate-800' : 'bg-slate-50 border-slate-200'}`}>
                    <span className="text-xs text-slate-400 uppercase">Hedef Üniversite / Bölüm</span>
                    <p className="font-bold mt-1 text-emerald-500">
                      {studentProfile.targetUniversity} - {studentProfile.targetDepartment}
                    </p>
                  </div>
                </div>
              </div>
            )}

            {activeTab === 'attendance' && (
              <div className={`p-8 rounded-3xl border shadow-xl space-y-4 ${darkMode ? 'bg-slate-900 border-slate-800' : 'bg-white border-slate-200'}`}>
                <h1 className="text-2xl font-bold">Devamsızlık Takibi</h1>
                <div className="grid grid-cols-2 gap-4 pt-2">
                  {Object.entries(studentProfile.attendance || {}).map(([lesson, count]) => (
                    <div
                      key={lesson}
                      className={`p-4 rounded-2xl border flex justify-between items-center ${darkMode ? 'bg-slate-950 border-slate-800' : 'bg-slate-50 border-slate-200'}`}
                    >
                      <span className="font-semibold">{lesson}</span>
                      <span className="text-rose-500 font-bold bg-rose-500/10 px-3 py-1 rounded-full text-xs">
                        {count} Gün
                      </span>
                    </div>
                  ))}
                </div>
              </div>
            )}

            {activeTab === 'homeworks' && (
              <div className={`border rounded-3xl overflow-hidden shadow-xl ${darkMode ? 'bg-slate-900 border-slate-800' : 'bg-white border-slate-200'}`}>
                <div className="p-6 border-b border-slate-800">
                  <h1 className="text-xl font-bold">Ödevler ve Teslim Süreleri</h1>
                </div>
                <table className="w-full text-left text-sm">
                  <thead>
                    <tr className={`border-b text-xs uppercase ${darkMode ? 'border-slate-800 text-slate-400 bg-slate-950' : 'border-slate-200 text-slate-500 bg-slate-50'}`}>
                      <th className="p-4">Başlık</th>
                      <th className="p-4">Açıklama</th>
                      <th className="p-4">Son Teslim Tarihi</th>
                      <th className="p-4 text-right">Durum</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-slate-800/30">
                    {homeworks.map((hw) => (
                      <tr key={hw.id}>
                        <td className="p-4 font-bold">{hw.title}</td>
                        <td className="p-4 text-slate-400">{hw.description}</td>
                        <td className="p-4 text-indigo-400 flex items-center gap-1.5">
                          <Clock className="w-4 h-4" /> {hw.due_date}
                        </td>
                        <td className="p-4 text-right">
                          <span className="bg-amber-500/10 text-amber-500 px-3 py-1 rounded-full text-xs font-bold">
                            {hw.status || 'Yapılmadı'}
                          </span>
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}

            {activeTab === 'studies' && (
              <div className={`border rounded-3xl overflow-hidden shadow-xl ${darkMode ? 'bg-slate-900 border-slate-800' : 'bg-white border-slate-200'}`}>
                <div className="p-6 border-b border-slate-800">
                  <h1 className="text-xl font-bold">Planlanan Etüt Programı</h1>
                </div>
                <table className="w-full text-left text-sm">
                  <thead>
                    <tr className={`border-b text-xs uppercase ${darkMode ? 'border-slate-800 text-slate-400 bg-slate-950' : 'border-slate-200 text-slate-500 bg-slate-50'}`}>
                      <th className="p-4">Konu</th>
                      <th className="p-4">Ders</th>
                      <th className="p-4">Derslik</th>
                      <th className="p-4 text-right">Tarih / Saat</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-slate-800/30">
                    {studySessions.map((session) => (
                      <tr key={session.id}>
                        <td className="p-4 font-bold">{session.topic}</td>
                        <td className="p-4 text-slate-400">{session.subject}</td>
                        <td className="p-4 text-indigo-400">{session.classroomName}</td>
                        <td className="p-4 text-right text-emerald-400 font-semibold">{session.date}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}

            {activeTab === 'finance' && isParent && (
              <div className="grid grid-cols-3 gap-6">
                <div className={`p-6 rounded-3xl border shadow-xl ${darkMode ? 'bg-slate-900 border-slate-800' : 'bg-white border-slate-200'}`}>
                  <p className="text-xs font-semibold text-slate-400 uppercase">Toplam Tutar</p>
                  <h3 className="text-3xl font-bold mt-2 text-indigo-500">
                    {studentProfile.totalDebt?.toLocaleString()} TL
                  </h3>
                </div>
                <div className={`p-6 rounded-3xl border shadow-xl ${darkMode ? 'bg-slate-900 border-slate-800' : 'bg-white border-slate-200'}`}>
                  <p className="text-xs font-semibold text-slate-400 uppercase">Ödenen</p>
                  <h3 className="text-3xl font-bold mt-2 text-emerald-500">
                    {studentProfile.paidAmount?.toLocaleString()} TL
                  </h3>
                </div>
                <div className={`p-6 rounded-3xl border shadow-xl ${darkMode ? 'bg-slate-900 border-slate-800' : 'bg-white border-slate-200'}`}>
                  <p className="text-xs font-semibold text-slate-400 uppercase">Kalan Borç</p>
                  <h3 className="text-3xl font-bold mt-2 text-amber-500">
                    {(studentProfile.totalDebt - studentProfile.paidAmount).toLocaleString()} TL
                  </h3>
                </div>
              </div>
            )}
          </div>
        </main>
      </div>
    );
  }

  // MÜDÜR VEYA ÖĞRETMEN PANELİ
  return (
    <div className={`min-h-screen flex ${darkMode ? 'bg-slate-950 text-white' : 'bg-slate-100 text-slate-900'}`}>
      <aside className={`w-72 border-r flex flex-col justify-between p-6 shadow-xl ${darkMode ? 'bg-slate-900 border-slate-800' : 'bg-white border-slate-200'}`}>
        <div>
          <div className="flex items-center gap-3 mb-8">
            <div className="bg-indigo-600 p-3 rounded-2xl text-white font-bold">DS</div>
            <div>
              <h2 className="font-bold text-base">Dershane SaaS</h2>
              <div className="flex gap-1 mt-1 flex-wrap">
                {currentRoles.map((r) => (
                  <span key={r} className="text-[10px] bg-indigo-500/10 text-indigo-400 px-2 py-0.5 rounded-full uppercase">
                    {r}
                  </span>
                ))}
              </div>
            </div>
          </div>
          <nav className="space-y-2">
            <button
              onClick={() => setActiveTab('dashboard')}
              className={`w-full flex items-center gap-3 px-4 py-3 rounded-xl text-sm font-medium ${activeTab === 'dashboard' ? 'bg-indigo-600 text-white shadow-lg' : 'text-slate-400 hover:bg-slate-800'}`}
            >
              <LayoutDashboard className="w-4 h-4" /> Ana Sayfa
            </button>
            <button
              onClick={() => setActiveTab('students')}
              className={`w-full flex items-center gap-3 px-4 py-3 rounded-xl text-sm font-medium ${activeTab === 'students' ? 'bg-indigo-600 text-white shadow-lg' : 'text-slate-400 hover:bg-slate-800'}`}
            >
              <Users className="w-4 h-4" /> Öğrenci Yönetimi
            </button>
            {(isTeacher || isMudur) && (
              <>
                <button
                  onClick={() => setActiveTab('homeworks')}
                  className={`w-full flex items-center gap-3 px-4 py-3 rounded-xl text-sm font-medium ${activeTab === 'homeworks' ? 'bg-indigo-600 text-white shadow-lg' : 'text-slate-400 hover:bg-slate-800'}`}
                >
                  <FileText className="w-4 h-4" /> Ödev & Süre Atama
                </button>
                <button
                  onClick={() => setActiveTab('studies')}
                  className={`w-full flex items-center gap-3 px-4 py-3 rounded-xl text-sm font-medium ${activeTab === 'studies' ? 'bg-indigo-600 text-white shadow-lg' : 'text-slate-400 hover:bg-slate-800'}`}
                >
                  <BookOpen className="w-4 h-4" /> Etüt & Derslikler
                </button>
              </>
            )}
            {attendanceUser && (
              <button
                onClick={() => setActiveTab('studyAttendance')}
                className={`w-full flex items-center gap-3 px-4 py-3 rounded-xl text-sm font-medium ${activeTab === 'studyAttendance' ? 'bg-indigo-600 text-white shadow-lg' : 'text-slate-400 hover:bg-slate-800'}`}
              >
                <UserCheck className="w-4 h-4" /> Etüt Yoklama
              </button>
            )}
            {(hasRole('finans') || isMudur) && (
              <button
                onClick={() => setActiveTab('finances')}
                className={`w-full flex items-center gap-3 px-4 py-3 rounded-xl text-sm font-medium ${activeTab === 'finances' ? 'bg-indigo-600 text-white shadow-lg' : 'text-slate-400 hover:bg-slate-800'}`}
              >
                <CreditCard className="w-4 h-4" /> Taksit & Finans
              </button>
            )}
            {isMudur && (
              <button
                onClick={() => setActiveTab('staff')}
                className={`w-full flex items-center gap-3 px-4 py-3 rounded-xl text-sm font-medium ${activeTab === 'staff' ? 'bg-indigo-600 text-white shadow-lg' : 'text-slate-400 hover:bg-slate-800'}`}
              >
                <UserCog className="w-4 h-4" /> Rol & Personel
              </button>
            )}
          </nav>
        </div>
        <div className="space-y-3 pt-6 border-t border-slate-800">
          <button
            onClick={() => setDarkMode(!darkMode)}
            className={`w-full flex justify-between px-4 py-2.5 rounded-xl border text-sm font-medium ${darkMode ? 'bg-slate-950 border-slate-800' : 'bg-slate-50 border-slate-200'}`}
          >
            <span>Tema</span> {darkMode ? <Sun className="w-4 h-4 text-amber-400" /> : <Moon className="w-4 h-4" />}
          </button>
          <button
            onClick={handleLogout}
            className="w-full flex items-center gap-3 px-4 py-2.5 rounded-xl text-sm font-medium text-rose-500 hover:bg-rose-500/10"
          >
            <LogOut className="w-4 h-4" /> Çıkış Yap
          </button>
        </div>
      </aside>

      <main className="flex-1 p-10 overflow-y-auto">
        {activeTab === 'studyAttendance' && attendanceUser && (
          <StudyAttendance userId={attendanceUser} dark={darkMode} />
        )}
        {activeTab === 'dashboard' && (
          <div className="space-y-6">
            <h1 className="text-3xl font-bold">Genel Bakış</h1>
            <div className="grid grid-cols-4 gap-6">
              <div className={`p-6 rounded-3xl border shadow-xl ${darkMode ? 'bg-slate-900 border-slate-800' : 'bg-white border-slate-200'}`}>
                <p className="text-xs text-slate-400 uppercase font-semibold">Toplam Öğrenci</p>
                <h3 className="text-3xl font-bold mt-2">{students.length}</h3>
              </div>
              <div className={`p-6 rounded-3xl border shadow-xl ${darkMode ? 'bg-slate-900 border-slate-800' : 'bg-white border-slate-200'}`}>
                <p className="text-xs text-slate-400 uppercase font-semibold">Aktif Ödevler</p>
                <h3 className="text-3xl font-bold mt-2 text-indigo-500">{homeworks.length}</h3>
              </div>
              <div className={`p-6 rounded-3xl border shadow-xl ${darkMode ? 'bg-slate-900 border-slate-800' : 'bg-white border-slate-200'}`}>
                <p className="text-xs text-slate-400 uppercase font-semibold">Planlı Etüt</p>
                <h3 className="text-3xl font-bold mt-2 text-amber-400">{studySessions.length}</h3>
              </div>
              <div className={`p-6 rounded-3xl border shadow-xl ${darkMode ? 'bg-slate-900 border-slate-800' : 'bg-white border-slate-200'}`}>
                <p className="text-xs text-slate-400 uppercase font-semibold">Toplam Tahsilat</p>
                <h3 className="text-3xl font-bold mt-2 text-emerald-500">
                  {students.reduce((a, c) => a + c.paidAmount, 0).toLocaleString()} TL
                </h3>
              </div>
            </div>
          </div>
        )}

        {activeTab === 'students' && (
          <div className="space-y-6">
            <div className="flex justify-between items-center">
              <h1 className="text-3xl font-bold">Öğrenci Yönetimi</h1>
              <div className="relative">
                <Search className="absolute left-3.5 top-3 w-4 h-4 text-slate-400" />
                <input
                  type="text"
                  placeholder="İsim, sınıf veya telefon ile ara..."
                  value={searchTerm}
                  onChange={(e) => setSearchTerm(e.target.value)}
                  className={`pl-10 pr-4 py-2.5 rounded-xl border text-sm focus:outline-none w-80 ${darkMode ? 'bg-slate-900 border-slate-800 text-white' : 'bg-white border-slate-200'}`}
                />
              </div>
            </div>

            <form
              onSubmit={handleAddStudent}
              className={`p-6 rounded-3xl border grid grid-cols-3 gap-4 items-end shadow-xl ${darkMode ? 'bg-slate-900 border-slate-800' : 'bg-white border-slate-200'}`}
            >
              <div>
                <label className="block text-xs font-semibold uppercase mb-1 text-slate-400">Ad (First Name)</label>
                <input
                  type="text"
                  placeholder="Örn: Ayşe"
                  value={newFirstName}
                  onChange={(e) => setNewFirstName(e.target.value)}
                  required
                  className={`w-full border rounded-xl px-4 py-2.5 text-sm ${darkMode ? 'bg-slate-950 border-slate-800 text-white' : 'bg-slate-50 border-slate-300'}`}
                />
              </div>
              <div>
                <label className="block text-xs font-semibold uppercase mb-1 text-slate-400">Soyad (Last Name)</label>
                <input
                  type="text"
                  placeholder="Örn: Demir"
                  value={newLastName}
                  onChange={(e) => setNewLastName(e.target.value)}
                  required
                  className={`w-full border rounded-xl px-4 py-2.5 text-sm ${darkMode ? 'bg-slate-950 border-slate-800 text-white' : 'bg-slate-50 border-slate-300'}`}
                />
              </div>
              <div>
                <label className="block text-xs font-semibold uppercase mb-1 text-slate-400">Sınıf / Şube (Branch)</label>
                <input
                  type="text"
                  placeholder="Örn: 12-A"
                  value={newClassBranch}
                  onChange={(e) => setNewClassBranch(e.target.value)}
                  required
                  className={`w-full border rounded-xl px-4 py-2.5 text-sm ${darkMode ? 'bg-slate-950 border-slate-800 text-white' : 'bg-slate-50 border-slate-300'}`}
                />
              </div>
              <div>
                <label className="block text-xs font-semibold uppercase mb-1 text-slate-400">Telefon</label>
                <input
                  type="text"
                  placeholder="0555 000 0000"
                  value={newPhone}
                  onChange={(e) => setNewPhone(e.target.value)}
                  className={`w-full border rounded-xl px-4 py-2.5 text-sm ${darkMode ? 'bg-slate-950 border-slate-800 text-white' : 'bg-slate-50 border-slate-300'}`}
                />
              </div>
              <div>
                <label className="block text-xs font-semibold uppercase mb-1 text-slate-400">E-posta</label>
                <input
                  type="email"
                  placeholder="ogrenci@mail.com"
                  value={newStudentEmail}
                  onChange={(e) => setNewStudentEmail(e.target.value)}
                  className={`w-full border rounded-xl px-4 py-2.5 text-sm ${darkMode ? 'bg-slate-950 border-slate-800 text-white' : 'bg-slate-50 border-slate-300'}`}
                />
              </div>
              <div>
                <label className="block text-xs font-semibold uppercase mb-1 text-slate-400">Şifre</label>
                <input
                  type="password"
                  placeholder="Varsayılan: Dershane123!"
                  value={newStudentPassword}
                  onChange={(e) => setNewStudentPassword(e.target.value)}
                  className={`w-full border rounded-xl px-4 py-2.5 text-sm ${darkMode ? 'bg-slate-950 border-slate-800 text-white' : 'bg-slate-50 border-slate-300'}`}
                />
              </div>
              <button
                type="submit"
                className="col-span-3 bg-indigo-600 hover:bg-indigo-500 text-white font-medium py-2.5 px-4 rounded-xl shadow-lg flex items-center justify-center gap-2"
              >
                <Plus className="w-4 h-4" /> Öğrenci Ekle
              </button>
            </form>

            <div className={`border rounded-3xl overflow-hidden shadow-xl ${darkMode ? 'bg-slate-900 border-slate-800' : 'bg-white border-slate-200'}`}>
              <table className="w-full text-left text-sm">
                <thead>
                  <tr className={`border-b text-xs uppercase ${darkMode ? 'border-slate-800 text-slate-400 bg-slate-950' : 'border-slate-200 text-slate-500 bg-slate-50'}`}>
                    <th className="p-4">Ad Soyad</th>
                    <th className="p-4">Sınıf / Şube</th>
                    <th className="p-4">Hedef Üniversite</th>
                    <th className="p-4">Durum</th>
                    <th className="p-4 text-right">İşlemler</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-800/30">
                  {filteredStudents.length === 0 ? (
                    <tr>
                      <td colSpan="5" className="p-8 text-center text-slate-500">
                        Öğrenci bulunamadı.
                      </td>
                    </tr>
                  ) : (
                    filteredStudents.map((student) => (
                      <tr key={student.id}>
                        <td className="p-4 font-bold">{student.name}</td>
                        <td className="p-4">{student.grade}</td>
                        <td className="p-4 text-indigo-400">{student.targetUniversity}</td>
                        <td className="p-4">
                          <span className="bg-emerald-500/10 text-emerald-500 px-3 py-1 rounded-full text-xs font-semibold">
                            {student.status}
                          </span>
                        </td>
                        <td className="p-4 text-right flex justify-end gap-2">
                          <button
                            onClick={() => setSelectedStudentForModal(student)}
                            className="p-2 text-indigo-400 hover:bg-indigo-500/10 rounded-lg"
                          >
                            <Eye className="w-4 h-4" />
                          </button>
                          {isMudur && (
                            <button
                              onClick={() => handleDeleteStudent(student.id)}
                              className="p-2 text-rose-500 hover:bg-rose-500/10 rounded-lg"
                            >
                              <Trash2 className="w-4 h-4" />
                            </button>
                          )}
                        </td>
                      </tr>
                    ))
                  )}
                </tbody>
              </table>
            </div>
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
              className={`p-6 rounded-3xl border grid grid-cols-4 gap-4 items-end shadow-xl ${darkMode ? 'bg-slate-900 border-slate-800' : 'bg-white border-slate-200'}`}
            >
              <div>
                <label className="block text-xs font-semibold uppercase mb-1 text-slate-400">Ödev Başlığı (Title)</label>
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
                <label className="block text-xs font-semibold uppercase mb-1 text-slate-400">Açıklama (Description)</label>
                <input
                  type="text"
                  placeholder="Örn: Sayfa 50-70 arası"
                  value={newHwDesc}
                  onChange={(e) => setNewHwDesc(e.target.value)}
                  className={`w-full border rounded-xl px-4 py-2.5 text-sm ${darkMode ? 'bg-slate-950 border-slate-800 text-white' : 'bg-slate-50 border-slate-300'}`}
                />
              </div>
              <div>
                <label className="block text-xs font-semibold uppercase mb-1 text-slate-400">Son Teslim Tarihi (due_date)</label>
                <input
                  type="text"
                  placeholder="Örn: 2026-11-15 23:59"
                  value={newHwDueDate}
                  onChange={(e) => setNewHwDueDate(e.target.value)}
                  required
                  className={`w-full border rounded-xl px-4 py-2.5 text-sm ${darkMode ? 'bg-slate-950 border-slate-800 text-white' : 'bg-slate-50 border-slate-300'}`}
                />
              </div>
              <div>
                <label className="block text-xs font-semibold uppercase mb-1 text-slate-400">Atama Türü</label>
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

              <div className="relative col-span-3">
                <label className="block text-xs font-semibold uppercase mb-1 text-slate-400">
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
                    {studentSearchQuery && (
                      <div className={`absolute left-0 right-0 mt-1 border rounded-xl shadow-2xl z-20 max-h-40 overflow-y-auto ${darkMode ? 'bg-slate-900 border-slate-800' : 'bg-white border-slate-200'}`}>
                        {students
                          .filter((s) => s.name.toLowerCase().includes(studentSearchQuery.toLowerCase()))
                          .map((s) => (
                            <div
                              key={s.id}
                              onClick={() => {
                                setHwTargetValue(s.name);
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

              <button
                type="submit"
                className="bg-indigo-600 hover:bg-indigo-500 text-white font-medium py-2.5 px-4 rounded-xl shadow-lg flex items-center justify-center gap-2"
              >
                <Plus className="w-4 h-4" /> Ödev Ata
              </button>
            </form>

            <div className={`border rounded-3xl overflow-hidden shadow-xl ${darkMode ? 'bg-slate-900 border-slate-800' : 'bg-white border-slate-200'}`}>
              <table className="w-full text-left text-sm">
                <thead>
                  <tr className={`border-b text-xs uppercase ${darkMode ? 'border-slate-800 text-slate-400 bg-slate-950' : 'border-slate-200 text-slate-500 bg-slate-50'}`}>
                    <th className="p-4">Başlık</th>
                    <th className="p-4">Açıklama</th>
                    <th className="p-4">Hedef</th>
                    <th className="p-4">Son Teslim (due_date)</th>
                    <th className="p-4 text-right">Atayan</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-800/30">
                  {homeworks.map((hw) => (
                    <tr key={hw.id}>
                      <td className="p-4 font-bold">{hw.title}</td>
                      <td className="p-4 text-slate-400">{hw.description}</td>
                      <td className="p-4">
                        <span className="bg-indigo-500/10 text-indigo-400 px-3 py-1 rounded-full text-xs font-semibold">
                          {hw.targetType === 'grade' ? `Sınıf: ${hw.targetValue}` : `Öğrenci: ${hw.targetValue}`}
                        </span>
                      </td>
                      <td className="p-4 text-indigo-400">{hw.due_date}</td>
                      <td className="p-4 text-right text-xs text-slate-400">{hw.assignedBy}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </div>
        )}

        {activeTab === 'studies' && (isTeacher || isMudur) && (
          <div className="space-y-6">
            <div>
              <h1 className="text-3xl font-bold">Etüt & Derslik Yönetimi</h1>
              <p className="text-sm text-slate-400 mt-1">
                Kayıtlı derslikleri görüntüleyin ve yeni etüt seansı planlayın.
              </p>
            </div>

            <div className="grid grid-cols-3 gap-4">
              {classrooms.map((room) => (
                <div
                  key={room.id}
                  className={`p-5 rounded-3xl border shadow-lg ${darkMode ? 'bg-slate-900 border-slate-800' : 'bg-white border-slate-200'}`}
                >
                  <p className="text-xs text-slate-400 uppercase font-semibold">Derslik</p>
                  <h3 className="text-xl font-bold mt-1">{room.name}</h3>
                  <p className="text-xs text-indigo-400 mt-2">Kapasite: {room.capacity} Öğrenci</p>
                </div>
              ))}
            </div>

            <form
              onSubmit={handleAddStudySession}
              className={`p-6 rounded-3xl border grid grid-cols-5 gap-4 items-end shadow-xl ${darkMode ? 'bg-slate-900 border-slate-800' : 'bg-white border-slate-200'}`}
            >
              <div>
                <label className="block text-xs font-semibold uppercase mb-1 text-slate-400">Etüt Konusu</label>
                <input
                  type="text"
                  placeholder="Örn: Türev Soru Çözümü"
                  value={newStudyTopic}
                  onChange={(e) => setNewStudyTopic(e.target.value)}
                  required
                  className={`w-full border rounded-xl px-4 py-2.5 text-sm ${darkMode ? 'bg-slate-950 border-slate-800 text-white' : 'bg-slate-50 border-slate-300'}`}
                />
              </div>
              <div>
                <label className="block text-xs font-semibold uppercase mb-1 text-slate-400">Ders</label>
                <input
                  type="text"
                  placeholder="Örn: Matematik"
                  value={newStudySubject}
                  onChange={(e) => setNewStudySubject(e.target.value)}
                  className={`w-full border rounded-xl px-4 py-2.5 text-sm ${darkMode ? 'bg-slate-950 border-slate-800 text-white' : 'bg-slate-50 border-slate-300'}`}
                />
              </div>
              <div>
                <label className="block text-xs font-semibold uppercase mb-1 text-slate-400">Derslik</label>
                <select
                  value={newStudyClassroomId}
                  onChange={(e) => setNewStudyClassroomId(e.target.value)}
                  className={`w-full border rounded-xl px-4 py-2.5 text-sm ${darkMode ? 'bg-slate-950 border-slate-800 text-white' : 'bg-slate-50 border-slate-300'}`}
                >
                  {classrooms.map((c) => (
                    <option key={c.id} value={c.id}>
                      {c.name}
                    </option>
                  ))}
                </select>
              </div>
              <div>
                <label className="block text-xs font-semibold uppercase mb-1 text-slate-400">Tarih / Saat</label>
                <input
                  type="text"
                  placeholder="Örn: 2026-12-07 15:30"
                  value={newStudyDate}
                  onChange={(e) => setNewStudyDate(e.target.value)}
                  required
                  className={`w-full border rounded-xl px-4 py-2.5 text-sm ${darkMode ? 'bg-slate-950 border-slate-800 text-white' : 'bg-slate-50 border-slate-300'}`}
                />
              </div>
              <button
                type="submit"
                className="bg-indigo-600 hover:bg-indigo-500 text-white font-medium py-2.5 px-4 rounded-xl shadow-lg flex items-center justify-center gap-2"
              >
                <Plus className="w-4 h-4" /> Etüt Ekle
              </button>
            </form>

            <div className={`border rounded-3xl overflow-hidden shadow-xl ${darkMode ? 'bg-slate-900 border-slate-800' : 'bg-white border-slate-200'}`}>
              <table className="w-full text-left text-sm">
                <thead>
                  <tr className={`border-b text-xs uppercase ${darkMode ? 'border-slate-800 text-slate-400 bg-slate-950' : 'border-slate-200 text-slate-500 bg-slate-50'}`}>
                    <th className="p-4">Konu</th>
                    <th className="p-4">Ders</th>
                    <th className="p-4">Derslik</th>
                    <th className="p-4">Tarih / Saat</th>
                    <th className="p-4 text-right">Durum</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-800/30">
                  {studySessions.map((session) => (
                    <tr key={session.id}>
                      <td className="p-4 font-bold">{session.topic}</td>
                      <td className="p-4 text-slate-400">{session.subject}</td>
                      <td className="p-4 text-indigo-400">{session.classroomName}</td>
                      <td className="p-4 text-emerald-400 font-semibold">{session.date}</td>
                      <td className="p-4 text-right">
                        <span className="bg-emerald-500/10 text-emerald-500 px-3 py-1 rounded-full text-xs font-semibold">
                          {session.status}
                        </span>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </div>
        )}

        {activeTab === 'finances' && (hasRole('finans') || isMudur) && (
          <div className="space-y-6">
            <h1 className="text-3xl font-bold">Finans & Taksit Yönetimi</h1>
            <div className={`border rounded-3xl overflow-hidden shadow-xl ${darkMode ? 'bg-slate-900 border-slate-800' : 'bg-white border-slate-200'}`}>
              <table className="w-full text-left text-sm">
                <thead>
                  <tr className={`border-b text-xs uppercase ${darkMode ? 'border-slate-800 text-slate-400 bg-slate-950' : 'border-slate-200 text-slate-500 bg-slate-50'}`}>
                    <th className="p-4">Öğrenci</th>
                    <th className="p-4">Sınıf / Şube</th>
                    <th className="p-4">Borç</th>
                    <th className="p-4">Ödenen</th>
                    <th className="p-4 text-right">İşlem</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-800/30">
                  {students.map((s) => (
                    <tr key={s.id}>
                      <td className="p-4 font-bold">{s.name}</td>
                      <td className="p-4">{s.grade}</td>
                      <td className="p-4">{s.totalDebt?.toLocaleString()} TL</td>
                      <td className="p-4 text-emerald-500 font-semibold">{s.paidAmount?.toLocaleString()} TL</td>
                      <td className="p-4 text-right">
                        {s.paidAmount < s.totalDebt ? (
                          <button
                            onClick={() => handlePayInstallment(s.id)}
                            className="bg-emerald-600 hover:bg-emerald-500 text-white px-3 py-1.5 rounded-xl text-xs font-medium ml-auto flex items-center gap-1"
                          >
                            <DollarSign className="w-3.5 h-3.5" /> Ödeme Al
                          </button>
                        ) : (
                          <span className="text-xs text-slate-500 font-semibold">Kapandı</span>
                        )}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </div>
        )}

        {activeTab === 'staff' && isMudur && (
          <div className="space-y-6">
            <h1 className="text-3xl font-bold">Personel ve Rol Dağıtımı</h1>

            <form
              onSubmit={handleAddStaff}
              className={`p-6 rounded-3xl border grid grid-cols-6 gap-4 items-end shadow-xl ${darkMode ? 'bg-slate-900 border-slate-800' : 'bg-white border-slate-200'}`}
            >
              <div>
                <label className="block text-xs font-semibold uppercase mb-1 text-slate-400">Ad</label>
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
                <label className="block text-xs font-semibold uppercase mb-1 text-slate-400">Soyad</label>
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
                <label className="block text-xs font-semibold uppercase mb-1 text-slate-400">E-posta</label>
                <input
                  type="email"
                  placeholder="personel@dershane.com"
                  value={newStaffEmail}
                  onChange={(e) => setNewStaffEmail(e.target.value)}
                  required
                  className={`w-full border rounded-xl px-4 py-2.5 text-sm ${darkMode ? 'bg-slate-950 border-slate-800 text-white' : 'bg-slate-50 border-slate-300'}`}
                />
              </div>
              <div>
                <label className="block text-xs font-semibold uppercase mb-1 text-slate-400">Rol</label>
                <select
                  value={newStaffRole}
                  onChange={(e) => setNewStaffRole(e.target.value)}
                  className={`w-full border rounded-xl px-4 py-2.5 text-sm ${darkMode ? 'bg-slate-950 border-slate-800 text-white' : 'bg-slate-50 border-slate-300'}`}
                >
                  <option value="OGRETMEN">Öğretmen</option>
                  <option value="MUDUR">Müdür</option>
                  <option value="FINANS">Finans</option>
                  <option value="VELI">Veli</option>
                  <option value="REHBERLIKCI">Rehberlik</option>
                  <option value="OGRENCI_KOCU">Öğrenci Koçu</option>
                </select>
              </div>
              <div>
                <label className="block text-xs font-semibold uppercase mb-1 text-slate-400">
                  {newStaffRole === 'OGRETMEN' ? 'Branş' : 'Şifre'}
                </label>
                {newStaffRole === 'OGRETMEN' ? (
                  <input
                    type="text"
                    placeholder="Örn: Matematik"
                    value={newStaffBranch}
                    onChange={(e) => setNewStaffBranch(e.target.value)}
                    className={`w-full border rounded-xl px-4 py-2.5 text-sm ${darkMode ? 'bg-slate-950 border-slate-800 text-white' : 'bg-slate-50 border-slate-300'}`}
                  />
                ) : (
                  <input
                    type="password"
                    placeholder="Varsayılan: Personel123!"
                    value={newStaffPassword}
                    onChange={(e) => setNewStaffPassword(e.target.value)}
                    className={`w-full border rounded-xl px-4 py-2.5 text-sm ${darkMode ? 'bg-slate-950 border-slate-800 text-white' : 'bg-slate-50 border-slate-300'}`}
                  />
                )}
              </div>
              <button
                type="submit"
                className="bg-indigo-600 hover:bg-indigo-500 text-white font-medium py-2.5 px-4 rounded-xl shadow-lg flex items-center justify-center gap-2"
              >
                <Plus className="w-4 h-4" /> Personel Ekle
              </button>
            </form>

            <div className={`border rounded-3xl overflow-hidden shadow-xl ${darkMode ? 'bg-slate-900 border-slate-800' : 'bg-white border-slate-200'}`}>
              <table className="w-full text-left text-sm">
                <thead>
                  <tr className={`border-b text-xs uppercase ${darkMode ? 'border-slate-800 text-slate-400 bg-slate-950' : 'border-slate-200 text-slate-500 bg-slate-50'}`}>
                    <th className="p-4">Personel</th>
                    <th className="p-4">E-posta</th>
                    <th className="p-4">Roller</th>
                    <th className="p-4 text-right">Yönet</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-800/30">
                  {staffList.map((st) => (
                    <tr key={st.id}>
                      <td className="p-4 font-bold">{st.name}</td>
                      <td className="p-4 text-xs text-slate-400">{st.email}</td>
                      <td className="p-4">
                        <div className="flex gap-1 flex-wrap">
                          {st.roles.map((r) => (
                            <span key={r} className="bg-indigo-500/10 text-indigo-400 px-2 py-0.5 rounded-full text-xs uppercase">
                              {r}
                            </span>
                          ))}
                        </div>
                      </td>
                      <td className="p-4 text-right">
                        <button
                          onClick={() => setSelectedStaffForRoles(st)}
                          className="bg-indigo-600 hover:bg-indigo-500 text-white px-3 py-1.5 rounded-xl text-xs font-medium"
                        >
                          Rolleri Düzenle
                        </button>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </div>
        )}

        {/* MODALLAR */}
        {selectedStudentForModal && (
          <div className="fixed inset-0 bg-black/60 backdrop-blur-sm flex items-center justify-center p-4 z-50">
            <div className={`border rounded-3xl w-full max-w-lg p-6 shadow-2xl relative ${darkMode ? 'bg-slate-900 border-slate-800 text-white' : 'bg-white border-slate-200 text-slate-900'}`}>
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
                <p>
                  <strong>Kayıt Eden:</strong> {selectedStudentForModal.createdByName || currentUserName || email}
                </p>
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
              <div className={`border rounded-3xl w-full max-w-md p-6 shadow-2xl relative ${darkMode ? 'bg-slate-900 border-slate-800 text-white' : 'bg-white border-slate-200 text-slate-900'}`}>
                <button
                  onClick={() => setSelectedStaffForRoles(null)}
                  className="absolute top-4 right-4 p-2 rounded-xl text-slate-400 hover:bg-slate-800"
                >
                  <X className="w-5 h-5" />
                </button>
                <h2 className="text-xl font-bold mb-4">{activeStaff.name} - Rolleri Düzenle</h2>
                <div className="space-y-2">
                  {['müdür', 'öğretmen', 'finans', 'rehberlik', 'öğrenci', 'veli'].map((role) => (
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
      </main>
    </div>
  );
}