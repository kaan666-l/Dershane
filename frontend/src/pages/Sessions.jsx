import { useEffect, useState } from 'react';
import { Monitor, Smartphone } from 'lucide-react';
import Badge from '../components/Badge';
import Button from '../components/Button';
import ConfirmDialog from '../components/ConfirmDialog';
import api from '../services/api';
import { plainReason } from '../services/schoolLanguage';

const moment = value => new Date(value).toLocaleString('tr-TR', { timeZone: 'Europe/Istanbul', dateStyle: 'medium', timeStyle: 'short' });
const isPhone = device => /Mobil|iPhone|iPad|Android/.test(device);

// Kişinin kendi hesabının açık olduğu cihazlar.
export default function Sessions() {
  const [rows, setRows] = useState(null);
  const [failed, setFailed] = useState(false);
  const [closing, setClosing] = useState(null);
  const [attempt, setAttempt] = useState(0);

  useEffect(() => {
    const controller = new AbortController();
    api.get('/auth/sessions', { signal: controller.signal })
      .then(({ data }) => { setRows(data); setFailed(false); })
      .catch(() => { if (!controller.signal.aborted) setFailed(true); });
    return () => controller.abort();
  }, [attempt]);

  const ask = row => setClosing({
    title: row ? 'Cihazın oturumunu kapat' : 'Diğer cihazlardan çık',
    confirmLabel: row ? 'Oturumu kapat' : 'Diğerlerinden çık',
    children: row ? `${row.device} cihazındaki oturum hemen kapanır. O cihazda yeniden giriş yapılması gerekir.`
      : 'Bu cihaz dışındaki bütün oturumlar hemen kapanır.',
    onConfirm: async () => {
      try {
        await api.delete('/auth/sessions' + (row ? '/' + row.id : ''), { timeout: 10000 });
      } catch (err) {
        if (err.response?.status === 404) return; // Oturum bu sırada kapanmış, liste yenilenir.
        if (!(err.response?.status < 500)) throw err;
        return plainReason(err.response.data?.detail, err.response.status, 'Oturum kapatılamadı. Tekrar deneyin.');
      }
    },
    onDone: () => setAttempt(count => count + 1),
  });

  return <section className="space-y-3 border-t border-slate-500/30 pt-4 text-sm">
    <div className="flex flex-wrap items-center justify-between gap-2">
      <h2 className="text-base font-semibold">Açık oturumlar</h2>
      {rows?.length > 1 && <Button onClick={() => ask()}>Diğer cihazlardan çık</Button>}
    </div>
    <p>Hesabınızın açık olduğu cihazlar. Tanımadığınız bir cihaz görürseniz oturumunu kapatın ve şifrenizi yenileyin.</p>
    {failed && <p role="alert">Açık oturumlar alınamadı. <Button variant="quiet" onClick={() => setAttempt(count => count + 1)}>Tekrar dene</Button></p>}
    {!rows && !failed && <p>Yükleniyor…</p>}
    {rows && <ul className="divide-y divide-line">
      {rows.map(row => {
        const Icon = isPhone(row.device) ? Smartphone : Monitor;
        return <li key={row.id} className="flex flex-wrap items-center gap-3 py-3">
          <Icon size={18} aria-hidden="true" className="shrink-0 text-ink-muted" />
          <div className="min-w-0 flex-1 basis-48">
            <p className="font-semibold wrap-anywhere">{row.device} {row.current && <Badge>Bu cihaz</Badge>}</p>
            <p className="tabular-nums text-ink-muted">Son kullanım {moment(row.last_used_at)} · Giriş {moment(row.started_at)}</p>
          </div>
          {!row.current && <Button aria-label={`${row.device} oturumunu kapat, son kullanım ${moment(row.last_used_at)}`} onClick={() => ask(row)}>Oturumu kapat</Button>}
        </li>;
      })}
    </ul>}
    {closing && <ConfirmDialog {...closing} onClose={() => setClosing(null)} />}
  </section>;
}
