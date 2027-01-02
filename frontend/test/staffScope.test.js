import assert from 'node:assert/strict';
import test from 'node:test';
import { chosenClasses, classChoices, scopePayload } from '../src/services/staffScope.js';

const options = {
  rooms: [{ id: 'r1', name: '12-A' }, { id: 'r2', name: 'Laboratuvar' }],
  students: [
    { id: 's1', class_branch: '12-A', classroom_id: null }, { id: 's2', class_branch: '9-B', classroom_id: 'r2' },
    { id: 's3', class_branch: null, classroom_id: 'r1' }, { id: 's4', class_branch: '10-C', classroom_id: null },
  ],
};
const empty = { everyone: false, classroom_ids: [], class_branches: [], student_ids: [] };

test('aynı adlı derslik ve sınıf etiketi tek seçenektir', () => {
  assert.deepEqual(classChoices(options, empty).map(({ name, count }) => [name, count]),
    [['9-B', 1], ['10-C', 1], ['12-A', 2], ['Laboratuvar', 1]]);
});

test('öğrencisi kalmamış seçili sınıf listede ve kayıtta korunur', () => {
  const scope = { ...empty, class_branches: ['Mezun', '12-A'], classroom_ids: ['r2'] };
  const choices = classChoices(options, scope);
  const classes = chosenClasses(choices, scope);
  assert.deepEqual(scopePayload(choices, { everyone: false, classes, students: ['s4'] }),
    { everyone: false, student_ids: ['s4'], classroom_ids: ['r1', 'r2'], class_branches: ['Mezun'] });
});

test('bütün kurum seçilince ayrı seçim gönderilmez', () => {
  assert.deepEqual(scopePayload(classChoices(options, empty), { everyone: true, classes: ['r1'], students: ['s1'] }), { everyone: true });
});
