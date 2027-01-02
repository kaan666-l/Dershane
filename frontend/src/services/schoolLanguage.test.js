import test from 'node:test';
import assert from 'node:assert/strict';
import { plainReason, plainText, reasonOf } from './schoolLanguage.js';

const fallback = 'İşlem tamamlanamadı.';

test('server reasons written in school language are kept as they are', () => {
  for (const [status, text] of [
    [400, 'Öğrencinin haftalık etüt kotası doldu.'],
    [400, 'Bu e-posta adresine sahip bir kullanıcı zaten mevcut.'],
    [401, 'Giriş bilgileri hatalı. Gerekirse kurum kodunu da girin.'],
    [403, 'Kullanıcı hesabı pasif durumdadır.'],
    [409, 'Bu deneme daha önce kaydedilmiş: VELI KAYA. Bu öğrencileri atlayın. Hiçbir sonuç kaydedilmedi.'],
    [415, 'Yalnız .xlsx ve UTF-8 .csv dosyaları yüklenebilir.'],
    [422, '3. satır: aynı ders ve konu tekrar ediyor: İngilizce | PRESENT PERFECT'],
    [422, '4. satır: yalnız “HTTP ve API” yazıyor.'],
    [502, 'Giriş reddedildi. Normal parolanız yerine uygulama şifresini kullanın ve gönderim iznini kontrol edin.'],
    [503, 'PDF saklanamadı. Lütfen tekrar deneyin.'],
  ]) assert.equal(plainReason(text, status, fallback), text);
});

test('technical server reasons never reach the screen', () => {
  for (const text of [
    'Bu etüt şu an onaylanamaz. Mevcut durum: StudySessionStatus.PENDING',
    'Sadece onaylanmış (CONFIRMED) etütlerin yoklaması alınabilir.',
    "Raporunu görmek istediğiniz öğrencinin ID'sini ('student_id') belirtmelisiniz.",
    'Grup etütlerinde öğrenci bazlı PUT kullanın.',
    'Bu subdomain başka bir dershane tarafından kullanılıyor.',
    'Not Found', 'Field required', '{"detail":"x"}', '<html>', '', '   ',
  ]) assert.equal(plainReason(text, 400, fallback), fallback, text);
  assert.equal(plainReason('Kayıt okunamadı.', 500, fallback), fallback);
  for (const detail of [undefined, null, 5, {}, [{ loc: ['body', 'email'], msg: 'Field required' }]]) assert.equal(plainReason(detail, 422, fallback), fallback);
});

test('permission and rate limits are explained without role codes', () => {
  assert.equal(plainReason('Bu işlem için yetkiniz yok. Gerekli rol(ler): MUDUR, OGRETMEN.', 403, fallback), 'Bu işlem için yetkiniz yok.');
  assert.equal(plainReason("Geçerli, aktif veya yetkili bir dershane context'i (Tenant) bulunamadı.", 403, fallback), 'Bu işlem için yetkiniz yok.');
  assert.match(plainReason(undefined, 429, fallback), /Biraz bekleyip/);
});

test('network errors use the explanation of the screen', () => {
  assert.equal(reasonOf(new Error('Network Error'), fallback), fallback);
  assert.equal(reasonOf(undefined, fallback), fallback);
  assert.equal(reasonOf({ response: { status: 404, data: { detail: 'Ödev bulunamadı.' } } }, fallback), 'Ödev bulunamadı.');
});

test('old notifications lose codes but free text stays untouched', () => {
  assert.equal(plainText('HOMEWORK_MISSING'), 'Eksik ödev');
  assert.equal(plainText('Etüt güncellendi. Durum: CONFIRMED'), 'Etüt güncellendi. Durum: onaylandı');
  assert.equal(plainText('Yeni durum: StudySessionStatus.CANCELLED.'), 'Yeni durum: iptal edildi.');
  for (const text of ['PRESENT PERFECT', 'Unit 3 (COMPLETED)', "'MISSING letters' başlıklı ödeviniz eksik/yapılmadı olarak işaretlendi.",
    'ingilizce unit_3', 'Durum: iyi', 'VELI toplantısı']) assert.equal(plainText(text), text);
  assert.equal(plainText(null), '');
});
