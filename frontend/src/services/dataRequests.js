import { formatDay } from './calendarLayout.js';

// Kanunun tanıdığı haklardan ekranda karşılığı olanlar.
export const kinds = {
  access: ['Hangi bilgilerim tutuluyor?', 'Bilgi ve veri kopyası'], correct: ['Yanlış bir bilgim düzeltilsin', 'Düzeltme'],
  erase: ['Verilerim silinsin', 'Silme'], object: ['Bir kullanıma itiraz ediyorum', 'İtiraz'],
};
export const results = { open: ['Yanıt bekliyor', 'warn'], answered: ['Yanıtlandı', 'good'], refused: ['Kabul edilmedi', 'bad'] };

export function deadline(due, today) {
  const days = Math.round((Date.parse(due) - Date.parse(today)) / 864e5);
  const left = days < 0 ? `${-days} gün geçti` : days === 0 ? 'son gün bugün' : `${days} gün kaldı`;
  return { text: `Son yanıt günü ${formatDay(due)}, ${left}`, tone: days < 0 ? 'bad' : days <= 7 ? 'warn' : 'plain' };
}
