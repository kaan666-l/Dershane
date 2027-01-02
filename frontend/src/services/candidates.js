export const stages = { new: 'Yeni başvuru', meeting: 'Görüşme', scholarship: 'Burs görüşmesi', offer: 'Teklif verildi', won: 'Kaydoldu', lost: 'Vazgeçti' };
export const sources = { advice: 'Tavsiye', web: 'İnternet sitesi', social: 'Sosyal medya', phone: 'Telefonla aradı', visit: 'Kuruma geldi',
  event: 'Tanıtım etkinliği', other: 'Diğer' };
export const plans = { call: 'Arama', meeting: 'Görüşme', scholarship: 'Burs görüşmesi' };
export const doings = { call: 'Telefonla görüşüldü', meeting: 'Yüz yüze görüşüldü', scholarship: 'Burs görüşmesi yapıldı', offer: 'Teklif verildi', note: 'Not' };
export const ways = { form: 'İmzalı form', verbal: 'Sözlü beyan', web: 'İnternet formu' };

export const isOpen = candidate => !['won', 'lost'].includes(candidate.state);
const dayOf = moment => new Date(moment).toLocaleDateString('sv-SE', { timeZone: 'Europe/Istanbul' });

// Sıradaki işin durumu. Günler Türkiye saatine göre karşılaştırılır. Kapanan adayda iş olmaz.
export const dues = ['Gecikti', 'Bugün', 'İleri tarihli', 'Planlanmadı'];
export function dueOf(candidate, today) {
  if (!isOpen(candidate)) return '';
  if (!candidate.next_at) return dues[3];
  const day = dayOf(candidate.next_at);
  return day < today ? dues[0] : day === today ? dues[1] : dues[2];
}

// Bugün bitirilmesi gerekenler, en eskisi önce.
export const dueToday = (candidates, today) => candidates.filter(row => [dues[0], dues[1]].includes(dueOf(row, today)))
  .sort((a, b) => Date.parse(a.next_at) - Date.parse(b.next_at));

export const permissionText = given => {
  const allowed = [given.call && 'arama', given.message && 'SMS', given.email && 'e-posta'].filter(Boolean);
  return allowed.length ? allowed.join(', ') + ' için izin var' : 'izin yok';
};
