import test from 'node:test';
import assert from 'node:assert/strict';
import { clashes, difference, lineName, nextMonday, sorted, toSave } from './timetableDraft.js';

const row = (more = {}) => ({ lesson_id: null, teacher_id: 't', teacher: 'Ada', classroom_id: 'r', classroom: '11-B', subject: 'Fizik', day_of_week: 0, start_time: '09:00:00', end_time: '09:40:00', ...more });

test('a class or a teacher in two places is marked on both lessons', () => {
  const rows = [row(), row({ subject: 'Kimya', teacher_id: 'x', start_time: '09:30:00', end_time: '10:00:00' }),
    row({ classroom_id: 's', classroom: '11-A', start_time: '09:20:00', end_time: '09:25:00' }), row({ day_of_week: 1 }), row({ start_time: '10:00:00', end_time: '10:40:00' })];
  const found = clashes(rows);
  assert.deepEqual([...found.keys()].sort(), [0, 1, 2]);
  assert.match(found.get(0), /Kimya/);
  assert.match(found.get(2), /11-B/);
});

test('a change says what differs, and nothing else', () => {
  assert.deepEqual(difference({ before: row(), after: row({ teacher: 'Can', teacher_id: 'c', start_time: '10:00:00', end_time: '10:40:00' }) }),
    ['Öğretmen: Ada → Can', 'Saat: Pazartesi 09:00 – 09:40 → Pazartesi 10:00 – 10:40']);
  assert.equal(lineName(row()), 'Pazartesi 09:00 – 09:40 Fizik');
});

test('the days stay in order and the names are not sent back', () => {
  assert.deepEqual(sorted([row({ day_of_week: 2 }), row({ start_time: '08:00:00' }), row()]).map(item => [item.day_of_week, item.start_time]), [[0, '08:00:00'], [0, '09:00:00'], [2, '09:00:00']]);
  assert.deepEqual(Object.keys(toSave([row()])[0]), ['lesson_id', 'teacher_id', 'classroom_id', 'subject', 'day_of_week', 'start_time', 'end_time']);
  assert.equal(nextMonday('2027-01-02'), '2027-01-04');
  assert.equal(nextMonday('2027-01-04'), '2027-01-11');
});
