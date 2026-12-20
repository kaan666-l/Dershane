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
