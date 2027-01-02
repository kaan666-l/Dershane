export const paperStates = { missing: ['warn', 'Eksik'], received: ['good', 'Teslim alındı'], exempt: ['plain', 'Gerekmiyor'] };
export const PDF_LIMIT = 10; // MB. Sunucu da aynı sınırı uygular.

export function pdfProblem(file) {
  if (!/\.pdf$/i.test(file.name) || file.type !== 'application/pdf') return 'Yalnızca PDF dosyası seçin.';
  if (!file.size) return 'Dosya boş.';
  return file.size > PDF_LIMIT * 1024 * 1024 ? `PDF en fazla ${PDF_LIMIT} MB olabilir.` : '';
}

// Belge adı ve varsa dönemi: “Kayıt formu · 2026-2027”.
export const paperName = ({ title, term }) => term ? `${title} · ${term}` : title;
