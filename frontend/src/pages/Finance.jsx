import { useEffect, useState } from 'react';
import api from '../services/api';

const base = '/api/v1/finance';
const money = new Intl.NumberFormat('tr-TR', { style: 'currency', currency: 'TRY' });
const methods = { CASH: 'Nakit', BANK_TRANSFER: 'Havale / EFT', PROMISSORY_NOTE: 'Senet' };

export default function Finance({ students }) {
  const [contracts, setContracts] = useState(null);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState('');

  useEffect(() => {
    const controller = new AbortController();
    api.get(base + '/contracts', { signal: controller.signal })
      .then(({ data }) => setContracts(data))
      .catch(() => { if (!controller.signal.aborted) setError('Sözleşmeler yüklenemedi.'); });
    return () => controller.abort();
  }, []);

  async function record(event, item, name) {
    event.preventDefault();
    const method = event.currentTarget.elements.methodCode.value;
    if (saving || !window.confirm(name + ' için ' + money.format(item.amount) + ' tutarında ' +
      methods[method] + ' tahsilatı kaydedilsin mi?')) return;
    setSaving(true);
    setError('');
    try {
      await api.post(base + '/installments/' + item.id + '/manual-pay', { payment_method: method });
      setContracts(null);
      const { data } = await api.get(base + '/contracts');
      setContracts(data);
    } catch (err) {
      setError(err.response?.status === 409 ? 'Taksit daha önce tahsil edilmiş. Sayfayı yenileyin.' :
        'Güncel tahsilat durumu doğrulanamadı. Tekrar işlem yapmadan önce sayfayı yenileyin.');
    } finally {
      setSaving(false);
    }
  }

  return <section className="space-y-4">
    <h1 className="text-3xl font-bold">Finans ve taksitler</h1>
    <p className="text-sm">Yalnızca alınmış ödemeleri kaydedin. Bu ekran para transferi yapmaz.</p>
    {error && <p role="alert" className="text-rose-500">{error}</p>}
    {!contracts && !error && <p>Yükleniyor…</p>}
    {contracts?.length === 0 && <p>Henüz sözleşme yok.</p>}
    {contracts?.map(contract => {
      const name = students.find(student => student.id === contract.student_id)?.name;
      return <article key={contract.id} className="rounded-2xl border border-slate-500/30 p-5">
        <h2 className="break-words font-bold tabular-nums">{name || 'Öğrenci bilgisi alınamadı'} · {money.format(contract.total_amount)}</h2>
        <p className="my-2 break-words text-sm">{[contract.issuer.title, contract.issuer.office,
          contract.issuer.tax_number, contract.issuer.billing_address, contract.issuer.iban].filter(Boolean).join(' · ')}</p>
        {[...contract.installments].sort((a, b) => a.installment_number - b.installment_number).map(item =>
          <div key={item.id} className="flex flex-wrap items-center justify-between gap-3 border-t border-slate-500/30 mt-3 pt-3 tabular-nums">
            <span>{item.installment_number}. taksit · {item.due_date} · {money.format(item.amount)}</span>
            {item.due_soon && <strong className="text-amber-600">Vade yaklaşıyor</strong>}
            {item.status === 'PAID' ? <strong className="text-emerald-500">Tahsil edildi · {item.paid_at}</strong> :
              <form className="flex gap-2" onSubmit={e => record(e, item, name)}>
                <select name="methodCode" aria-label="Tahsilat yöntemi" className="rounded-lg p-2 bg-white text-slate-900" disabled={saving}>
                  {Object.entries(methods).map(([value, label]) => <option key={value} value={value}>{label}</option>)}
                </select>
                <button type="submit" disabled={saving || !name || !!error}
                  className="rounded-lg bg-emerald-700 text-white p-2 disabled:opacity-50">Tahsilatı kaydet</button>
              </form>}
          </div>)}
      </article>;
    })}
  </section>;
}
