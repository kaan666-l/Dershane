import { cents } from './financeGroups.js';

export const methods = { CASH: 'Nakit', BANK_TRANSFER: 'Havale / EFT', PROMISSORY_NOTE: 'Senet', CREDIT_CARD: 'Kart' };

// Sayılan para ile olması gereken arasındaki fark. Kuruş olarak çıkarılır, ondalık hatası oluşmaz.
export const difference = (expected, counted) => (cents(counted) - cents(expected)) / 100;

// Geri alınmamış son tahsilat. Yeniden tahsil edilen taksitte eski kayıtlar da durur.
export function activePayment(payments) {
  const back = new Set(payments.map(entry => entry.reverses_id));
  return payments.findLast(entry => !entry.reverses_id && !back.has(entry.id)) || null;
}
