import test from 'node:test';
import assert from 'node:assert/strict';
import { SKIP, checkChoices, firstChoices, toPayload } from './bulkExam.js';
import { studySuggestions } from './examAnalysis.js';
import { groupByStudent, searchGroups } from './financeGroups.js';

const item = (id, due_date, amount, extra = {}) => ({ id, installment_number: 1, due_date, amount, status: 'UNPAID', due_soon: false, ...extra });

test('installments are grouped by student with overdue ones first', () => {
  const students = [{ id: 'a', name: 'Çağla Öz', grade: '12-A' }, { id: 'b', name: 'Işıl Kaya', grade: '11-B' }];
  const contracts = [
    { id: 1, student_id: 'a', installments: [item(1, '2030-02-01', '0.10'), item(2, '2030-01-12', '0.20', { due_soon: true })] },
    { id: 2, student_id: 'b', installments: [item(3, '2030-01-09', '50.00'), item(4, '2029-12-01', '10.00', { status: 'PAID' })] },
    { id: 3, student_id: 'b', installments: [item(5, '2030-01-05', '25.50')] },
  ];
  const [first, second] = groupByStudent(contracts, students, '2030-01-10');
  assert.deepEqual([first.id, first.contracts.length, first.remaining, first.overdueTotal], ['b', 2, 75.5, 75.5]);
  assert.deepEqual(first.overdue.map(row => row.id), [5, 3]);
  assert.deepEqual(first.paid.map(row => row.id), [4]);
  assert.deepEqual([second.soon[0].id, second.later[0].id, second.remaining, second.next.id], [2, 1, 0.3, 2]);
  // Bugün son günü olan taksit gecikmiş sayılmaz.
  assert.equal(groupByStudent([{ id: 1, student_id: 'x', installments: [item(1, '2030-01-10', '1')] }], [], '2030-01-10')[0].overdue.length, 0);
  assert.deepEqual(searchGroups([first, second], 'ışıl 11').map(group => group.id), ['b']);
  assert.equal(searchGroups([first, second], '').length, 2);
});

test('bulk results need a decision for every row and one result per student', () => {
  const entries = [{ key: 0, status: 'matched', candidates: [{ id: 'a' }] }, { key: 1, status: 'ambiguous', candidates: [{ id: 'b' }, { id: 'c' }] },
    { key: 2, status: 'missing', candidates: [] }];
  const start = firstChoices(entries);
  assert.deepEqual(start, { 0: 'a', 1: '', 2: '' });
  assert.deepEqual([checkChoices(entries, start).unset, checkChoices(entries, start).ready], [2, false]);
  const twice = checkChoices(entries, { 0: 'a', 1: 'b', 2: 'a' });
  assert.deepEqual([[...twice.repeated], twice.ready], [[0, 2], false]);
  const done = { 0: 'a', 1: 'b', 2: SKIP };
  assert.ok(checkChoices(entries, done).ready);
  assert.ok(!checkChoices(entries, { 0: SKIP, 1: SKIP, 2: SKIP }).ready);
  assert.deepEqual(toPayload(entries, done).map(row => row.student_id), ['a', 'b', null]);
});

test('study suggestions come from real wrong and blank answers', () => {
  const topic = (name, correct, wrong, blank) => ({ topic: name, correct, wrong, blank });
  const exam = { id: 2, topics: [topic('Fizik · Optik', 2, 5, 1), topic('Kimya · Mol', 1, 0, 3), topic('Türev', 9, 1, 0), topic('Fizik · Isı', 5, 0, 0)] };
  const previous = { id: 1, topics: [topic('Fizik · optik', 6, 1, 1), topic('Türev', 10, 0, 0)] };
  const rows = studySuggestions(exam, previous);
  assert.deepEqual(rows.map(row => [row.name, row.before]), [['Optik', 2], ['Mol', null], ['Türev', 0]]);
  assert.deepEqual(rows.map(row => row.subject), ['Fizik · Optik', 'Kimya · Mol', 'Türev']);
  assert.match(rows[0].advice, /^Yanlışlar/);
  assert.match(rows[1].advice, /^Boşlar/);
  assert.equal(studySuggestions(exam, undefined)[0].before, null);
  assert.deepEqual(studySuggestions({ id: 3, topics: [topic('Fizik · Isı', 5, 0, 0)] }, previous), []);
});
