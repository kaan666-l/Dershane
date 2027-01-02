import { useEffect, useRef, useState } from 'react';
import { ChevronDown, Printer } from 'lucide-react';
import Badge from '../components/Badge';
import Button from '../components/Button';
import ConfirmDialog from '../components/ConfirmDialog';
import Input from '../components/Input';
import Skeleton from '../components/Skeleton';
import api from '../services/api';
import { difference, methods } from '../services/cash';
import { reasonOf } from '../services/schoolLanguage';

const counting = '/finance/cash/counts';
const zone = { timeZone: 'Europe/Istanbul' };
const money = new Intl.NumberFormat('tr-TR', { style: 'currency', currency: 'TRY' });
const moment = value => new Date(value).toLocaleString('tr-TR', { ...zone, day: 'numeric', month: 'long', year: 'numeric', hour: '2-digit', minute: '2-digit' });
const gapText = gap => !gap ? 'Fark yok' : `${money.format(Math.abs(gap))} ${gap < 0 ? 'eksik' : 'fazla'}`;
const empty = { counted: '', handed: '', explanation: '' };

// Son sayımdan bu yana girilen tahsilatlar ile kasadaki paranın karşılaştırılması. Kapanan sayım değişmez.
export default function CashDay() {
  const [cash, setCash] = useState(null);
  const [version, setVersion] = useState(0);
  const [form, setForm] = useState(empty);
  const [confirming, setConfirming] = useState(false);
  const [error, setError] = useState('');
  const [message, setMessage] = useState('');
  const title = useRef(null);
  useEffect(() => {
    const controller = new AbortController();
    setError('');
    const { signal } = controller;
    Promise.all([api.get('/finance/cash', { signal }), api.get(counting, { signal })])
      .then(([day, counts]) => { if (!signal.aborted) setCash({ ...day.data, counts: counts.data }); })
      .catch(err => { if (!controller.signal.aborted) { setCash(null); setError(reasonOf(err, 'Kasa bilgisi alınamadı. Sayfayı yenileyin.')); } });
    return () => controller.abort();
  }, [version]);

  if (error) return <p role="alert" className="text-sm font-medium text-danger">{error}</p>;
  if (!cash) return <Skeleton className="h-64" />;
  const { last, standing, entries, counts } = cash;
  const gap = standing && form.counted !== '' ? difference(standing.expected, form.counted) : 0;
  const field = key => ({ value: form[key], onChange: e => setForm({ ...form, [key]: e.target.value }) });
  const amount = { type: 'number', min: 0, max: 9999999999, step: '0.01', inputMode: 'decimal', autoComplete: 'off' };

  async function close() {
    try {
      await api.post(counting, { previous: last?.number || 0, expected: standing?.expected ?? null, counted: form.counted,
        handed_over: form.handed || 0, explanation: form.explanation }, { timeout: 10000 });
    } catch (err) {
      return err.response?.status < 500 ? reasonOf(err, 'Sayım kaydedilemedi. Sayfayı yenileyip yeniden deneyin.')
        : 'Sonuç alınamadı. Yeniden deneyin, aynı sayım ikinci kez kaydedilmez.';
    }
  }

  function done() {
    setMessage(last ? 'Gün sonu kapatıldı.' : 'Kasa başlatıldı. Bundan sonraki nakit tahsilatlar bu paranın üstüne eklenir.');
    setForm(empty);
    title.current?.focus();
  }

  return <div className="space-y-5">
    {confirming && <ConfirmDialog title={last ? 'Gün sonunu kapat' : 'Kasayı başlat'} confirmLabel={last ? 'Gün sonunu kapat' : 'Kasayı başlat'}
      onConfirm={close} onDone={done} onClose={() => { setConfirming(false); setVersion(n => n + 1); }}>
      {`Sayılan para ${money.format(form.counted)}.` + (last ? ` ${gapText(gap)}. Teslim edilen ${money.format(form.handed || 0)}.` : '') + ' Kaydedilen sayım sonradan değiştirilemez.'}
    </ConfirmDialog>}
    <h2 ref={title} tabIndex={-1} className="focus-ring text-base font-semibold">{last ? 'Son sayımdan bu yana' : 'Kasayı başlatın'}</h2>
    <p role="status" className="text-sm font-medium text-emerald-700 empty:hidden in-[.scheme-dark]:text-emerald-300">{message}</p>
    {last ? <p className="text-sm text-ink-muted">Son sayım: {moment(last.created_at)}, {last.actor}</p>
      : <p className="text-sm leading-6">Kasadaki parayı sayıp yazın. Gün sonu karşılaştırması bu tutardan başlar. Daha önce kaydedilen tahsilatlar hesaba katılmaz.</p>}

    {standing && <dl className="grid gap-x-6 gap-y-2 rounded-panel border border-line bg-surface p-4 text-sm tabular-nums sm:grid-cols-2">
      {[['Önceki sayımdan kalan', standing.opening], ['Giren nakit', standing.cash_in], ['Geri alınan nakit', standing.cash_out], ['Kasada olması gereken', standing.expected],
        ['Havale / EFT (banka hesabından kontrol edin)', standing.transfers], ['Senet (kasadaki senetlerle karşılaştırın)', standing.notes]].map(([label, value], i) =>
        <div key={label} className="flex items-baseline justify-between gap-4"><dt>{label}</dt><dd className={i === 3 ? 'text-base font-semibold' : 'font-medium'}>{money.format(value)}</dd></div>)}
    </dl>}

    <form className="grid items-start gap-3 rounded-panel border border-line bg-surface p-4 sm:grid-cols-2" onSubmit={e => { e.preventDefault(); setMessage(''); setConfirming(true); }}>
      <Input label="Kasada sayılan para (₺)" {...amount} {...field('counted')} required />
      {last && <Input label="Teslim edilen para (₺)" help="Bankaya veya kurum sahibine verilen tutar. Kalanı yarına devreder." {...amount} max={form.counted || amount.max} {...field('handed')} />}
      {last && form.counted !== '' && <p role="status" className={'text-sm font-semibold tabular-nums sm:col-span-full ' + (gap ? 'text-danger' : 'text-emerald-700 in-[.scheme-dark]:text-emerald-300')}>{gapText(gap)}</p>}
      {last && <Input label={gap ? 'Farkın nedeni' : 'Not'} rows={2} maxLength={500} className="sm:col-span-full" required={Boolean(gap)} {...field('explanation')} />}
      <div className="sm:col-span-full"><Button type="submit" variant="primary">{last ? 'Gün sonunu kapat' : 'Kasayı başlat'}</Button></div>
    </form>

    {last && <section aria-label="Sayılmamış tahsilatlar" className="space-y-2">
      <div className="flex flex-wrap items-center justify-between gap-2"><h3 className="text-sm font-semibold">Bu sayıma girecek kayıtlar ({entries.length})</h3>
        <Button icon={Printer} onClick={() => window.print()}>Yazdır</Button></div>
      <Entries rows={entries} />
    </section>}
    {counts.length > 0 && <section aria-label="Geçmiş sayımlar" className="space-y-2">
      <h3 className="text-sm font-semibold">Geçmiş sayımlar</h3>
      <ul className="divide-y divide-line rounded-control border border-line bg-surface">{counts.map(count => <Count key={count.number} count={count} />)}</ul>
    </section>}
  </div>;
}

