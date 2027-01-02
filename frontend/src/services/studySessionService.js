import api from './api';

// Haftalık dersler ve etütler ayrı kaydedilir, ekranda aynı alan adlarıyla kullanılır.
const rolls = { lesson: ['/class-schedules/attendance', 'lesson_id'], study: ['/study-sessions/attendance', 'session_id'] };
const withEvent = (rows, key) => rows.map(row => ({ ...row, event: row[key] }));

export async function getAttendance(kind, day, signal) {
  const [path, key] = rolls[kind];
  const { data } = await api.get(path, { params: { day }, signal });
  return withEvent(data, key);
}

export async function saveAttendance(kind, rows) {
  const [path, key] = rolls[kind];
  const { data } = await api.put(path, rows.map(({ event, day, student_id, status, note, reason }) => ({
    [key]: event, ...(kind === 'lesson' ? { day } : {}), student_id, status, note, reason,
  })));
  return withEvent(data, key);
}

// Uygulamaya ulaşılamadığında elle doldurulacak boş listeler.
export async function getBlankRolls(day, days, signal) {
  const { data } = await api.get('/class-schedules/attendance/sheets', { params: { day, days }, signal });
  return data;
}

export async function getMissingRolls(signal) {
  const { data } = await api.get('/study-sessions/attendance/missing', { signal });
  return data;
}

export async function getAssignmentOptions(signal) {
  const { data } = await api.get('/study-sessions/assignment-options', { signal });
  return data;
}

export async function checkAvailability(params, signal) {
  const { data } = await api.get('/availability/check', { params, signal });
  return data.blocked_reason;
}

export async function assignStudy(payload) {
  const { data } = await api.post('/study-sessions/assign', payload);
  return data;
}

export async function getChildren(signal) {
  const { data } = await api.get('/parent/my-children', { signal });
  return data;
}

export async function getAttendanceReport(childId, signal) {
  const { data } = await api.get('/study-sessions/reports/attendance', {
    params: childId ? { student_id: childId } : {}, signal,
  });
  return data;
}

// Öğretmenin bugünkü sınıf dersleri, günlük akıştaki etütlerle aynı alan adlarıyla.
export async function getTodayLessons(signal) {
  const { data } = await api.get('/class-schedules/today', { signal });
  const clock = value => new Date(value).toLocaleTimeString('tr-TR', { timeZone: 'Europe/Istanbul', hour: '2-digit', minute: '2-digit' });
  return data.map(row => ({
    id: row.id, lesson: true, subject: row.subject, topic: 'Sınıf dersi', classroomName: row.classroom,
    day: new Date(row.start_datetime).toLocaleDateString('sv-SE', { timeZone: 'Europe/Istanbul' }),
    startsAt: Date.parse(row.start_datetime), date: `${clock(row.start_datetime)} – ${clock(row.end_datetime)}`, blocked: row.blocked,
  }));
}

export async function getSchedule(signal, childId) {
  const url = childId ? `/parent/child-sessions/${childId}` : '/study-sessions/schedule';
  const response = await api.get(url, { signal });
  if (childId && response.data?.student_id !== childId) throw new Error('Öğrenci eşleşmedi.');
  const data = childId ? response.data.sessions.filter(row => !['PENDING', 'CANCELLED'].includes(row.status)) : response.data;
  const zone = { timeZone: 'Europe/Istanbul' };
  return data.map(row => ({
    id: row.id || row.session_id,
    subject: row.subject?.trim() || 'Genel / Belirtilmemiş',
    attendance: row.attendance_status,
    topic: row.is_coaching ? ['Görüşme', row.notes].filter(Boolean).join(' · ') : row.notes || row.title || 'Etüt',
    classroomName: row.classroom_name || 'Derslik belirtilmedi',
    startsAt: Date.parse(row.start_datetime),
    day: new Date(row.start_datetime).toLocaleDateString('sv-SE', zone),
    date: new Date(row.start_datetime).toLocaleString('tr-TR', {
      ...zone, dateStyle: 'short', timeStyle: 'short',
    }),
  }));
}
