import test from 'node:test';
import assert from 'node:assert/strict';
import { dueOf, dueToday, permissionText } from './candidates.js';

const today = '2030-05-10';
const row = (next_at, state = 'new') => ({ state, next_at });

test('the day of the next task is counted in Turkish time', () => {
  assert.equal(dueOf(row('2030-05-09T20:59:00Z'), today), 'Gecikti');
  assert.equal(dueOf(row('2030-05-09T21:00:00Z'), today), 'Bugün'); // Gece yarısı.
  assert.equal(dueOf(row('2030-05-10T21:00:00Z'), today), 'İleri tarihli');
  assert.equal(dueOf(row(null), today), 'Planlanmadı');
  for (const state of ['won', 'lost']) assert.equal(dueOf(row('2030-05-01T09:00:00Z', state), today), '');
});

test('tasks of today and late ones come first, the oldest at the top', () => {
  const rows = [row('2030-05-10T12:00:00Z'), row('2030-05-12T09:00:00Z'), row(null), row('2030-05-02T09:00:00Z'), row('2030-05-10T07:00:00Z')];
  assert.deepEqual(dueToday(rows, today).map(({ next_at }) => next_at), ['2030-05-02T09:00:00Z', '2030-05-10T07:00:00Z', '2030-05-10T12:00:00Z']);
});

test('permission is never shown as given when it was not', () => {
  assert.equal(permissionText({ call: false, message: false, email: false }), 'izin yok');
  assert.equal(permissionText({ call: true, message: false, email: true }), 'arama, e-posta için izin var');
});
