import { addDays, today, weekdays, weekStart } from './calendarLayout.js';

export const short = time => time.slice(0, 5);
export const lineName = row => `${weekdays[row.day_of_week]} ${short(row.start_time)} – ${short(row.end_time)} ${row.subject}`;
// Yeni program çoğunlukla hafta başında başlar.
export const nextMonday = (day = today()) => addDays(weekStart(day), 7);

const order = (a, b) => a.day_of_week - b.day_of_week || a.start_time.localeCompare(b.start_time) || a.classroom.localeCompare(b.classroom, 'tr');
export const sorted = rows => [...rows].sort(order);

// Aynı saatte iki yerde olan sınıf ve öğretmenler. Satırın sırası, açıklamasıyla birlikte döner.
export function clashes(rows) {
  const found = new Map();
  rows.forEach((row, index) => rows.forEach((other, place) => {
    if (place === index || row.day_of_week !== other.day_of_week || row.start_time >= other.end_time || row.end_time <= other.start_time) return;
    if (row.classroom_id === other.classroom_id) found.set(index, `Sınıfın aynı saatte ${other.subject} dersi de var`);
    else if (row.teacher_id === other.teacher_id && !found.has(index)) found.set(index, `Öğretmen aynı saatte ${other.classroom} sınıfında`);
  }));
  return found;
}

// Ön izlemede değişen dersin neyinin değiştiği.
export function difference({ before, after }) {
  const when = row => `${weekdays[row.day_of_week]} ${short(row.start_time)} – ${short(row.end_time)}`;
  return [['Ders', before.subject, after.subject], ['Sınıf', before.classroom, after.classroom], ['Öğretmen', before.teacher, after.teacher], ['Saat', when(before), when(after)]]
    .filter(([, old, now]) => old !== now).map(([label, old, now]) => `${label}: ${old} → ${now}`);
}

export const toSave = rows => rows.map(({ lesson_id, teacher_id, classroom_id, subject, day_of_week, start_time, end_time }) =>
  ({ lesson_id, teacher_id, classroom_id, subject, day_of_week, start_time, end_time }));
