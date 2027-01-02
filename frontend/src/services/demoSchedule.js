/*
 * Gerçek program boşken gösterilebilen örnek dersler. Hiçbir zaman sunucuya gönderilmez ve sayımlara katılmaz.
 * Dağılım kurumun kimliğinden üretilir. Rastgele görünür ama her açılışta ve her cihazda aynı kalır.
 */
import { toTime } from './calendarLayout.js';

export const DEMO_NAME = '12-A • Örnek program';
const FIRST = 9 * 60;
const LESSON = 40;
const BREAK = 10;
const LUNCH_AFTER = 4;
const LUNCH = 50;
const subjects = ['Matematik', 'Matematik', 'Geometri', 'Türk Dili ve Edebiyatı', 'Fizik', 'Kimya', 'Biyoloji',
  'Tarih', 'Coğrafya', 'Felsefe', 'İngilizce', 'Paragraf Çalışması', 'Problem Çözümü'];

function generator(text) {
  let state = 2166136261;
  for (const letter of text) state = Math.imul(state ^ letter.codePointAt(0), 16777619);
  return () => {
    state = state + 0x6d2b79f5 | 0;
    let value = Math.imul(state ^ state >>> 15, 1 | state);
    value = value + Math.imul(value ^ value >>> 7, 61 | value) ^ value;
    return ((value ^ value >>> 14) >>> 0) / 4294967296;
  };
}

export function demoLessons(seed) {
  const random = generator(seed);
  return [0, 1, 2, 3, 4, 5].flatMap(day => {
    const pool = [...subjects];
    for (let index = pool.length - 1; index > 0; index -= 1) {
      const other = Math.floor(random() * (index + 1));
      [pool[index], pool[other]] = [pool[other], pool[index]];
    }
    const count = day === 5 ? 4 : 6 + Math.floor(random() * 2);
    return pool.slice(0, count).map((subject, index) => {
      const start = FIRST + index * (LESSON + BREAK) + (index >= LUNCH_AFTER ? LUNCH - BREAK : 0);
      return { id: `demo-${day}-${index}`, day_of_week: day, subject, classroom: '12-A', teacher: 'Örnek öğretmen',
        start_time: toTime(start), end_time: toTime(start + LESSON) };
    });
  });
}
