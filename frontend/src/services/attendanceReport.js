const marks = ['present', 'late', 'absent', 'excused'];

function parseRows(rows, studentId) {
  const records = [];
  for (const row of rows) {
    if (!row || (row.student_id && row.student_id !== studentId)) continue;
    const mark = String(row.attendance_status || row.status || '').trim().toLowerCase();
    const status = mark === 'completed' ? 'present' : mark;
    if (!marks.includes(status)) continue;
    const stamp = row.start_datetime || row.date;
    records.push({
      session_id: row.session_id || row.id || 'legacy-' + records.length,
      subject: typeof row.subject === 'string' && row.subject.trim() ? row.subject.trim() : 'Genel / Belirtilmemiş',
      start_datetime: typeof stamp === 'string' && Number.isFinite(Date.parse(stamp)) ? stamp : null,
      status,
    });
  }
  return { records, skipped: rows.length - records.length };
}

// records etüt ve görüşmeler, lessons haftalık derslerdir. İkisi ayrı sayılır.
export function parseAttendance(data, studentId, parent) {
  if ((parent || data?.student_id) && data?.student_id !== studentId) {
    throw new Error('Öğrenci eşleşmedi.');
  }
  const rows = Array.isArray(data) ? data : data?.records ?? data?.history;
  if (rows == null && [data?.attended_count, data?.absent_count].every(n => Number.isInteger(n) && n >= 0)) {
    return { summary: { attended: data.attended_count, absent: data.absent_count } };
  }
  if (!Array.isArray(rows)) throw new Error('Geçersiz yoklama yanıtı');
  return { ...parseRows(rows, studentId), lessons: parseRows(Array.isArray(data?.lessons) ? data.lessons : [], studentId).records };
}

export function bySubject(records) {
  const groups = new Map();
  for (const { subject, status } of records) {
    const key = subject.toLocaleLowerCase('tr');
    if (!groups.has(key)) groups.set(key, { subject, present: 0, late: 0, absent: 0, excused: 0 });
    groups.get(key)[status]++;
  }
  return [...groups.values()].sort((a, b) => b.absent - a.absent || a.subject.localeCompare(b.subject, 'tr'));
}

// Geç gelen katılmış sayılır. İzinli kayıt orana girmez.
export function attendanceRate(records) {
  const absent = records.filter(row => row.status === 'absent').length;
  const attended = records.filter(row => row.status === 'present' || row.status === 'late').length;
  const total = attended + absent;
  return { total, attended, absent, rate: total ? Math.round(100 * attended / total) : null };
}

// before, sunucudaki kayıtlı durumdur. Bitmiş saatin kaydı ancak nedeniyle değişir. Son sözü sunucu söyler.
export function needsReason(row, now = Date.now()) {
  return Boolean(row.dirty && row.before && row.before !== row.status && Date.parse(row.end_datetime) <= now);
}
