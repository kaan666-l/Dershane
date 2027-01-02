// Kayıtlı denemelerden hesaplanan özetler. Konular "Ders · Konu" biçiminde saklanır, eski kayıtlarda ders olmayabilir.
export const NO_LESSON = 'Ders belirtilmedi';

export function splitTopic(text) {
  const place = text.indexOf(' · ');
  return place > 0 ? { lesson: text.slice(0, place), name: text.slice(place + 3) } : { lesson: NO_LESSON, name: text };
}

export const netOf = (row, divisor) => row.correct - row.wrong / divisor;

function group(topics, divisor, keyOf) {
  const groups = new Map();
  for (const topic of topics) {
    const { key, ...labels } = keyOf(topic);
    const total = groups.get(key) || { key, ...labels, correct: 0, wrong: 0, blank: 0, topics: [] };
    for (const field of ['correct', 'wrong', 'blank']) total[field] += topic[field];
    total.topics.push(topic);
    total.net = netOf(total, divisor);
    total.questions = total.correct + total.wrong + total.blank;
    groups.set(key, total);
  }
  return [...groups.values()];
}

export const byLesson = (topics, divisor) => group(topics, divisor, topic => {
  const { lesson } = splitTopic(topic.topic);
  return { key: lesson.toLocaleLowerCase('tr'), lesson };
});

// Tarihe göre eskiden yeniye. Sunucu yeniden eskiye gönderir, aynı gündeki sıra korunur.
export const chronological = exams => [...exams].reverse();

// Seçilen denemeyi bir önceki denemeyle ders ders karşılaştırır.
export function compareExams(exam, previous) {
  const old = new Map(previous ? byLesson(previous.topics, previous.divisor).map(row => [row.key, row]) : []);
  return byLesson(exam.topics, exam.divisor).map(row => {
    const before = old.get(row.key);
    return { ...row, change: before ? row.net - before.net : null, before: before?.net ?? null };
  });
}

// Tüm denemelerdeki yanlış ve boşları konu bazında toplar, en çok kayıp yaşanan konu başta gelir.
export function weakTopics(exams) {
  const topics = exams.flatMap(exam => exam.topics.map(topic => ({ ...topic, exam: exam.id })));
  return group(topics, 4, topic => ({ key: topic.topic.toLocaleLowerCase('tr'), ...splitTopic(topic.topic) }))
    .map(({ key, lesson, name, wrong, blank, questions, topics: rows }) => ({ key, lesson, name, wrong, blank, questions,
      lost: wrong + blank, exams: new Set(rows.map(row => row.exam)).size }))
    .filter(row => row.lost > 0)
    .sort((a, b) => b.lost - a.lost || b.lost / b.questions - a.lost / a.questions || a.name.localeCompare(b.name, 'tr'));
}

// Denemedeki gerçek yanlış ve boşlardan etüt önerisi. before, aynı konunun önceki denemedeki kaybıdır, konu orada yoksa null olur.
export function studySuggestions(exam, previous, limit = 5) {
  const old = new Map(weakTopics(previous ? [previous] : []).map(row => [row.key, row.lost]));
  const asked = new Set(previous?.topics.map(topic => topic.topic.toLocaleLowerCase('tr')));
  return weakTopics([exam]).slice(0, limit).map(row => ({
    ...row,
    before: asked.has(row.key) ? old.get(row.key) || 0 : null,
    advice: row.wrong >= row.blank ? 'Yanlışlar ağırlıkta. Öğretmenle soru çözün.' : 'Boşlar ağırlıkta. Önce konu anlatımı isteyin.',
    subject: (row.lesson === NO_LESSON ? row.name : `${row.lesson} · ${row.name}`).slice(0, 200),
  }));
}

// Çizgi grafiğin noktaları. Tek değer ortada durur, eksik değer çizgiyi böler.
export function chartPoints(values, width, height, pad = 6) {
  const known = values.filter(value => value != null);
  const low = Math.min(...known);
  const span = Math.max(...known) - low;
  return values.map((value, index) => value == null ? null : {
    x: values.length < 2 ? width / 2 : pad + index * (width - 2 * pad) / (values.length - 1),
    y: span ? height - pad - (value - low) / span * (height - 2 * pad) : height / 2,
    value,
  });
}

export function chartPath(points) {
  return points.map((point, index) => point && `${points[index - 1] ? 'L' : 'M'}${point.x.toFixed(1)} ${point.y.toFixed(1)}`)
    .filter(Boolean).join(' ');
}
