import assert from 'node:assert/strict';
import { test } from 'node:test';
import { SKIP, reviewResults } from './bulkExam.js';

const topic = (name, correct, wrong, blank) => ({ topic: name, correct, wrong, blank });
const entries = [
  { key: 0, name: 'Ali', topics: [topic('Türkçe · Paragraf', 10, 4, 6), topic('Türkçe · Yazım', 15, 0, 5)] },
  { key: 1, name: 'Ece', topics: [topic('Türkçe · Paragraf', 30, 0, 10)] },
  { key: 2, name: 'Can', topics: [topic('Türkçe · Paragraf', 20, 8, 2), topic('Fen · Optik', 2, 0, 0)] },
  { key: 3, name: 'Atlanan', topics: [topic('Türkçe · Paragraf', 1, 1, 1)] },
];
const students = [['a', '12-A'], ['b', '12-A'], ['c', '12-B'], ['d', '12-B'], ['e', '11-A'], ['f', '12-B', 'Pasif']]
  .map(([id, grade, status = 'Aktif']) => ({ id, name: id.toUpperCase(), grade, status }));

test('Kontrol yalnız kaydedilecek sonuçları sayar ve farklı soru sayısını gösterir', () => {
  const { lessons, absent } = reviewResults(entries, { 0: 'a', 1: 'b', 2: 'c', 3: SKIP }, 4, students);
  const [turkish, science] = lessons;
  assert.deepEqual([turkish.lesson, turkish.questions, turkish.students, turkish.lowest, turkish.highest], ['Türkçe', 40, 3, 18, 30]);
  assert.equal(turkish.average, (24 + 30 + 18) / 3);
  assert.deepEqual(turkish.odd, [{ name: 'Can', questions: 30 }]);
  assert.deepEqual([science.students, science.questions, science.odd.length], [1, 2, 0]);
  assert.deepEqual(absent, ['D']);
});

test('Seçim yapılmadan kontrol boştur', () => {
  assert.deepEqual(reviewResults(entries, {}, 4, students), { lessons: [], absent: [] });
});
