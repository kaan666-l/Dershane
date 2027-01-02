import { useEffect, useRef, useState } from 'react';
import { ChevronDown, Search, Wallet } from 'lucide-react';
import Badge from '../components/Badge';
import Button from '../components/Button';
import ConfirmDialog from '../components/ConfirmDialog';
import EmptyState from '../components/EmptyState';
import Input from '../components/Input';
import api from '../services/api';
import { formatDay, today } from '../services/calendarLayout';
import { groupByStudent, searchGroups } from '../services/financeGroups';

const base = '/finance';
const timeout = 10000;
const money = new Intl.NumberFormat('tr-TR', { style: 'currency', currency: 'TRY' });
const methods = { CASH: 'Nakit', BANK_TRANSFER: 'Havale / EFT', PROMISSORY_NOTE: 'Senet' };

export default function Finance({ students }) {
  const [contracts, setContracts] = useState(null);
  const [confirming, setConfirming] = useState(null);
  const [error, setError] = useState('');
  const [message, setMessage] = useState('');
  const [query, setQuery] = useState('');
  const [open, setOpen] = useState(null);
  const heading = useRef(null);

  useEffect(() => {
    const controller = new AbortController();
    api.get(base + '/contracts', { signal: controller.signal })
      .then(({ data }) => setContracts(data))
      .catch(() => { if (!controller.signal.aborted) setError('Sözleşmeler yüklenemedi.'); });
    return () => controller.abort();
  }, []);

  function record(event, item, name) {
    event.preventDefault();
    setMessage('');
    setConfirming({ item, name, method: event.currentTarget.elements.methodCode.value });
  }

  // Sonucu belirsiz tahsilat yinelenmesin diye hata hem pencerede hem sayfada kalır.
  function fail(text) {
    setError(text);
    return text;
  }

  async function pay({ item, method }) {
    try {
      await api.post(base + '/installments/' + item.id + '/manual-pay', { payment_method: method }, { timeout });
    } catch (err) {
      return fail(err.response?.status === 409 ? 'Taksit daha önce tahsil edilmiş. Sayfayı yenileyin.' :
        'Tahsilatın sonucu doğrulanamadı. Tekrar işlem yapmadan önce sayfayı yenileyip listeyi kontrol edin.');
    }
    try {
      const { data } = await api.get(base + '/contracts', { timeout });
      setContracts(data);
    } catch {
      setContracts(null);
      return fail('Tahsilat kaydedildi ancak güncel liste alınamadı. Sayfayı yenileyin.');
    }
  }

  // Hatadan sonra tahsilat düğmeleri kapanır veya liste kalkar. Odak kaybolmasın diye başlığa döner.
  function close() {
    setConfirming(null);
    if (error) setTimeout(() => heading.current?.focus());
  }

  const groups = contracts ? groupByStudent(contracts, students, today()) : [];
  const visible = searchGroups(groups, query);
  const pays = name => ({ onPay: (event, item) => record(event, item, name), disabled: !name || !!error });

  return <section className="mx-auto max-w-5xl space-y-4 text-ink">
    {confirming && <ConfirmDialog title="Tahsilatı kaydet" confirmLabel="Tahsilatı kaydet" retry={false}
      onConfirm={() => pay(confirming)} onClose={close}
      onDone={() => { setMessage('Tahsilat kaydedildi.'); heading.current?.focus(); }}>
      {`${confirming.name} için ${money.format(confirming.item.amount)} tutarında ${methods[confirming.method]} tahsilatı kaydedilsin mi?`}
    </ConfirmDialog>}
    <h1 ref={heading} tabIndex={-1} className="focus-ring text-title">Finans ve taksitler</h1>
    <p className="text-sm text-ink-muted print:hidden">Yalnızca alınmış ödemeleri kaydedin. Bu ekran para transferi yapmaz.</p>
    {error && <p role="alert" className="text-danger">{error}</p>}
    <p role="status" className="text-sm font-medium text-emerald-700 empty:hidden in-[.scheme-dark]:text-emerald-300">{message}</p>
    {!contracts && !error && <p>Yükleniyor…</p>}
    {contracts?.length === 0 && <EmptyState icon={Wallet} title="Henüz sözleşme yok">Öğrenci sözleşmeleri burada listelenir.</EmptyState>}
    {groups.length > 0 && <>
      <Input label="Öğrenci ara" type="search" icon={Search} className="max-w-md" placeholder="Ad veya sınıf yazın" value={query} onChange={e => setQuery(e.target.value)} />
      <p role="status" className="text-sm tabular-nums text-ink-muted">{visible.length} öğrenci</p>
      {!visible.length && <EmptyState icon={Search} title="Eşleşen öğrenci yok">Adı veya sınıfı kontrol edin.</EmptyState>}
      {visible.length > 0 && <ul className="divide-y divide-line rounded-control border border-line bg-surface">
        {visible.map(group => <li key={group.id}>
          <h2><button type="button" aria-expanded={open === group.id} onClick={() => setOpen(open === group.id ? null : group.id)}
            className="print-keep focus-ring focus-visible:-outline-offset-2 flex w-full flex-wrap items-center gap-x-4 gap-y-1 p-4 text-left hover:bg-canvas">
            <span className="min-w-0 flex-1 basis-48 wrap-anywhere"><strong className="font-semibold">{group.name || 'Öğrenci bilgisi alınamadı'}</strong>
              {group.grade && group.grade !== '—' && <span className="text-sm text-ink-muted"> · {group.grade}</span>}</span>
            {group.overdue.length > 0 ? <Badge tone="bad">{group.overdue.length} gecikmiş</Badge>
              : group.soon.length > 0 ? <Badge tone="warn">Son gün yaklaşıyor</Badge>
              : !group.next && <Badge tone="good">Borcu yok</Badge>}
            <span className="text-sm tabular-nums">Kalan <strong>{money.format(group.remaining)}</strong></span>
            <ChevronDown size={18} aria-hidden="true" className={'shrink-0 text-ink-muted ' + (open === group.id ? 'rotate-180' : '')} />
          </button></h2>
          {open === group.id && <div className="space-y-4 border-t border-line p-4">
            <Installments title={`Geciken · ${money.format(group.overdueTotal)}`} items={group.overdue} tone="text-danger" {...pays(group.name)} />
            <Installments title="Yaklaşan" items={group.soon} tone="text-amber-700 in-[.scheme-dark]:text-amber-300" {...pays(group.name)} />
            {!group.overdue.length && !group.soon.length && <p className="text-sm">Geciken veya yaklaşan taksit yok.</p>}
            {/* Kapalı bölümler basılmaz, taksitlerin tamamı kağıtta açık listelenir. */}
            <div className="hidden space-y-4 print:block">
              <Installments title="Kalan taksitler" items={group.later} />
              <Installments title="Ödenen taksitler" items={group.paid} />
            </div>
            {group.later.length > 0 && <details className="print:hidden"><summary className="focus-ring cursor-pointer text-sm font-medium text-accent-text">Kalan taksitler ({group.later.length})</summary>
              <Installments items={group.later} {...pays(group.name)} /></details>}
            {group.paid.length > 0 && <details className="print:hidden"><summary className="focus-ring cursor-pointer text-sm font-medium text-accent-text">Ödenen taksitler ({group.paid.length})</summary>
              <Installments items={group.paid} /></details>}
            <details><summary className="focus-ring cursor-pointer text-sm font-medium text-accent-text">Sözleşme bilgileri ({group.contracts.length})</summary>
              {group.contracts.map(({ id, total_amount, issuer }) => <p key={id} className="mt-2 text-sm wrap-anywhere">
                <strong className="tabular-nums">{money.format(total_amount)}</strong>{' · '}
                {[issuer.title, issuer.office, issuer.tax_number, issuer.billing_address, issuer.iban].filter(Boolean).join(' · ')}</p>)}</details>
          </div>}
        </li>)}
      </ul>}
    </>}
  </section>;
}

