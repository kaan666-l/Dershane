import test from 'node:test';
import assert from 'node:assert/strict';
import { bySubject, parseAttendance } from './attendanceReport.js';

test('legacy report with totals only does not invent daily records', () => {
  const report = parseAttendance({ student_id: 'a', attended_count: 4, absent_count: 2 }, 'a', true);
  assert.deepEqual(report, { summary: { attended: 4, absent: 2 } });
});

test('normalizes legacy states and excludes unrelated or unknown marks', () => {
  const data = { student_id: 'a', records: [
    { status: 'COMPLETED', date: '2024-01-02' }, { status: 'ABSENT', date: 'invalid' },
    { status: 'COMPLETED', attendance_status: 'late' }, { status: 'excused' },
    { status: 'CANCELLED' }, null, { student_id: 'b', status: 'present' },
  ] };
  const { records, skipped } = parseAttendance(data, 'a', true);
  assert.deepEqual(records.map(r => r.status), ['present', 'absent', 'late', 'excused']);
  assert.equal(skipped, 3);
  assert.equal(records[1].start_datetime, null);
});

test('requires the selected child on a parent report', () => {
  assert.throws(() => parseAttendance({ student_id: 'b', records: [] }, 'a', true));
  assert.throws(() => parseAttendance([], 'a', true));
});

test('counts each recorded mark once, including old records without a subject', () => {
  const { records } = parseAttendance([
    { subject: ' Fizik ', status: 'absent' }, { subject: 'fizik', status: 'late' },
    { subject: '  ', status: 'completed' }, { status: 'excused' }, { status: 'cancelled' },
  ], 'a', false);
  assert.deepEqual(bySubject(records), [
    { subject: 'Fizik', present: 0, late: 1, absent: 1, excused: 0 },
    { subject: 'Genel / Belirtilmemiş', present: 1, late: 0, absent: 0, excused: 1 },
  ]);
});
