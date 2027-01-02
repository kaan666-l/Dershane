const limit = 6;

// Menü ve arama aynı listeyi kullanır. Rolün açamadığı sayfa ikisinde de görünmez.
export function linksFor(role) {
  const manager = role === 'MUDUR';
  const coach = role === 'OGRENCI_KOCU';
  const teaching = manager || role === 'OGRETMEN';
  const parent = role === 'VELI';
  const portal = parent || role === 'OGRENCI';
  if (manager) return [
    ['dashboard', 'Dashboard'],
    ['students', 'Öğrenciler'],
    ['candidates', 'Aday Öğrenciler'],
    ['studies', 'Etüt & Takvim'],
    ['exams', 'Sınav & Analiz'],
    ['studyAttendance', 'Yoklama'],
    ['calls', 'Veli Aramaları'],
    ['notes', 'Not Onayları'],
    ['homeworks', 'Ödevler'],
    ['staff', 'Öğretmenler'],
    ['weekly', 'Ders Programı'],
    ['finances', 'Finans'],
    ['notifications', 'Bildirimler'],
    ['settings', 'Kurum Ayarları'],
  ];
  return [
    portal && ['home', 'Ana Sayfa'],
    !portal && ['dashboard', 'Genel Bakış'],
    !portal && ['students', 'Öğrenci Yönetimi'],
    (teaching || portal) && ['weekly', portal ? 'Sınıf Programı' : 'Programım'],
    (teaching || coach || portal) && ['studies', coach ? 'Görüşme Planla' : portal ? 'Etütler ve Görüşmeler' : 'Etüt & Derslikler'],
    (teaching || coach) && ['studyAttendance', coach ? 'Görüşme Yoklaması' : 'Yoklama'],
    !teaching && !portal && ['calls', 'Veli Aramaları'],
    portal && ['attendance', 'Devamsızlık Takibi'],
    (teaching || portal) && ['homeworks', portal ? 'Ödevler ve Süreler' : 'Ödev & Süre Atama'],
    ['exams', 'Deneme Analizi'],
    (teaching || parent) && ['notes', parent ? 'Öğretmen Notları' : 'Veli Notları'],
    parent && ['finance', 'Finans & Borç Durumu'],
    ['notifications', 'Bildirimler'],
  ].filter(Boolean);
}

// "Işıl Çağ" ile "isil cag" aynı metne iner.
const fold = text => text.toLocaleLowerCase('tr').normalize('NFD').replace(/\p{M}/gu, '').replaceAll('ı', 'i');

/*
 * always grupları (sayfalar, işlemler) hiç kesilmez. Uzun kişi ve sınıf gruplarının sonunda kalanları açan bir satır bulunur.
 * full: tamamı açılmış grupların başlıkları.
 */
export function findResults(groups, query, full = []) {
  const words = fold(query).split(/\s+/).filter(Boolean);
  return groups.map(group => {
    const items = words.length ? group.items.filter(item => {
      const text = fold([item.label, item.hint, item.words].filter(Boolean).join(' '));
      return words.every(word => text.includes(word));
    }) : group.always ? group.items : [];
    const cut = !group.always && !full.includes(group.title) && items.length > limit;
    return { title: group.title, total: items.length, items: cut ? [...items.slice(0, limit), {
      id: 'more-' + group.title, label: `Kalan ${items.length - limit} sonucu göster`, group: group.title, next: items[limit].id,
    }] : items };
  }).filter(group => group.items.length);
}

// Harf birleştirme sürerken basılan tuşlar yazıya aittir.
export const isComposing = event => event.isComposing || event.keyCode === 229;

export const isSearchShortcut = event => (event.ctrlKey || event.metaKey) && !event.altKey && !event.shiftKey &&
  !isComposing(event) && event.key?.toLowerCase() === 'k';

// Tuş aramaya ait değilse null döner. Seçim sıraya değil kayda bağlıdır, liste değişince Enter başka kaydı açmaz.
export function searchKey(event, options, activeId) {
  if (isComposing(event) || event.ctrlKey || event.metaKey || event.altKey || event.shiftKey) return null;
  const index = options.findIndex(item => item.id === activeId);
  // Basılı tutulan Enter, aramayı açan tuşun devamı olabilir.
  if (event.key === 'Enter') return { open: event.repeat ? undefined : options[index] };
  const step = { ArrowDown: 1, ArrowUp: -1 }[event.key];
  if (!step || !options.length) return null;
  const next = index < 0 && step < 0 ? options.length - 1 : (index + step + options.length) % options.length;
  return { move: options[next].id };
}
