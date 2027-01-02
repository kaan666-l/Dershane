// Onaylanan çalışmanın sonraki denemelerdeki etkisi. Sorulmayan konu ilerleme sayılmaz.
export const FEW = 5; // Önce veya sonra bundan az soru varsa değişim kesin sayılmaz.

const rate = row => Math.round(100 * row.correct / row.questions);

export function changeOf({ before, after, later }) {
  if (!later) return { tone: 'plain', label: 'Sonraki deneme bekleniyor' };
  if (!after) return { tone: 'warn', label: 'Sonraki denemede sorulmadı', text: `Sonraki ${later} denemede bu konudan soru yok. İlerleme hakkında bilgi vermez.` };
  const now = `Sonra ${after.questions} soruda ${after.correct} doğru (%${rate(after)}).`;
  if (!before) return { tone: 'plain', label: 'Karşılaştırılamıyor', text: `${now} Önceki denemelerde bu konunun sonucu kalmamış.` };
  const text = `Önce ${before.questions} soruda ${before.correct} doğru (%${rate(before)}). ${now}`;
  if (Math.min(before.questions, after.questions) < FEW) return { tone: 'plain', label: 'Soru sayısı az', text: `${text} ${FEW} sorudan az olduğu için kesin sonuç sayılmaz.` };
  const points = rate(after) - rate(before);
  return points > 0 ? { tone: 'good', label: `${points} puan arttı`, text } : points < 0 ? { tone: 'bad', label: `${-points} puan azaldı`, text } : { tone: 'plain', label: 'Değişmedi', text };
}

// Öneri yokken nedeni. Az deneme, açık olmadığı anlamına gelmez.
export const noSuggestion = compared => compared < 2
  ? 'Karşılaştırma için konu sonuçlarını içeren en az iki kurum denemesi gerekir.'
  : `Karşılaştırılan ${compared} denemede onay bekleyen, tekrar eden konu açığı yok.`;

// Onay formundaki eksik ya da gönderilecek çalışma.
export function approvalOf({ kind, note, due }, topic, now) {
  const text = note.trim();
  if (kind === 'study') return { body: { topic, kind, note: text } };
  if (!text) return { error: 'Ödevde ne yapılacağını yazın.' };
  if (!due || due < now) return { error: 'Ödevin son gününü bugün veya sonrası olarak seçin.' };
  return { body: { topic, kind, note: text, due_on: due } };
}
