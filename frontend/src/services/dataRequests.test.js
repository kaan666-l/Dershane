import assert from 'node:assert/strict';
import test from 'node:test';
import { deadline } from './dataRequests.js';

test('the last day to answer is counted in whole days', () => {
  const cases = { '2027-02-01': ['30 gün kaldı', 'plain'], '2027-01-09': ['7 gün kaldı', 'warn'], '2027-01-02': ['son gün bugün', 'warn'], '2026-12-31': ['2 gün geçti', 'bad'] };
  for (const [due, [left, tone]] of Object.entries(cases)) {
    const result = deadline(due, '2027-01-02');
    assert.ok(result.text.endsWith(left), result.text);
    assert.equal(result.tone, tone);
  }
});
