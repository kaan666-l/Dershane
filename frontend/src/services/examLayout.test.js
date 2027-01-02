import assert from 'node:assert/strict';
import { test } from 'node:test';
import { columnName, draftOf, emptyLesson, letter, planOf } from './examLayout.js';

const where = { line: 2, above: true };
const wide = draftOf({ name: null, guess: { line: 2, above: true, student: 1, number: 0, lessons: [{ name: 'Türkçe', correct: 2, wrong: 3, blank: 4 }, { name: 'Matematik', correct: 6, wrong: 7, net: 8 }] } });

test('Sütun harfleri Excel ile aynıdır', () => {
  assert.deepEqual([0, 25, 26, 51, 52, 119].map(letter), ['A', 'Z', 'AA', 'AZ', 'BA', 'DP']);
  assert.equal(columnName(['Ad', ''], 1), 'B · başlıksız');
});

test('Yan yana derslerde eksik bilgi sırayla istenir', () => {
  assert.equal(wide.shape, 'lessons');
  assert.match(planOf(wide, where).problem, /^Matematik için boş sütununu/);
  const counted = { ...wide, lessons: [wide.lessons[0], { ...wide.lessons[1], questions: '40' }] };
  assert.match(planOf(counted, where).problem, /ad verin/);
  const { plan } = planOf({ ...counted, name: 'Yayın A' }, where);
  assert.deepEqual(plan, { line: 2, above: true, student: 1, number: 0, lessons: [
    { name: 'Türkçe', correct: 2, wrong: 3, blank: 4, net: null, questions: null }, { name: 'Matematik', correct: 6, wrong: 7, blank: null, net: 8, questions: 40 }] });
  for (const [change, expected] of [[{ student: '' }, /Öğrenci adı/], [{ student: '2' }, /Aynı sütun/], [{ lessons: [] }, /En az bir ders/],
    [{ lessons: [wide.lessons[0], { ...wide.lessons[0], name: 'TÜRKÇE' }] }, /Aynı ders/], [{ lessons: [emptyLesson] }, /dersin adını/]])
    assert.match(planOf({ ...counted, name: 'Yayın A', ...change }, where).problem, expected);
});

test('Her satırı bir konu olan listede boş veya soru sayısı gerekir', () => {
  const rows = draftOf({ name: 'Yayın B', guess: { line: 0, above: false, student: 0, lesson: 1, topic: 2, correct: 3, wrong: 4, lessons: [] } });
  assert.equal(rows.shape, 'topics');
  assert.match(planOf(rows, { line: 0, above: false }).problem, /Soru sayısı veya boş/);
  const { plan } = planOf({ ...rows, blank: '5' }, { line: 0, above: false });
  assert.deepEqual(plan, { line: 0, above: false, student: 0, number: null, lesson: 1, topic: 2, correct: 3, wrong: 4, blank: 5, total: null });
});
