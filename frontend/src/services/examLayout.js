// Örnek dosyadan farklı sonuç listeleri. Sütunlar bir kez anlatılır, aynı başlıklı sonraki dosyalar kendiliğinden okunur.
export const fields = { student: 'Öğrenci adı soyadı', number: 'Öğrenci numarası', lesson: 'Ders', topic: 'Konu', correct: 'Doğru', wrong: 'Yanlış', blank: 'Boş', total: 'Soru sayısı' };
export const shapes = [['lessons', 'Her satır bir öğrenci, dersler yan yana'], ['topics', 'Her satır bir konu']];

// Excel'deki sütun harfi: 0 → A, 26 → AA.
export function letter(index) {
  let text = '';
  for (let left = index + 1; left > 0; left = Math.floor((left - 1) / 26)) text = String.fromCharCode(65 + (left - 1) % 26) + text;
  return text;
}

export const columnName = (titles, index) => `${letter(index)} · ${titles[index] || 'başlıksız'}`;

const text = value => value == null ? '' : String(value);
const place = value => value === '' ? null : Number(value);
export const emptyLesson = { name: '', correct: '', wrong: '', blank: '', net: '', questions: '' };

// Sunucunun başlıklardan tahmin ettiği sütunlar. Eksik kalanı kullanıcı tamamlar.
export function draftOf({ guess, name }) {
  const draft = Object.fromEntries(Object.keys(fields).map(key => [key, text(guess[key])]));
  return { ...draft, name: name || '', shape: guess.topic == null ? 'lessons' : 'topics',
    lessons: guess.lessons.map(lesson => ({ name: lesson.name, correct: text(lesson.correct), wrong: text(lesson.wrong), blank: text(lesson.blank), net: text(lesson.net), questions: text(lesson.questions) })) };
}

// Kaydedilecek düzen ya da kullanıcının düzeltmesi gereken ilk eksik.
export function planOf(draft, { line, above }) {
  const problem = message => ({ problem: message });
  if (draft.student === '') return problem('Öğrenci adının bulunduğu sütunu seçin.');
  const plan = { line, above, student: place(draft.student), number: place(draft.number) };
  const used = [plan.student, plan.number];
  if (draft.shape === 'topics') {
    for (const key of ['lesson', 'topic', 'correct', 'wrong']) if (draft[key] === '') return problem(`${fields[key]} sütununu seçin.`);
    if (draft.total === '' && draft.blank === '') return problem('Soru sayısı veya boş sütunundan en az birini seçin.');
    for (const key of ['lesson', 'topic', 'correct', 'wrong', 'blank', 'total']) used.push(plan[key] = place(draft[key]));
  } else {
    if (!draft.lessons.length) return problem('En az bir ders ekleyin.');
    plan.lessons = [];
    for (const lesson of draft.lessons) {
      const name = lesson.name.trim();
      if (name.length < 2) return problem('Her dersin adını yazın.');
      if (lesson.correct === '' || lesson.wrong === '') return problem(`${name} için doğru ve yanlış sütunlarını seçin.`);
      const questions = Number(lesson.questions);
      if (lesson.blank === '' && !(Number.isInteger(questions) && questions >= 1 && questions <= 500)) return problem(`${name} için boş sütununu seçin veya soru sayısını yazın.`);
      const row = { name, correct: place(lesson.correct), wrong: place(lesson.wrong), blank: place(lesson.blank), net: place(lesson.net), questions: lesson.blank === '' ? questions : null };
      used.push(row.correct, row.wrong, row.blank, row.net);
      plan.lessons.push(row);
    }
    if (new Set(plan.lessons.map(lesson => lesson.name.toLocaleLowerCase('tr'))).size < plan.lessons.length) return problem('Aynı ders iki kez yazılmış. Birini kaldırın.');
  }
  const places = used.filter(value => value !== null);
  if (new Set(places).size < places.length) return problem('Aynı sütun iki ayrı bilgi için seçilmiş. Birini değiştirin.');
  if (draft.name.trim().length < 2) return problem('Bu düzene bir ad verin. Örneğin yayınevinin adını yazın.');
  return { plan };
}
