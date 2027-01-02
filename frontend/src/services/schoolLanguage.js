// Kullanıcıya gösterilen metinlerde kod adı, istek ayrıntısı ve sunucunun iç hatası kalmaz.
const names = {
  PENDING: 'bekliyor', CONFIRMED: 'onaylandı', COMPLETED: 'tamamlandı', CANCELLED: 'iptal edildi', ABSENT: 'katılmadı', MISSING: 'eksik',
  PAID: 'ödendi', UNPAID: 'ödenmedi', OVERDUE: 'gecikti', LOW: 'düşük', MEDIUM: 'orta', HIGH: 'yüksek', CRITICAL: 'kritik',
  MUDUR: 'müdür', OGRETMEN: 'öğretmen', OGRENCI: 'öğrenci', VELI: 'veli', REHBERLIKCI: 'rehberlik', OGRENCI_KOCU: 'öğrenci koçu',
  SESSION_BOOKED: 'etüt talebi', SESSION_APPROVED: 'etüt onayı', SESSION_CANCELLED: 'etüt iptali', REMINDER: 'hatırlatma', SYSTEM: 'kurum bildirimi',
  HOMEWORK_ASSIGNED: 'yeni ödev', HOMEWORK_MISSING: 'eksik ödev', HOMEWORK_COMPLETED: 'tamamlanan ödev', EXAM_RESULT: 'deneme sonucu',
};

const technical = [
  /[{}<>\\]|:\/\/|\[object/,
  /[a-z]+_[a-z]+/i,
  /rol\(ler\)/i,
  /(?<!\p{L})(?:PENDING|CONFIRMED|COMPLETED|CANCELLED|MISSING|UNPAID|OVERDUE|PUT|PATCH|ID|API|SQL|JSON|HTTPS?|UUID|FCM|RLS|RBAC|SMTP|TLS|SSL|STARTTLS)(?!\p{L})/u,
  /(?<!\p{L})(?:tenant|token|context|subdomain|timezone|webhook|host|hostname|port|traceback|exception|null|undefined)(?!\p{L})/iu,
  /internal server error|bad gateway|service unavailable|gateway timeout|network error|rate limit|field required|not authenticated|method not allowed/i,
  /^(?:not found|forbidden|unauthorized|bad request|unprocessable entity)$/i,
];

// Belgeden “…” içinde alıntılanan metin kullanıcının kendi metnidir, denetlenmez.
const isTechnical = text => technical.some(pattern => pattern.test(text.replace(/“[^”]*”/g, '')));

// Sunucunun okul dilindeki açıklaması aynen kalır. Teknik açıklama yerine ekranın kendi açıklaması gösterilir.
export function plainReason(detail, status, fallback) {
  const text = typeof detail === 'string' ? detail.trim() : '';
  if (text && status !== 500 && !isTechnical(text)) return text;
  if (status === 429) return 'Çok fazla deneme yapıldı. Biraz bekleyip tekrar deneyin.';
  if (status === 403 && text) return 'Bu işlem için yetkiniz yok.';
  return fallback;
}

export const reasonOf = (error, fallback) => plainReason(error?.response?.data?.detail, error?.response?.status, fallback);

const compound = new RegExp(`(?<![\\p{L}\\p{N}_])(?:${Object.keys(names).filter(key => key.includes('_')).join('|')})(?![\\p{L}\\p{N}_])`, 'gu');

/*
 * Eski bildirim ve uyarı kayıtları için. Yalnız kod olduğu kesin yazımlar çevrilir: Durum.PENDING, HOMEWORK_MISSING, "durum: PENDING".
 * Ödev adı gibi serbest metinde geçen tek başına PRESENT veya COMPLETED değiştirilmez.
 */
export function plainText(value) {
  const text = String(value ?? '')
    .replace(/\b[A-Z][A-Za-z]*(?:Status|Type|Level|Role)\.([A-Z_]+)\b/g, (_, key) => names[key] || 'belirtilmedi')
    .replace(/(durum\s*:\s*)([A-Z_]+)(?![\p{L}\p{N}_])/giu, (all, lead, key) => Object.hasOwn(names, key) ? lead + names[key] : all)
    .replace(compound, key => names[key]);
  return text === String(value ?? '') ? text : text.charAt(0).toLocaleUpperCase('tr') + text.slice(1);
}

export const stamp = value => new Date(value).toLocaleString('tr-TR', {
  timeZone: 'Europe/Istanbul', day: 'numeric', month: 'long', hour: '2-digit', minute: '2-digit',
});
