import test from 'node:test';
import assert from 'node:assert/strict';
import { choices, standingOf } from './terms.js';

test('the list tells why an account is closed', () => {
  assert.equal(standingOf({ is_active: true, standing: null }), 'Aktif');
  assert.equal(standingOf({ is_active: false, standing: 'graduated' }), 'Mezun');
  assert.equal(standingOf({ is_active: false, standing: 'paused' }), 'Dondurdu');
  assert.equal(standingOf({ is_active: false, standing: null }), 'Pasif'); // Bu bilgi tutulmadan önce kapatılmış hesap.
});

test('chosen students stay in the list, erased ones are never offered', () => {
  const student = (id, name, grade, standing = 'Aktif', erased = false) => ({ id, name, grade, standing, erased, number: id + '00' });
  const rows = [student('1', 'İrem Işık', '11-A'), student('2', 'Ali Can', '11-B'), student('3', 'Ece Ay', '11-A', 'Dondurdu'), student('4', 'Can Su', '11-A', 'Aktif', true)];
  const ids = filter => choices(rows, { state: 'Aktif', grade: '', search: '', chosen: [], ...filter }).map(({ id }) => id);
  assert.deepEqual(ids({}), ['1', '2']);
  assert.deepEqual(ids({ grade: '11-A' }), ['1']);
  assert.deepEqual(ids({ state: 'Dondurdu' }), ['3']);
  assert.deepEqual(ids({ search: 'irem ışık' }), ['1']);
  assert.deepEqual(ids({ search: '200' }), ['2']);
  assert.deepEqual(ids({ grade: '11-A', chosen: ['2', '4'] }), ['1', '2']);
});