function Installments({ title, items, tone = '', onPay, disabled }) {
  if (!items.length) return null;
  return <section aria-label={title}>
    {title && <h3 className={'text-sm font-semibold tabular-nums ' + tone}>{title}</h3>}
    <ul className="divide-y divide-line">{items.map(item => <li key={item.id} className="flex flex-wrap items-center justify-between gap-3 py-3 text-sm tabular-nums">
      <span>{item.installment_number}. taksit · {formatDay(item.due_date)} · <strong>{money.format(item.amount)}</strong></span>
      {item.status === 'PAID' ? <span className="font-medium text-emerald-700 in-[.scheme-dark]:text-emerald-300">Tahsil edildi{item.paid_at && ' · ' + formatDay(item.paid_at)}</span> :
        onPay && <form className="flex flex-wrap gap-2" onSubmit={e => onPay(e, item)}>
          <select name="methodCode" aria-label={item.installment_number + '. taksit için tahsilat yöntemi'} className="focus-ring min-h-9 rounded-control border border-line-strong bg-surface px-2">
            {Object.entries(methods).map(([value, label]) => <option key={value} value={value}>{label}</option>)}
          </select>
          <Button type="submit" variant="primary" disabled={disabled}>Tahsilatı kaydet</Button>
        </form>}
    </li>)}</ul>
  </section>;
}
