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
