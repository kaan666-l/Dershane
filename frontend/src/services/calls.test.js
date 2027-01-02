import assert from 'node:assert/strict';
import test from 'node:test';
import { dueOf, firstPlan, resultOf } from './calls.js';

const today = '2027-01-31';

test('a call is late only after its day', () => {
  assert.deepEqual(['2027-01-30', '2027-01-31', '2027-02-01'].map(due_on => dueOf({ due_on }, today)), ['Gecikti', 'Bugün', 'İleri tarihli']);
});

test('a parent who was not reached is called again the next day', () => {
  assert.deepEqual(firstPlan('missed', today), { again: true, day: '2027-02-01' });
  assert.deepEqual(firstPlan('reached', today), { again: false, day: '' });
});

test('a result needs its words, and a next call needs a day that has not passed', () => {
  const form = { result: 'reached', text: ' Yarın gelecek ', again: false, day: '' };
  assert.deepEqual(resultOf(form, today), { body: { result: 'reached', text: 'Yarın gelecek', next_on: null } });
  assert.deepEqual(resultOf({ ...form, result: 'missed', text: '', again: true, day: '2027-02-01' }, today), { body: { result: 'missed', text: null, next_on: '2027-02-01' } });
  for (const wrong of [{ result: '' }, { text: ' ' }, { result: 'missed', text: '' }, { again: true, day: '' }, { again: true, day: '2027-01-30' }, { result: 'missed', text: 'a', again: true, day: today }])
    assert.ok(resultOf({ ...form, ...wrong }, today).error, JSON.stringify(wrong));
});
