// Ruhsattaki kurum türleri. Hazır liste yalnız yönetmelikteki maddesiyle yazılabilen tür için vardır.
export const institutionKinds = { course: 'Özel öğretim kursu', various: 'Çeşitli kurs (dil, sanat, bilişim ve benzeri)',
  driving: 'Motorlu taşıt sürücüleri kursu', rehabilitation: 'Özel eğitim ve rehabilitasyon merkezi',
  social: 'Sosyal etkinlik ve gelişim merkezi', school: 'Özel okul' };
export const fileNames = { join: 'Kayıt', leave: 'Ayrılma' };
export const regulation = 'https://www.mevzuat.gov.tr/MevzuatMetin/yonetmelik/7.5.15970.htm';

const step = (title, source, official = false) => ({ title, source, official });
// Millî Eğitim Bakanlığı Özel Öğretim Kurumları Yönetmeliği, 5 Eylül 2025 değişikliği dahil.
export const readyLists = { course: {
  join: [
    step('T.C. kimlik numarası, ad soyad ve doğum tarihi kimlik belgesinden kontrol edildi', 'Yönetmelik 51/7'),
    step('Programın istediği belgeler alındı. Açık öğretim öğrencisinden öğrenim belgesi istendi', 'Yönetmelik 51/7'),
    step('Lise öğrencisinin kurs saatleri okul saatlerinin dışında', 'Yönetmelik 51/12'),
    step('Kararlaştırılan ücret, ilan edilen ücreti aşmıyor', 'Yönetmelik 54/1'),
    step('Bakanlığın yayımladığı sözleşme imzalandı', 'Yönetmelik 53/1'),
    step('Öğrenci MEBBİS’e kaydedildi', 'Yönetmelik 51/11', true),
    step('Ücretsiz veya burslu okuyacaksa MEBBİS ve e-Özel’e işlendi', 'Yönetmelik 59/4', true),
    step('Ücret kurumun bildirdiği banka hesabından alındı ve MEBBİS’e işlendi', 'Yönetmelik 55/3', true),
  ],
  leave: [
    step('Ayrılma isteği ve ayrıldığı gün yazılı alındı', 'İade bu güne göre hesaplanır, Yönetmelik 56/3'),
    step('Ders başlamadan ayrıldıysa ücretin %10’u, başladıktan sonra ayrıldıysa %10’u ve alınan derslerin ücreti düşülerek iade hesaplandı',
      'Yönetmelik 56/3'),
    step('İade, ayrılmadan sonraki bir ay içinde ödendi', 'Yönetmelik 56/4'),
    step('Ayrılış MEBBİS’e işlendi', 'Yönetmelik 51/11', true),
  ],
} };

export const waitingSteps = file => file.steps.filter(({ state }) => state === 'waiting').length;
// Liste veya tür değişince eski inceleme geçersizdir.
export const changedRules = (rules, values) => ({ ...rules, ...values, reviewed_by: '', reviewed_on: null });
