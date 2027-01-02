import assert from 'node:assert/strict';
import { test } from 'node:test';
import { changedRules, institutionKinds, readyLists, waitingSteps } from './enrolment.js';

test('hazır listedeki her işlemin dayanağı var ve sunucunun sınırlarına sığıyor', () => {
  for (const [kind, lists] of Object.entries(readyLists)) {
    assert.ok(institutionKinds[kind]);
    for (const steps of [lists.join, lists.leave]) {
      assert.ok(steps.length && steps.length <= 30);
      assert.ok(steps.some(({ official }) => official));
      for (const { title, source } of steps) assert.ok(title.length <= 200 && /Yönetmelik \d+\/\d+$/.test(source) && source.length <= 200, title);
    }
  }
});

test('yalnız bekleyen işlem sayılır', () => {
  assert.equal(waitingSteps({ steps: [{ state: 'waiting' }, { state: 'done' }, { state: 'skipped' }] }), 1);
});

test('liste değişince sorumlunun incelemesi düşer', () => {
  const rules = { kind: 'course', join: [], leave: [], reviewed_by: 'Ayşe Demir', reviewed_on: '2026-09-01' };
  assert.deepEqual(changedRules(rules, { kind: 'school' }), { kind: 'school', join: [], leave: [], reviewed_by: '', reviewed_on: null });
});
