import test from 'node:test';
import assert from 'node:assert/strict';
import { changeOf, daysOf, roomsOf, spanOf, stateOf, weekName, whyTeacher } from './lessonWeek.js';

const hour = {
  day: '2027-01-11', start_datetime: '2027-01-11T09:00:00+03:00', end_datetime: '2027-01-11T09:40:00+03:00', classroom_id: 'b', classroom: '11-B',
  teacher_id: 't', teacher: 'Ada', usual_teacher: 'Ada', usual_start: '2027-01-11T09:00:00+03:00', state: 'usual', blocked: null,
};

test('a week has seven days, filtered by class, with the closed days named', () => {
  const week = { first: '2027-01-11', hours: [hour, { ...hour, classroom_id: 'a', classroom: '11-A' }], notes: [{ day: '2027-01-12', text: 'Kurum tatili · Gezi' }] };
  const days = daysOf(week, 'a');
  assert.deepEqual(days.map(entry => entry.hours.length), [1, 0, 0, 0, 0, 0, 0]);
  assert.deepEqual(days[1].notes, ['Kurum tatili · Gezi']);
  assert.equal(daysOf(week)[0].hours.length, 2);
  assert.deepEqual(roomsOf(week.hours), [['a', '11-A'], ['b', '11-B']]);
  assert.equal(weekName('2027-01-11'), '11 Ocak – 17 Ocak 2027');
  assert.equal(spanOf(hour), '09:00 – 09:40');
});

test('only what differs from the timetable is marked', () => {
  assert.equal(stateOf(hour), null);
  assert.deepEqual(stateOf({ ...hour, blocked: 'Öğretmen izinli.' }), ['warn', 'Öğretmen izinli', '']);
  assert.deepEqual(stateOf({ ...hour, state: 'teacher', teacher: 'Can' }), ['accent', 'Öğretmen değişti', 'Ada yerine']);
  assert.deepEqual(stateOf({ ...hour, state: 'teacher', teacher: 'Can', usual_teacher: null, usual_start: null }), ['accent', 'Öğretmen değişti', '']);
  assert.deepEqual(stateOf({ ...hour, state: 'moved', usual_start: '2027-01-04T10:00:00+03:00' }), ['accent', 'Yeni saat', 'asıl saati 4 Ocak Pazartesi 10:00']);
  assert.equal(stateOf({ ...hour, state: 'cancelled', blocked: 'Öğretmen izinli.' })[1], 'Yapılmayacak');
  assert.equal(stateOf({ ...hour, state: 'left' })[1], 'Başka saate alındı');
});

test('an unfinished choice is explained, a finished one becomes the request', () => {
  assert.deepEqual(changeOf({ way: 'cancel' }, hour), { action: 'cancel' });
  assert.match(changeOf({ way: 'teacher' }, hour), /öğretmeni seçin/);
  assert.deepEqual(changeOf({ way: 'teacher', substitute: 'x' }, hour), { action: 'change', teacher_id: 'x' });
  assert.match(changeOf({ way: 'time' }, hour), /Önerilen/);
  assert.match(changeOf({ way: 'time', slot: 'other', day: '2027-01-12' }, hour), /günü ve saati/);
  assert.deepEqual(changeOf({ way: 'time', slot: 'other', day: '2027-01-12', time: '10:00', teacher: 't' }, hour),
    { action: 'change', start_datetime: '2027-01-12T10:00:00+03:00' });
  assert.deepEqual(changeOf({ way: 'time', slot: '2027-01-12T11:00:00+03:00', teacher: 'x' }, hour),
    { action: 'change', start_datetime: '2027-01-12T11:00:00+03:00', teacher_id: 'x' });
});

test('a suggestion says why', () => {
  assert.equal(whyTeacher({ same_subject: true, knows_class: true, hours: 2, branch: 'Fizik' }), 'aynı ders · bu sınıfın öğretmeni · o gün 2 dersi var');
  assert.equal(whyTeacher({ branch: 'Tarih', hours: 0 }), 'branşı Tarih · o gün başka dersi yok');
});
