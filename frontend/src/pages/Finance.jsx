import { useEffect, useRef, useState } from 'react';
import { ChevronDown, Search, Undo2, Wallet } from 'lucide-react';
import Badge from '../components/Badge';
import Button from '../components/Button';
import ConfirmDialog from '../components/ConfirmDialog';
import EmptyState from '../components/EmptyState';
import Input from '../components/Input';
import Segments from '../components/Segments';
import api from '../services/api';
import { formatDay, today } from '../services/calendarLayout';
import { activePayment, methods } from '../services/cash';
import { groupByStudent, searchGroups } from '../services/financeGroups';
import { reasonOf } from '../services/schoolLanguage';
import CashDay from './CashDay';

const base = '/finance';
const timeout = 10000;
const money = new Intl.NumberFormat('tr-TR', { style: 'currency', currency: 'TRY' });
const choices = ['CASH', 'BANK_TRANSFER', 'PROMISSORY_NOTE'];
const unsure = 'Sonuç alınamadı. Yeniden deneyin, aynı işlem ikinci kez kaydedilmez.';

export default function Finance({ students }) {
  const [view, setView] = useState('installments');
  const [contracts, setContracts] = useState(null);
  const [version, setVersion] = useState(0);
  const [confirming, setConfirming] = useState(null);
  const [undoing, setUndoing] = useState(null);
  const [error, setError] = useState('');
  const [message, setMessage] = useState('');
  const [query, setQuery] = useState('');
  const [open, setOpen] = useState(null);
  const heading = useRef(null);

  useEffect(() => {
    const controller = new AbortController();
    api.get(base + '/contracts', { signal: controller.signal })
      .then(({ data }) => { if (!controller.signal.aborted) { setContracts(data); setError(''); } })
      .catch(() => { if (!controller.signal.aborted) { setContracts(null); setError('Sözleşmeler yüklenemedi. Sayfayı yenileyin.'); } });
    return () => controller.abort();
  }, [version]);

  function record(event, item, name) {
    event.preventDefault();
    setMessage('');
    const { methodCode, reference } = event.currentTarget.elements;
    setConfirming({ item, name, method: methodCode.value, reference: reference.value.trim(), key: crypto.randomUUID() });
  }

  // Anahtar pencere açılırken üretilir. Yanıtı gelmeyen istek yinelenirse sunucu ikinci tahsilat yazmaz.
  async function pay({ item, method, reference, key }) {
    try {
      await api.post(base + '/installments/' + item.id + '/manual-pay', { payment_method: method, provider_ref: reference || null, request_id: key }, { timeout });
    } catch (err) {
      return err.response?.status < 500 ? reasonOf(err, 'Tahsilat kaydedilemedi. Yeniden deneyin.') : unsure;
    }
  }

  async function takeBack({ item, payment, reason }) {
    if (reason.trim().length < 3) return 'Neden geri alındığını yazın.';
    try {
      await api.post(base + '/installments/' + item.id + '/take-back', { payment_id: payment.id, reason }, { timeout });
    } catch (err) {
      return err.response?.status < 500 ? reasonOf(err, 'Tahsilat geri alınamadı. Yeniden deneyin.') : unsure;
    }
  }

  // Vazgeçilse de liste yenilenir, başka ekrandan yapılan tahsilat görünür.
  function close() {
    setConfirming(null);
    setUndoing(null);
    setVersion(n => n + 1);
  }

  function done(text) {
    setMessage(text);
    heading.current?.focus();
  }

  const groups = contracts ? groupByStudent(contracts, students, today()) : [];
  const visible = searchGroups(groups, query);
  const pays = name => ({ onPay: (event, item) => record(event, item, name), disabled: !name || !!error });
  const undoes = name => ({ onUndo: (item, payment) => { setMessage(''); setUndoing({ item, payment, name, reason: '' }); }, disabled: !name || !!error });

  return <section className="mx-auto max-w-5xl space-y-4 text-ink">
    {confirming && <ConfirmDialog title="Tahsilatı kaydet" confirmLabel="Tahsilatı kaydet"
      onConfirm={() => pay(confirming)} onClose={close} onDone={() => done('Tahsilat kaydedildi.')}>
      {`${confirming.name} için ${money.format(confirming.item.amount)} tutarında ${methods[confirming.method]} tahsilatı kaydedilsin mi? `
        + (confirming.reference ? `Belge no: ${confirming.reference}` : 'Belge numarası yazılmadı.')}
    </ConfirmDialog>}
    {undoing && <ConfirmDialog title="Tahsilatı geri al" confirmLabel="Tahsilatı geri al"
      onConfirm={() => takeBack(undoing)} onClose={close} onDone={() => done('Tahsilat geri alındı. Taksit yeniden ödenmedi olarak görünür.')}>
      <p className="mb-3">{undoing.name}, {undoing.item.installment_number}. taksit, {money.format(undoing.payment.amount)}. Kayıt silinmez, karşısına ters kayıt yazılır.
        {undoing.payment.method === 'CASH' && ' Tutar bugünkü kasadan düşülür.'} Doğru tahsilatı sonra yeniden kaydedebilirsiniz.</p>
      <Input label="Geri alma nedeni" rows={2} maxLength={300} required value={undoing.reason} onChange={e => setUndoing({ ...undoing, reason: e.target.value })} />
    </ConfirmDialog>}
    <h1 ref={heading} tabIndex={-1} className="focus-ring text-title">Finans ve taksitler</h1>
    <p className="text-sm text-ink-muted print:hidden">Yalnızca alınmış ödemeleri kaydedin. Bu ekran para transferi yapmaz.</p>
    <Segments label="Finans bölümü" value={view} options={[['installments', 'Taksitler'], ['cash', 'Gün sonu']]}
      onChange={next => { setMessage(''); setView(next); setVersion(n => n + 1); }} />
    {view === 'cash' ? <CashDay /> : <>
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
              <Installments items={group.paid} {...undoes(group.name)} /></details>}
            <details><summary className="focus-ring cursor-pointer text-sm font-medium text-accent-text">Sözleşme bilgileri ({group.contracts.length})</summary>
              {group.contracts.map(({ id, total_amount, issuer }) => <p key={id} className="mt-2 text-sm wrap-anywhere">
                <strong className="tabular-nums">{money.format(total_amount)}</strong>{' · '}
                {[issuer.title, issuer.office, issuer.tax_number, issuer.billing_address, issuer.iban].filter(Boolean).join(' · ')}</p>)}</details>
          </div>}
        </li>)}
      </ul>}
    </>}
    </>}
  </section>;
}

