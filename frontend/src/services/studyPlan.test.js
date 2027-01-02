import assert from 'node:assert/strict';
import { test } from 'node:test';
import { approvalOf, changeOf, noSuggestion } from './studyPlan.js';

const sum = (correct, wrong, blank = 0) => ({ exams: 1, questions: correct + wrong + blank, correct, wrong, blank });

test('Eksik veri başarı sayılmaz', () => {
  assert.equal(changeOf({ before: sum(2, 8), after: null, later: 0 }).label, 'Sonraki deneme bekleniyor');
  const unasked = changeOf({ before: sum(2, 8), after: null, later: 2 });
  assert.equal(unasked.tone, 'warn');
  assert.match(unasked.text, /Sonraki 2 denemede bu konudan soru yok/);
  for (const [before, after] of [[sum(2, 8), sum(4, 0)], [sum(0, 2), sum(10, 0)]]) {
    const few = changeOf({ before, after, later: 1 });
    assert.equal(few.label, 'Soru sayısı az');
    assert.equal(few.tone, 'plain');
  }
  assert.equal(changeOf({ before: null, after: sum(5, 0), later: 1 }).label, 'Karşılaştırılamıyor');
  assert.match(noSuggestion(1), /en az iki kurum denemesi/);
  assert.match(noSuggestion(3), /3 denemede/);
});

test('Değişim doğru oranından hesaplanır', () => {
  assert.deepEqual(changeOf({ before: sum(3, 7), after: sum(4, 1), later: 1 }), { tone: 'good', label: '50 puan arttı', text: 'Önce 10 soruda 3 doğru (%30). Sonra 5 soruda 4 doğru (%80).' });
  assert.equal(changeOf({ before: sum(5, 5), after: sum(2, 3, 5), later: 1 }).label, '30 puan azaldı');
  assert.equal(changeOf({ before: sum(5, 5), after: sum(5, 0, 5), later: 1 }).label, 'Değişmedi');
});

test('Ödevde açıklama ve son gün gerekir, etütte gerekmez', () => {
  const now = '2024-06-05';
  assert.deepEqual(approvalOf({ kind: 'study', note: ' ', due: '' }, 'Fizik · Optik', now), { body: { topic: 'Fizik · Optik', kind: 'study', note: '' } });
  assert.match(approvalOf({ kind: 'homework', note: '', due: now }, 'x', now).error, /ne yapılacağını/);
  assert.match(approvalOf({ kind: 'homework', note: '20 soru', due: '2024-06-04' }, 'x', now).error, /son gününü/);
  assert.deepEqual(approvalOf({ kind: 'homework', note: '20 soru', due: now }, 'x', now).body, { topic: 'x', kind: 'homework', note: '20 soru', due_on: now });
});