function Entries({ rows }) {
  if (!rows.length) return <p className="text-sm text-ink-muted">Kayıt yok.</p>;
  return <ul className="divide-y divide-line rounded-control border border-line bg-surface px-4 text-sm tabular-nums">{rows.map(row => <li key={row.id} className="flex flex-wrap items-baseline justify-between gap-x-4 gap-y-1 py-2.5">
    <span className="min-w-0 wrap-anywhere"><strong className="font-semibold">{row.student}</strong> · {row.installment_number}. taksit · {methods[row.method] || 'Yöntem yazılmamış'}{row.reference && ` · Belge ${row.reference}`}
      <span className="block text-ink-muted">{moment(row.created_at)}{row.actor && `, ${row.actor}`}{row.reason && ` · Geri alındı: ${row.reason}`}</span></span>
    <strong className={row.amount < 0 ? 'text-danger' : ''}>{money.format(row.amount)}</strong>
  </li>)}</ul>;
}

function Count({ count }) {
  const [open, setOpen] = useState(false);
  const [rows, setRows] = useState(null);
  const [error, setError] = useState('');
  const gap = Number(count.difference);
  useEffect(() => {
    if (!open || rows) return undefined;
    const controller = new AbortController();
    api.get(`${counting}/${count.number}`, { signal: controller.signal }).then(({ data }) => { if (!controller.signal.aborted) setRows(data); })
      .catch(() => { if (!controller.signal.aborted) setError('Kayıtlar alınamadı. Kapatıp yeniden açın.'); });
    return () => controller.abort();
  }, [open, rows, count.number]);
  return <li>
    <h4><button type="button" aria-expanded={open} onClick={() => { setOpen(!open); setError(''); }}
      className="print-keep focus-ring focus-visible:-outline-offset-2 flex w-full flex-wrap items-center gap-x-4 gap-y-1 p-4 text-left text-sm tabular-nums hover:bg-canvas">
      <span className="min-w-0 flex-1 basis-48"><strong className="font-semibold">{moment(count.created_at)}</strong><span className="block text-ink-muted">{count.actor}</span></span>
      {count.number === 1 ? <Badge>Başlangıç</Badge> : <Badge tone={gap ? 'bad' : 'good'}>{gapText(gap)}</Badge>}
      <span>Sayılan <strong>{money.format(count.counted)}</strong></span>
      <ChevronDown size={18} aria-hidden="true" className={'shrink-0 text-ink-muted ' + (open ? 'rotate-180' : '')} />
    </button></h4>
    {open && <div className="space-y-3 border-t border-line p-4 text-sm">
      {count.number > 1 && <p className="leading-6 tabular-nums">Önceki sayımdan kalan {money.format(count.opening)} · Giren nakit {money.format(count.cash_in)} · Geri alınan nakit {money.format(count.cash_out)} · Olması gereken {money.format(count.expected)} · Teslim edilen {money.format(count.handed_over)} · Ertesi güne kalan {money.format(count.left)} · Havale / EFT {money.format(count.transfers)} · Senet {money.format(count.notes)}</p>}
      {count.explanation && <p className="wrap-anywhere"><strong>{gap ? 'Farkın nedeni' : 'Not'}:</strong> {count.explanation}</p>}
      {error ? <p role="alert" className="font-medium text-danger">{error}</p> : !rows ? <Skeleton className="h-12" /> : count.number > 1 && <Entries rows={rows} />}
    </div>}
  </li>;
}
