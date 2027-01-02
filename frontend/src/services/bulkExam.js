import { byLesson } from './examAnalysis.js';

// Toplu denemede her sonuç bir öğrenciye bağlanır ya da atlanır. Seçilmeyen sonuç boş metindir ve kaydı engeller.
export const SKIP = 'skip';

export const firstChoices = entries => Object.fromEntries(entries.map(entry =>
  [entry.key, entry.status === 'matched' ? entry.candidates[0].id : '']));

export function checkChoices(entries, choices) {
  const owners = new Map();
  let unset = 0;
  for (const { key } of entries) {
    const student = choices[key];
    if (!student) unset++;
    else if (student !== SKIP) owners.set(student, [...(owners.get(student) || []), key]);
  }
  const repeated = new Set([...owners.values()].filter(keys => keys.length > 1).flat());
  return { unset, repeated, selected: owners.size, ready: !unset && !repeated.size && owners.size > 0 };
}

export const toPayload = (entries, choices) => entries.map(({ key }) => ({ key, student_id: choices[key] === SKIP ? null : choices[key] }));

// Kaydetmeden önceki sayı ve net kontrolü. Yalnız kaydedilecek sonuçlar sayılır.
export function reviewResults(entries, choices, divisor, students) {
  const lessons = new Map();
  const chosen = new Set();
  for (const { key, name, topics } of entries) {
    if (!choices[key] || choices[key] === SKIP) continue;
    chosen.add(choices[key]);
    for (const row of byLesson(topics, divisor)) {
      const rows = lessons.get(row.key)?.rows || [];
      lessons.set(row.key, { lesson: row.lesson, rows: [...rows, { name, questions: row.questions, net: row.net }] });
    }
  }
  const classes = new Set(students.filter(student => chosen.has(student.id) && student.grade).map(student => student.grade));
  return {
    lessons: [...lessons.values()].map(({ lesson, rows }) => {
      const often = count => rows.filter(row => row.questions === count).length;
      const questions = rows.map(row => row.questions).reduce((best, count) => often(count) > often(best) || (often(count) === often(best) && count > best) ? count : best);
      const nets = rows.map(row => row.net);
      return { lesson, questions, students: rows.length, average: nets.reduce((sum, net) => sum + net, 0) / nets.length, lowest: Math.min(...nets), highest: Math.max(...nets),
        odd: rows.filter(row => row.questions !== questions).map(({ name, questions: count }) => ({ name, questions: count })) };
    }),
    absent: students.filter(student => student.status === 'Aktif' && classes.has(student.grade) && !chosen.has(student.id)).map(student => student.name),
  };
}
