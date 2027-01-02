import test from 'node:test';
import assert from 'node:assert/strict';
import { addDays, addMonths, cardLines, dropTime, freeBlocks, hourRange, layoutDay, matches, minutes, monthDays, moveKey, moveState,
  upcoming, weekStart, weekday } from './calendarLayout.js';
import { demoLessons } from './demoSchedule.js';
import { byLesson, chartPath, chartPoints, compareExams, NO_LESSON, splitTopic, weakTopics } from './examAnalysis.js';

test('dates cross months, years and leap days', () => {
  assert.equal(addDays('2024-02-28', 2), '2024-03-01');
  assert.equal(addMonths('2024-01-31', 1), '2024-02-29');
  assert.equal(addMonths('2024-12-15', 1), '2025-01-15');
  assert.equal(addMonths('2024-01-15', -1), '2023-12-15');
  assert.equal(weekStart('2024-06-09'), '2024-06-03');
  assert.equal(weekday('2024-06-09'), 6);
  const days = monthDays('2024-06-20');
  assert.deepEqual([days.length, days[0], days[41]], [42, '2024-05-27', '2024-07-07']);
});

test('overlapping entries share the width and later entries do not', () => {
  const placed = layoutDay([
    { id: 1, start: '09:00', end: '10:00' }, { id: 2, start: '09:30', end: '10:30' },
    { id: 3, start: '10:00', end: '11:00' }, { id: 4, start: '11:00', end: '12:00' },
  ]);
  assert.deepEqual(placed.map(p => [p.item.id, p.lane, p.lanes]), [[1, 0, 2], [2, 1, 2], [3, 0, 2], [4, 0, 1]]);
  assert.deepEqual(hourRange([{ start: '07:30', end: '21:10' }]), [7, 22]);
  assert.deepEqual(hourRange([]), [8, 20]);
});

test('a dropped card snaps to quarter hours and stays inside the day', () => {
  assert.equal(dropTime(100, 64, 8, 60), '09:30');
  assert.equal(dropTime(-40, 64, 8, 60), '08:00');
  assert.ok(minutes(dropTime(9999, 64, 8, 60)) + 60 < 1440);
});

test('40 and 45 minute cards fit four lines, shorter cards fit fewer', () => {
  assert.deepEqual([45, 40, 30, 25, 10].map(length => cardLines(length, 104)), [5, 4, 3, 2, 1]);
});

test('free ranges become exact starts and never offer a slot that is too short', () => {
  const slots = [{ day: '2024-06-04', start: '08:00', end: '09:00' }, { day: '2024-06-05', start: '09:00', end: '09:30' },
    { day: '2024-06-05', start: '10:00', end: '11:40' }, { day: '2024-06-06', start: '09:40', end: '10:20' }];
  const open = upcoming(slots, '2024-06-05', '10:03');
  assert.deepEqual(open.map(slot => [slot.day, slot.start]), [['2024-06-05', '10:05'], ['2024-06-06', '09:40']]);
  assert.deepEqual(freeBlocks(open, 40).map(slot => [slot.start, slot.end, slot.fits]),
    [['10:05', '10:45', true], ['10:45', '11:25', true], ['11:25', '11:40', false], ['09:40', '10:20', true]]);
  assert.deepEqual(upcoming([{ day: '2024-06-05', start: '23:00', end: '23:59' }], '2024-06-05', '23:57'), []);
});

test('a move target is free only after its own answer arrives', () => {
  const item = { id: 'a', day: '2024-06-05', start: '09:00', end: '09:40', start_datetime: '2024-06-05T09:00:00+03:00' };
  const key = moveKey(item.id, item.start_datetime, item.day, '10:00');
  const tone = (start, result) => moveState(item, item.day, start, result).tone;
  assert.equal(moveState(item, '', '10:00', null), null);
  assert.equal(tone('09:00', null), 'same');
  assert.equal(tone('10:00', null), 'loading');
  assert.equal(tone('10:15', { key, available: true }), 'loading');
  assert.equal(tone('10:00', { key, failed: true }), 'failed');
  assert.equal(tone('10:00', { key }), 'blocked');
  assert.equal(tone('23:30', { key, available: true }), 'blocked');
  assert.deepEqual(moveState(item, item.day, '10:00', { key, available: true }), { tone: 'free', text: 'Çakışma yok', end: '10:40' });
  assert.equal(moveState(item, item.day, '10:00', { key, available: false, reason: 'Öğretmen izinli.' }).text, 'Öğretmen izinli.');
});

test('calendar search uses Turkish letters and every word', () => {
  const item = { subject: 'İngilizce', topic: null, teacher: 'Işıl Kaya', room: 'A', branch: null,
    students: [{ name: 'Çağla Öz', class_branch: '12-A' }] };
  assert.ok(matches(item, 'ingilizce ışıl') && matches(item, '12-a çağla') && matches(item, ''));
  assert.ok(!matches(item, 'ingilizce ahmet'));
});

test('the sample program is stable, ordered and free of overlaps', () => {
  const lessons = demoLessons('kurum-1');
  assert.deepEqual(demoLessons('kurum-1'), lessons);
  assert.notDeepEqual(demoLessons('kurum-2'), lessons);
  for (const day of [0, 1, 2, 3, 4, 5]) {
    const rows = lessons.filter(row => row.day_of_week === day);
    assert.ok(rows.length >= 4);
    rows.slice(1).forEach((row, index) => assert.ok(row.start_time > rows[index].end_time));
  }
  assert.ok(lessons.every(row => row.id.startsWith('demo-') && row.day_of_week < 6));
});

const exam = (id, topics, divisor = 4) => ({ id, divisor, topics });

test('lesson totals and comparison use the divisor of each exam', () => {
  const older = exam('a', [{ topic: 'Fen · Optik', correct: 5, wrong: 3, blank: 2 }], 3);
  const newer = exam('b', [{ topic: 'Fen · Optik', correct: 6, wrong: 4, blank: 0 }, { topic: 'Türev', correct: 1, wrong: 0, blank: 1 }]);
  assert.deepEqual(splitTopic('Türev'), { lesson: NO_LESSON, name: 'Türev' });
  assert.equal(byLesson(older.topics, 3)[0].net, 4);
  const [science, other] = compareExams(newer, older);
  assert.deepEqual([science.net, science.change, other.change], [5, 1, null]);
  assert.equal(compareExams(older, undefined)[0].change, null);
});

test('weak topics add wrong and blank answers across exams', () => {
  const rows = weakTopics([
    exam('a', [{ topic: 'Fen · Optik', correct: 5, wrong: 3, blank: 2 }, { topic: 'Fen · Kuvvet', correct: 5, wrong: 0, blank: 0 }]),
    exam('b', [{ topic: 'Fen · optik', correct: 5, wrong: 1, blank: 0 }]),
  ]);
  assert.deepEqual(rows.map(r => [r.name, r.wrong, r.blank, r.exams]), [['Optik', 4, 2, 2]]);
});

test('missing values split the chart line', () => {
  const points = chartPoints([1, null, 3, 5], 100, 50);
  assert.equal(points[1], null);
  assert.equal(chartPath(points).match(/M/g).length, 2);
  assert.equal(chartPoints([7], 100, 50)[0].y, 25);
});