function Installments({ title, items, tone = '', onPay, onUndo, disabled }) {
  if (!items.length) return null;
  return <section aria-label={title}>
    {title && <h3 className={'text-sm font-semibold tabular-nums ' + tone}>{title}</h3>}
    <ul className="divide-y divide-line">{items.map(item => <li key={item.id} className="flex flex-wrap items-center justify-between gap-3 py-3 text-sm tabular-nums">
      <span>{item.installment_number}. taksit · {formatDay(item.due_date)} · <strong>{money.format(item.amount)}</strong></span>
      {item.status === 'PAID' ? <Paid item={item} onUndo={onUndo} disabled={disabled} /> :
        onPay && <form className="flex flex-wrap gap-2" onSubmit={e => onPay(e, item)}>
          <select name="methodCode" aria-label={item.installment_number + '. taksit için tahsilat yöntemi'} className="focus-ring min-h-9 rounded-control border border-line-strong bg-surface px-2">
            {choices.map(value => <option key={value} value={value}>{methods[value]}</option>)}
          </select>
          <input name="reference" maxLength={255} autoComplete="off" placeholder="Dekont / makbuz no" aria-label={item.installment_number + '. taksit için dekont veya makbuz numarası'}
            className="focus-ring min-h-9 w-44 rounded-control border border-line-strong bg-surface px-2 placeholder:text-ink-muted" />
          <Button type="submit" variant="primary" disabled={disabled}>Tahsilatı kaydet</Button>
        </form>}
      <Corrections payments={item.payments} />
    </li>)}</ul>
  </section>;
}

function Paid({ item, onUndo, disabled }) {
  const payment = activePayment(item.payments);
  return <span className="flex flex-wrap items-center gap-x-3 gap-y-1">
    <span><span className="font-medium text-emerald-700 in-[.scheme-dark]:text-emerald-300">Tahsil edildi{item.paid_at && ' · ' + formatDay(item.paid_at)}</span>
      {payment && <span className="block wrap-anywhere text-ink-muted">{[methods[payment.method], payment.reference && 'Belge ' + payment.reference, payment.actor].filter(Boolean).join(' · ')}</span>}</span>
    {payment && onUndo && <Button icon={Undo2} disabled={disabled} aria-label={`${item.installment_number}. taksitin tahsilatını geri al`} onClick={() => onUndo(item, payment)}>Geri al</Button>}
  </span>;
}

// Geri alınan tahsilatlar taksitin altında kalır, kimin neden geri aldığı görünür.
function Corrections({ payments }) {
  const back = payments.filter(entry => entry.reverses_id);
  return back.length > 0 && <ul className="basis-full space-y-1 text-ink-muted">{back.map(entry => <li key={entry.id} className="wrap-anywhere">
    {formatDay(entry.paid_on)} günü {money.format(-entry.amount)} {methods[entry.method]} tahsilatı geri alındı: {entry.reason}{entry.actor && ` (${entry.actor})`}</li>)}</ul>;
}
