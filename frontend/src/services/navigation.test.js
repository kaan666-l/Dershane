import test from 'node:test';
import assert from 'node:assert/strict';
import { findResults, isSearchShortcut, linksFor, searchKey } from './navigation.js';

const ids = groups => groups.flatMap(group => group.items.map(item => item.id));
const people = names => ({ title: 'Öğrenciler', items: names.map((label, index) => ({ id: 's' + index, label, hint: '12-A' })) });

test('each role gets only its permitted links', () => {
  const expected = {
    MUDUR: ['dashboard', 'students', 'candidates', 'studies', 'exams', 'studyAttendance', 'calls', 'notes', 'homeworks', 'staff', 'weekly', 'finances', 'notifications', 'settings'],
    OGRETMEN: ['dashboard', 'students', 'weekly', 'studies', 'studyAttendance', 'homeworks', 'exams', 'notes', 'notifications'],
    REHBERLIKCI: ['dashboard', 'students', 'calls', 'exams', 'notifications'],
    OGRENCI_KOCU: ['dashboard', 'students', 'studies', 'studyAttendance', 'calls', 'exams', 'notifications'],
    OGRENCI: ['home', 'weekly', 'studies', 'attendance', 'homeworks', 'exams', 'notifications'],
    VELI: ['home', 'weekly', 'studies', 'attendance', 'homeworks', 'exams', 'notes', 'finance', 'notifications'],
  };
  for (const [role, keys] of Object.entries(expected)) assert.deepEqual(linksFor(role).map(([key]) => key), keys, role);
});

test('search ignores case, spacing, word order and Turkish marks', () => {
  const groups = [people(['Işıl Çağlar Öztürk', 'İbrahim Şen'])];
  for (const query of ['isil', 'IŞIL', '  ozturk   ISIL ', 'çağlar 12-a', 'Is\u0327\u0131l']) assert.deepEqual(ids(findResults(groups, query)), ['s0'], query);
  for (const query of ['ibrahim', 'İBRAHİM', 'IBRAHIM sen']) assert.deepEqual(ids(findResults(groups, query)), ['s1'], query);
  assert.deepEqual(findResults(groups, 'isil sen'), []);
  assert.deepEqual(findResults(groups, '   '), []);
});

test('pages are never cut and long groups can be opened in full', () => {
  const pages = { title: 'Sayfalar', always: true, items: Array.from({ length: 9 }, (_, i) => ({ id: 'p' + i, label: 'Ali sayfası' })) };
  const groups = [people(Array(8).fill('Ali Kaya')), pages];
  assert.equal(ids(findResults(groups, '')).length, 9);
  const [students, found] = findResults(groups, 'ali');
  assert.equal(found.items.length, 9);
  assert.equal(students.total, 8);
  assert.deepEqual(students.items.map(item => item.id), ['s0', 's1', 's2', 's3', 's4', 's5', 'more-Öğrenciler']);
  assert.equal(students.items.at(-1).next, 's6');
  assert.equal(findResults(groups, 'ali', ['Öğrenciler'])[0].items.length, 8);
});

test('arrows wrap around and Enter opens the selected record', () => {
  const options = [{ id: 'a' }, { id: 'b' }, { id: 'c' }];
  const press = (key, active, extra) => searchKey({ key, ...extra }, options, active);
  assert.deepEqual([press('ArrowDown', 'a'), press('ArrowDown', 'c'), press('ArrowUp', 'a')], [{ move: 'b' }, { move: 'a' }, { move: 'c' }]);
  assert.deepEqual([press('ArrowDown', null), press('ArrowUp', null)], [{ move: 'a' }, { move: 'c' }]);
  assert.equal(press('Enter', 'b').open, options[1]);
  assert.equal(press('Enter', 'b', { repeat: true }).open, undefined);
  for (const key of ['Escape', 'Tab', 'a', 'Home']) assert.equal(press(key, 'a'), null);
  assert.equal(press('ArrowUp', 'a', { shiftKey: true }), null);
  assert.equal(searchKey({ key: 'ArrowDown' }, [], null), null);
});

test('a changed list keeps the selection and never opens another record', () => {
  const selected = { id: 'b' };
  assert.equal(searchKey({ key: 'Enter' }, [{ id: 'new' }, { id: 'a' }, selected], 'b').open, selected);
  assert.equal(searchKey({ key: 'Enter' }, [{ id: 'new' }, { id: 'a' }], 'b').open, undefined);
});

test('keys used while composing text do nothing', () => {
  for (const state of [{ isComposing: true }, { keyCode: 229 }]) {
    for (const key of ['Enter', 'ArrowDown', 'ArrowUp']) assert.equal(searchKey({ key, ...state }, [{ id: 'a' }], 'a'), null);
    assert.equal(isSearchShortcut({ key: 'k', ctrlKey: true, ...state }), false);
  }
});

test('only Ctrl+K and Command+K open the search', () => {
  assert.ok(isSearchShortcut({ key: 'k', ctrlKey: true }) && isSearchShortcut({ key: 'K', metaKey: true }));
  for (const event of [{ key: 'k' }, { key: 'k', ctrlKey: true, altKey: true }, { key: 'k', ctrlKey: true, shiftKey: true }, { key: 'j', ctrlKey: true }, { ctrlKey: true }]) {
    assert.ok(!isSearchShortcut(event));
  }
});
