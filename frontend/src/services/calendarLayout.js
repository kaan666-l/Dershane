// Takvim hesapları. Günler YYYY-AA-GG, saatler SS:DD metnidir ve Türkiye saatini gösterir.
export const weekdays = ['Pazartesi', 'Salı', 'Çarşamba', 'Perşembe', 'Cuma', 'Cumartesi', 'Pazar'];

const zone = { timeZone: 'Europe/Istanbul' };
const at = day => new Date(day + 'T00:00:00Z');

export const today = () => new Date().toLocaleDateString('sv-SE', zone);
export const clock = () => new Date().toLocaleTimeString('tr-TR', { ...zone, hour: '2-digit', minute: '2-digit' });
export const stamp = (day, time) => `${day}T${time}:00+03:00`;
export const weekday = day => (at(day).getUTCDay() + 6) % 7;

export function addDays(day, count) {
  const date = at(day);
  date.setUTCDate(date.getUTCDate() + count);
  return date.toISOString().slice(0, 10);
}

export function addMonths(day, count) {
  const date = at(day.slice(0, 7) + '-01');
  date.setUTCMonth(date.getUTCMonth() + count);
  const month = date.toISOString().slice(0, 7);
  date.setUTCMonth(date.getUTCMonth() + 1, 0);
  // 31 Ocak'tan bir ay sonrası şubatın son günüdür.
  return month + '-' + String(Math.min(Number(day.slice(8)), date.getUTCDate())).padStart(2, '0');
}

export const weekStart = day => addDays(day, -weekday(day));
export const range = (first, count) => Array.from({ length: count }, (_, index) => addDays(first, index));
export const monthDays = day => range(weekStart(day.slice(0, 7) + '-01'), 42);

export function formatDay(day, options = { day: 'numeric', month: 'long', year: 'numeric' }) {
  return at(day).toLocaleDateString('tr-TR', { timeZone: 'UTC', ...options });
}

export const minutes = time => Number(time.slice(0, 2)) * 60 + Number(time.slice(3, 5));
export const toTime = value => String(Math.floor(value / 60)).padStart(2, '0') + ':' + String(value % 60).padStart(2, '0');

// Boş takvim 08:00–20:00 aralığını gösterir. Daha erken veya geç kayıtlar aralığı genişletir.
export function hourRange(items) {
  const first = Math.min(8, ...items.map(item => Math.floor(minutes(item.start) / 60)));
  const last = Math.max(20, ...items.map(item => Math.ceil(minutes(item.end) / 60)));
  return [first, last];
}

// Aynı anda süren kayıtları yan yana sütunlara yerleştirir.
export function layoutDay(items) {
  const sorted = [...items].sort((a, b) => minutes(a.start) - minutes(b.start) || minutes(b.end) - minutes(a.end));
  const placed = [];
  let group = [];
  let ends = [];
  const close = () => {
    group.forEach(entry => { entry.lanes = ends.length; });
    group = [];
    ends = [];
  };
  for (const item of sorted) {
    const start = minutes(item.start);
    if (ends.length && ends.every(end => end <= start)) close();
    let lane = ends.findIndex(end => end <= start);
    if (lane < 0) lane = ends.length;
    ends[lane] = minutes(item.end);
    const entry = { item, lane, lanes: 1 };
    group.push(entry);
    placed.push(entry);
  }
  close();
  return placed;
}

// Sürüklenen kartın bırakıldığı yeri 15 dakikalık adıma ve gün sınırına oturtur.
export function dropTime(offset, hourHeight, firstHour, duration) {
  const raw = firstHour * 60 + offset / hourHeight * 60;
  const start = Math.round(raw / 15) * 15;
  return toTime(Math.max(firstHour * 60, Math.min(start, 1439 - duration - (1439 - duration) % 15)));
}

// Kartın yüksekliğine sığan satır sayısı. Kenarlar 8, her satır 14 pikseldir.
export function cardLines(duration, hourHeight) {
  return Math.max(1, Math.floor((duration / 60 * hourHeight - 8) / 14));
}

// Geçmişte kalan müsait saatleri çıkarır, bugünün süren aralığını sonraki 5 dakikalık adımdan başlatır.
export function upcoming(slots, day, time) {
  const next = Math.floor(minutes(time) / 5) * 5 + 5;
  return slots.filter(slot => slot.day > day || (slot.day === day && minutes(slot.end) > next))
    .map(slot => slot.day === day && minutes(slot.start) < next ? { ...slot, start: toTime(next) } : slot);
}

// Müsait aralığı etüt süresine böler. Süreye yetmeyen son parça fits: false olur ve eklemeye açılmaz.
export function freeBlocks(slots, length) {
  return slots.flatMap(slot => {
    const blocks = [];
    const end = minutes(slot.end);
    let start = minutes(slot.start);
    for (; start + length <= end; start += length) blocks.push({ day: slot.day, start: toTime(start), end: toTime(start + length), fits: true });
    if (start < end) blocks.push({ day: slot.day, start: toTime(start), end: slot.end, fits: false });
    return blocks;
  });
}

export const moveKey = (id, expected, day, start) => [id, expected, day, start].join('|');

// Hedef saatin ekrandaki durumu. Başka hedefe ait yanıt sayılmaz, "Çakışma yok" yalnız doğrulanan hedefte görünür.
export function moveState(item, day, start, result) {
  if (!day || !start) return null;
  const finish = minutes(start) + minutes(item.end) - minutes(item.start);
  if (finish >= 1440) return { tone: 'blocked', text: 'Etüt aynı gün içinde bitmeli.' };
  const end = toTime(finish);
  if (day === item.day && start === item.start) return { tone: 'same', text: 'Etüdün şu anki saati', end };
  if (result?.key !== moveKey(item.id, item.start_datetime, day, start)) return { tone: 'loading', text: 'Çakışma denetleniyor…', end };
  if (result.failed) return { tone: 'failed', text: 'Çakışma denetlenemedi', end };
  return result.available === true ? { tone: 'free', text: 'Çakışma yok', end } : { tone: 'blocked', text: result.reason || 'Bu saat uygun değil.', end };
}

const fold = text =>text.toLocaleLowerCase('tr');

export function matches(item, query) {
  const text = fold([item.subject, item.topic, item.teacher, item.room, item.branch,
    ...item.students.flatMap(student => [student.name, student.class_branch])].filter(Boolean).join(' '));
  return fold(query).trim().split(/\s+/).every(word => text.includes(word));
}
