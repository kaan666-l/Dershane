export const LIMIT = 500; // Sunucu tek seferde en çok bu kadar öğrenci alır.

// İşlemin formdaki adı ve ön izlemedeki özeti.
export const actions = {
  continue: ['Yeni sınıfa geçiyor', (count, room) => `${count} öğrenci ${room} sınıfına geçecek.`],
  graduated: ['Mezun oldu', count => `${count} öğrenci mezun olarak kaydedilecek ve giriş yapamayacak.`],
  left: ['Kurumdan ayrıldı', count => `${count} öğrenci ayrıldı olarak kaydedilecek ve giriş yapamayacak.`],
  paused: ['Kaydını dondurdu', count => `${count} öğrencinin kaydı dondurulacak. Dönene kadar giriş yapamayacak.`],
};

export const outcomes = { moved: 'Sınıf değiştirdi', graduated: 'Mezun oldu', left: 'Ayrıldı', paused: 'Kaydını dondurdu' };

const standings = { graduated: 'Mezun', left: 'Ayrıldı', paused: 'Dondurdu' };
export const standingNames = ['Aktif', ...Object.values(standings), 'Pasif'];
// Nedeni yazılmadan kapatılmış eski hesaplar Pasif kalır.
export const standingOf = person => person.is_active !== false ? 'Aktif' : standings[person.standing] || 'Pasif';

// Seçilenler, süzgece uymasa da listede kalır.
export function choices(students, { state, grade, search, chosen }) {
  const words = search.trim().toLocaleLowerCase('tr').split(/\s+/);
  return students.filter(student => !student.erased && (chosen.includes(student.id) || (
    student.standing === state && (!grade || student.grade === grade) &&
    words.every(word => `${student.name} ${student.number} ${student.grade}`.toLocaleLowerCase('tr').includes(word)))));
}
