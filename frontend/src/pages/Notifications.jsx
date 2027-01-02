import { useEffect, useRef, useState } from 'react';
import { BellOff, Check, CheckCheck, RefreshCw, TriangleAlert } from 'lucide-react';
import api from '../services/api';
import Badge from '../components/Badge';
import Button from '../components/Button';
import EmptyState from '../components/EmptyState';
import Skeleton from '../components/Skeleton';
import { plainText } from '../services/schoolLanguage';

const size = 20;
// Yanıtsız istek ekranı en çok bu kadar bekletir (ms).
const timeout = 10000;

export default function Notifications() {
  const [query, setQuery] = useState({ unread: false, offset: 0, saved: false });
  const { unread, offset } = query;
  const [rows, setRows] = useState(null);
  const [error, setError] = useState('');
  const [saving, setSaving] = useState(false);
  const heading = useRef(null);
  const list = useRef(null);
  const focusAt = useRef(null);
  const loading = !rows && !error;

  useEffect(() => {
    const controller = new AbortController();
    const params = { offset: query.offset, limit: size + 1, unread_only: query.unread };
    api.get('/notifications/', { params, timeout, signal: controller.signal }).then(({ data }) => {
      if (controller.signal.aborted) return;
      if (!data.length && query.offset) setQuery({ ...query, offset: 0 });
      else {
        setRows(data);
        setSaving(false);
      }
    }).catch(() => {
      if (controller.signal.aborted) return;
      setRows(null);
      setError('load');
      setSaving(false);
    });
    return () => controller.abort();
  }, [query]);

  // Basılan düğme listeyle birlikte kalkabilir. Odak aynı sıradaki kayda, yoksa başlığa döner.
  useEffect(() => {
    if (loading || saving || focusAt.current === null) return;
    const items = list.current?.children;
    const target = items?.[Math.min(focusAt.current, items.length - 1)] || heading.current;
    focusAt.current = null;
    if (document.activeElement === document.body) target.focus();
  }, [rows, loading, saving]);

  function show(next) {
    focusAt.current = -1;
    setRows(null);
    setError('');
    setQuery({ ...query, saved: false, ...next });
  }

  async function mark(id, index = -1) {
    focusAt.current = index;
    setError('');
    setSaving(true);
    try {
      await api.patch(id ? '/notifications/' + id + '/read' : '/notifications/read-all', undefined, { timeout });
      setQuery({ ...query, saved: true, offset: id ? offset : 0 });
    } catch (failure) {
      // Yalnız 4xx kesin ret demektir. Diğerlerinde sunucu kaydı işlemiş olabilir, istek yinelenmez.
      setError(failure.response?.status < 500 ? 'save' : 'unknown');
      setSaving(false);
    }
  }

  return <fieldset disabled={saving} aria-busy={loading || saving} className="mx-auto min-w-0 max-w-4xl space-y-4 text-ink">
    <div className="flex flex-wrap items-center gap-2">
      <h1 ref={heading} tabIndex={-1} className="focus-ring w-full text-title sm:mr-auto sm:w-auto">Bildirimler</h1>
      <Button icon={RefreshCw} onClick={() => show()}>Yenile</Button>
      <Button variant="primary" icon={CheckCheck} disabled={!rows?.length} onClick={() => mark()}>Tümünü okundu işaretle</Button>
    </div>
    <div role="group" aria-label="Bildirim filtresi" className="flex gap-5 border-b border-line text-sm font-medium print:hidden">
      {[['Tümü', false], ['Okunmamış', true]].map(([label, value]) => <button key={label} type="button" aria-pressed={unread === value}
        className="focus-ring -mb-px border-b-2 border-transparent px-1 py-2 text-ink-muted enabled:hover:text-ink aria-pressed:border-accent-text aria-pressed:text-ink"
        onClick={() => show({ unread: value, offset: 0 })}>{label}</button>)}
    </div>
    <p role="status" className="sr-only">{loading && 'Bildirimler yükleniyor…'}</p>
    {['save', 'unknown'].includes(error) && <p role="alert" className="flex items-center gap-2 text-sm font-medium text-danger">
      <TriangleAlert size={16} className="shrink-0" />{error === 'save' ? 'Bildirim durumu kaydedilemedi. Tekrar deneyin.'
        : 'Kayıt sonucu doğrulanamadı, değişiklik kaydedilmiş olabilir. Yenile düğmesine basıp listeyi kontrol edin.'}
    </p>}
    {error === 'load' && <EmptyState role="alert" icon={TriangleAlert} title="Bildirimler yüklenemedi"
      action={<Button onClick={() => show()}>Tekrar dene</Button>}>
      {query.saved ? 'Değişiklik kaydedildi ancak liste yenilenemedi. Tekrar deneyin.' : 'Bağlantınızı kontrol edip tekrar deneyin.'}
    </EmptyState>}
    {loading && <div className="divide-y divide-line rounded-panel border border-line bg-surface">
      {[1, 2, 3, 4, 5].map(n => <div key={n} className="space-y-3 p-4 sm:px-5">
        <div className="flex justify-between gap-6"><Skeleton className="h-5 w-2/5" /><Skeleton className="h-5 w-28" /></div>
        <Skeleton className="h-4 w-4/5" />
      </div>)}
    </div>}
    {rows?.length === 0 && (unread
      ? <EmptyState icon={BellOff} title="Okunmamış bildirim yok"
        action={<Button onClick={() => show({ unread: false, offset: 0 })}>Tüm bildirimleri göster</Button>}>
        Okuduğunuz bildirimler Tümü listesinde durur.
      </EmptyState>
      : <EmptyState icon={BellOff} title="Henüz bildirim yok">Ödev, etüt ve görüşme bildirimleriniz burada listelenir.</EmptyState>)}
    {rows?.length > 0 && <ul ref={list} className="divide-y divide-line rounded-panel border border-line bg-surface">
      {rows.slice(0, size).map((n, index) => <li key={n.id} tabIndex={-1} className="focus-ring p-4 sm:flex sm:gap-6 sm:px-5">
        <div className="min-w-0 flex-1 space-y-1">
          <h2 className={'break-words ' + (n.is_read ? 'font-medium' : 'font-semibold')}>{!n.is_read && <><Badge>Okunmamış</Badge> </>}{plainText(n.title)}</h2>
          <p className="whitespace-pre-wrap break-words text-sm leading-6 text-ink-muted">{plainText(n.message)}</p>
        </div>
        <div className="mt-2 flex min-h-9 shrink-0 items-center justify-between gap-2 [&>button]:-mr-3 sm:mt-0 sm:flex-col sm:items-end sm:justify-start">
          <time dateTime={n.created_at} className="text-sm tabular-nums text-ink-muted">{new Date(n.created_at).toLocaleString('tr-TR', {
            timeZone: 'Europe/Istanbul', dateStyle: 'medium', timeStyle: 'short',
          })}</time>
          {!n.is_read && <Button variant="quiet" icon={Check} onClick={() => mark(n.id, index)}>Okundu işaretle</Button>}
        </div>
      </li>)}
    </ul>}
    {rows && (offset > 0 || rows.length > size) && <nav aria-label="Bildirim sayfaları" className="flex items-center justify-between gap-2 text-sm">
      <Button disabled={!offset} onClick={() => show({ offset: offset - size })}>Önceki</Button>
      <span className="tabular-nums text-ink-muted">Sayfa {offset / size + 1}</span>
      <Button disabled={rows.length <= size} onClick={() => show({ offset: offset + size })}>Sonraki</Button>
    </nav>}
  </fieldset>;
}
