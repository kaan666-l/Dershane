import test from 'node:test';
import assert from 'node:assert/strict';
import { paperName, pdfProblem } from './papers.js';

test('a file is checked before it is sent', () => {
  const pdf = { name: 'Diploma.PDF', type: 'application/pdf', size: 1000 };
  assert.equal(pdfProblem(pdf), '');
  assert.match(pdfProblem({ ...pdf, name: 'diploma.jpg' }), /PDF/);
  assert.match(pdfProblem({ ...pdf, type: 'image/png' }), /PDF/);
  assert.match(pdfProblem({ ...pdf, size: 0 }), /boş/);
  assert.match(pdfProblem({ ...pdf, size: 10 * 1024 * 1024 + 1 }), /10 MB/);
});

test('the term is written only when the paper has one', () => {
  assert.equal(paperName({ title: 'Kayıt formu', term: '2026-2027' }), 'Kayıt formu · 2026-2027');
  assert.equal(paperName({ title: 'Öğrenim belgesi', term: '' }), 'Öğrenim belgesi');
});
