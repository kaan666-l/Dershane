import assert from 'node:assert/strict';
import { test } from 'node:test';
import { activePayment, difference } from './cash.js';

test('the difference of the box is exact to the kuruş', () => {
  assert.equal(difference('350.10', '350.10'), 0);
  assert.equal(difference('0.30', '0.10'), -0.2);
  assert.equal(difference('-260.00', '40'), 300);
  assert.equal(difference('1000000.05', '1000000.06'), 0.01);
});

test('only a payment that was not taken back can be taken back', () => {
  const [wrong, back, right] = [{ id: 'a', reverses_id: null }, { id: 'b', reverses_id: 'a' }, { id: 'c', reverses_id: null }];
  assert.equal(activePayment([]), null);
  assert.equal(activePayment([wrong]), wrong);
  assert.equal(activePayment([wrong, back]), null);
  assert.equal(activePayment([wrong, back, right]), right);
});
