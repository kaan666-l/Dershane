import { addDays, formatDay, range } from './calendarLayout.js';

const zone = { timeZone: 'Europe/Istanbul' };
export const dayOf = moment => new Date(moment).toLocaleDateString('sv-SE', zone);
export const timeOf = moment => new Date(moment).toLocaleTimeString('tr-TR', { ...zone, hour: '2-digit', minute: '2-digit' });
export const dayName = (day, options = {}) => formatDay(day, { weekday: 'long', day: 'numeric', month: 'long', ...options });
export const spanOf = hour => `${timeOf(hour.start_datetime)} – ${timeOf(hour.end_datetime)}`;
export const weekName = first => `${formatDay(first, { day: 'numeric', month: 'long' })} – ${formatDay(addDays(first, 6))}`;

export const roomsOf = hours => [...new Map(hours.map(hour => [hour.classroom_id, hour.classroom]))].sort((a, b) => a[1].localeCompare(b[1], 'tr'));

// Haftanın yedi günü. Dersi olmayan gün de listede kalır.
export function daysOf({ first, hours, notes }, room = '') {
  return range(first, 7).map(day => ({
    day, notes: notes.filter(note => note.day === day).map(note => note.text),
    hours: hours.filter(hour => hour.day === day && (!room || hour.classroom_id === room)),
  }));
}

/*
 * Dersin o günkü durumu: [renk, etiket, açıklama]. Açıklama yalnız müdüre gelen asıl öğretmen ve saatten oluşur.
 * Değişmemiş ve açık derste hiçbir şey gösterilmez.
 */
export function stateOf(hour) {
  if (hour.state === 'cancelled') return ['bad', 'Yapılmayacak', ''];
  if (hour.state === 'left') return ['plain', 'Başka saate alındı', ''];
  if (hour.blocked) return ['warn', hour.blocked.replace(/\.$/, ''), ''];
  const teacher = hour.usual_teacher && hour.usual_teacher !== hour.teacher ? `${hour.usual_teacher} yerine` : '';
  if (hour.state === 'teacher') return ['accent', 'Öğretmen değişti', teacher];
  if (hour.state !== 'moved') return null;
  const from = hour.usual_start ? `asıl saati ${dayName(dayOf(hour.usual_start))} ${timeOf(hour.usual_start)}` : '';
  return ['accent', 'Yeni saat', [from, teacher].filter(Boolean).join(', ')];
}

// Önerilen öğretmenin neden önerildiği.
export function whyTeacher({ same_subject, knows_class, hours, branch }) {
  return [same_subject ? 'aynı ders' : branch && `branşı ${branch}`, knows_class && 'bu sınıfın öğretmeni', hours ? `o gün ${hours} dersi var` : 'o gün başka dersi yok']
    .filter(Boolean).join(' · ');
}

// Sunucuya giden değişiklik. Eksik seçimde kullanıcıya gösterilecek metni döndürür.
export function changeOf({ way, substitute, teacher, slot, day, time }, hour) {
  if (way === 'cancel') return { action: 'cancel' };
  if (way === 'teacher') return substitute ? { action: 'change', teacher_id: substitute } : 'Derse girecek öğretmeni seçin.';
  const start = slot === 'other' ? day && time && `${day}T${time}:00+03:00` : slot;
  if (!start) return slot === 'other' ? 'Yeni günü ve saati yazın.' : 'Önerilen saatlerden birini seçin veya başka bir gün ve saat yazın.';
  return { action: 'change', start_datetime: start, ...(teacher && teacher !== hour.teacher_id ? { teacher_id: teacher } : {}) };
}
