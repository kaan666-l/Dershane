import { addDays } from './calendarLayout.js';

export const dues = ['Gecikti', 'Bugün', 'İleri tarihli'];
export const results = { reached: 'Görüşüldü', missed: 'Ulaşılamadı' };
export const ends = { done: 'Tamamlandı', withdrawn: 'Yoklama düzeltildi, aramaya gerek kalmadı' };
export const nobody = 'Seçilmedi';
export const relations = { anne: 'Anne', baba: 'Baba', vasi: 'Vasi', diger: 'Diğer' };

export const dueOf = (task, today) => task.due_on < today ? dues[0] : task.due_on === today ? dues[1] : dues[2];

// Ulaşılamayan veli ertesi gün yeniden aranır. Görüşülen veli için iş biter, kullanıcı isterse yeni gün verir.
export const firstPlan = (result, today) => result === 'missed' ? { again: true, day: addDays(today, 1) } : { again: false, day: '' };

// Gönderilecek gövde veya kullanıcıya gösterilecek eksik.
export function resultOf({ result, text, again, day }, today) {
  const words = text.trim();
  if (!result) return { error: 'Veliyle görüşülüp görüşülmediğini seçin.' };
  if (words.length < 3 && (result === 'reached' || !again)) return { error: 'Görüşmenin sonucunu yazın.' };
  if (words && words.length < 3) return { error: 'Notu biraz daha açık yazın.' };
  if (again && !(day >= today)) return { error: 'Sıradaki arama için bugünü veya sonraki bir günü seçin.' };
  return { body: { result, text: words || null, next_on: again ? day : null } };
}
