export function parseAttendance(data, studentId, parent) {
  if ((parent || data?.student_id) && data?.student_id !== studentId) {
    throw new Error('Öğrenci eşleşmedi.');
  }
  const rows = Array.isArray(data) ? data : data?.records ?? data?.history;
  if (rows == null && [data?.attended_count, data?.absent_count].every(n => Number.isInteger(n) && n >= 0)) {
    return { summary: { attended: data.attended_count, absent: data.absent_count } };
  }
  if (!Array.isArray(rows)) throw new Error('Geçersiz yoklama yanıtı');
  const records = [];
  for (const row of rows) {
    if (!row || (row.student_id && row.student_id !== studentId)) continue;
    const mark = String(row.attendance_status || row.status || '').trim().toLowerCase();
    const status = mark === 'completed' ? 'present' : mark;
    if (!['present', 'late', 'absent', 'excused'].includes(status)) continue;
    const stamp = row.start_datetime || row.date;
    records.push({
      session_id: row.session_id || row.id || 'legacy-' + records.length,
      subject: typeof row.subject === 'string' ? row.subject : 'Etüt',
      start_datetime: typeof stamp === 'string' && Number.isFinite(Date.parse(stamp)) ? stamp : null,
      status,
    });
  }
  return { records, skipped: rows.length - records.length };
}
