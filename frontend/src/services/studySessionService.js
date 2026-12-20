import api from './api';

const path = '/study-sessions/attendance';

export async function getAttendance(day, signal) {
  const { data } = await api.get(path, { params: { day }, signal });
  return data;
}

export async function saveAttendance(rows) {
  const items = rows.map(({ session_id, student_id, status, note }) => ({
    session_id, student_id, status, note,
  }));
  const { data } = await api.put(path, items);
  return data;
}


export async function getAssignmentOptions(signal) {
  const { data } = await api.get('/study-sessions/assignment-options', { signal });
  return data;
}

export async function assignStudy(payload) {
  const { data } = await api.post('/study-sessions/assign', payload);
  return data;
}

export async function getSchedule(signal) {
  const { data } = await api.get('/study-sessions/schedule', { signal });
  const zone = { timeZone: 'Europe/Istanbul' };
  return data.map(row => ({
    id: row.id,
    subject: row.subject,
    topic: row.notes || 'Etüt',
    classroomName: row.classroom_name || 'Derslik belirtilmedi',
    day: new Date(row.start_datetime).toLocaleDateString('sv-SE', zone),
    date: new Date(row.start_datetime).toLocaleString('tr-TR', {
      ...zone, dateStyle: 'short', timeStyle: 'short',
    }),
  }));
}
