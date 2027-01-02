import { useEffect, useState } from 'react';
import { LogOut, ShieldCheck } from 'lucide-react';
import Badge from '../components/Badge';
import Button from '../components/Button';
import ConfirmDialog from '../components/ConfirmDialog';
import EmptyState from '../components/EmptyState';
import Input from '../components/Input';
import Skeleton from '../components/Skeleton';
import api from '../services/api';
import { reasonOf } from '../services/schoolLanguage';

const groups = { signin: 'Giriş ve şifre', authority: 'Yetki ve hesap', data: 'Veri ve tahsilat', access: 'Reddedilen erişim ve dosya' };
const when = value => new Date(value).toLocaleString('tr-TR', { timeZone: 'Europe/Istanbul', dateStyle: 'short', timeStyle: 'short' });

export default function SecurityEvents({ me }) {
  const [params, setParams] = useState({});
  const [rows, setRows] = useState(null);
  const [error, setError] = useState('');
  const [attempt, setAttempt] = useState(0);
  const [closing, setClosing] = useState(null);
  const [message, setMessage] = useState('');

  useEffect(() => {
    const controller = new AbortController();
    setRows(null);
    setError('');
    api.get('/users/security-events', { params, signal: controller.signal }).then(({ data }) => setRows(data))
      .catch(err => { if (!controller.signal.aborted) setError(reasonOf(err, 'Olaylar alınamadı.')); });
    return () => controller.abort();
  }, [params, attempt]);

  const filter = (key, value) => setParams(old => ({ ...old, [key]: value || undefined }));

  return <section aria-labelledby="security-events" className="space-y-4">
    <div>
      <h2 id="security-events" className="text-lg font-semibold">Güvenlik olayları</h2>
      <p className="text-sm text-ink-muted">Şüpheli girişler, yetki değişiklikleri, indirmeler ve reddedilen işlemler. Kayıtlar değiştirilemez ve silinemez.</p>
    </div>
    <div className="grid gap-3 sm:grid-cols-3">
      <Input label="Göster" value={params.alarms ? 'alarms' : ''} onChange={e => filter('alarms', Boolean(e.target.value))}>
        <option value="">Bütün olaylar</option><option value="alarms">Yalnız uyarılar</option>
      </Input>
      <Input label="Konu" value={params.group || ''} onChange={e => filter('group', e.target.value)}>
        <option value="">Tümü</option>
        {Object.entries(groups).map(([key, title]) => <option key={key} value={key}>{title}</option>)}
      </Input>
      <Input label="Gün" type="date" value={params.day || ''} onChange={e => filter('day', e.target.value)} />
    </div>
    {message && <p role="status" className="text-sm font-medium">{message}</p>}
    {error ? <div role="alert" className="flex flex-wrap items-center gap-3 text-sm text-danger">{error}
      <Button onClick={() => setAttempt(n => n + 1)}>Yeniden dene</Button></div>
      : !rows ? <div role="status"><span className="sr-only">Olaylar yükleniyor…</span><Skeleton className="h-40" /></div>
      : !rows.length ? <EmptyState icon={ShieldCheck} title="Olay yok">Seçiminize uyan bir kayıt bulunmuyor.</EmptyState>
      : <ul className="divide-y divide-line">{rows.map(row =>
        <li key={row.id} className="flex flex-wrap items-start justify-between gap-x-4 gap-y-2 py-3 text-sm">
          <div className="min-w-0 space-y-1 break-words">
            <p className="flex flex-wrap items-center gap-2 font-medium">{row.title}{row.alarm && <Badge tone="bad">Uyarı</Badge>}</p>
            <p className="text-ink-muted">{[
              row.actor && 'Yapan: ' + row.actor, row.subject && 'Hesap: ' + row.subject,
              row.related && 'Öğrenci: ' + row.related, row.detail,
            ].filter(Boolean).join(' · ')}</p>
          </div>
          <div className="flex flex-wrap items-center gap-3">
            {row.alarm && row.subject_id && row.subject_id !== me?.id &&
              <Button icon={LogOut} aria-label={row.subject + ' oturumlarını kapat'} onClick={() => setClosing(row)}>Oturumlarını kapat</Button>}
            <time dateTime={row.created_at} className="tabular-nums text-ink-muted">{when(row.created_at)}</time>
          </div>
        </li>)}</ul>}
    {rows?.length === 100 && <p className="text-sm text-ink-muted">Son 100 olay gösteriliyor. Daha eskisi için gün seçin.</p>}
    <div className="rounded-panel border border-line p-4 text-sm">
      <h3 className="font-semibold">Şüpheli bir olayda ne yapmalı?</h3>
      <ol className="mt-2 list-decimal space-y-1 pl-5">
        <li>Hesabın sahibine sorun: Denemeyi kendisi mi yaptı?</li>
        <li>Yapmadıysa oturumlarını kapatın ve giriş sayfasındaki “Şifremi unuttum” ile şifresini yenilemesini isteyin.</li>
        <li>O saatten sonraki “Veri ve tahsilat” olaylarına bakın. Neyin görüldüğünü veya indirildiğini, kimlerin etkilendiğini yazın.</li>
        <li>Kişisel bilgiler başkasının eline geçtiyse öğrendikten sonra en geç 72 saat içinde Kişisel Verileri Koruma Kuruluna
          bildirin ve etkilenen kişilere haber verin.</li>
      </ol>
    </div>
    {closing && <ConfirmDialog title="Oturumlarını kapat" confirmLabel="Oturumlarını kapat" onClose={() => setClosing(null)}
      onConfirm={async () => {
        setMessage('');
        try { await api.delete(`/users/${closing.subject_id}/sessions`); }
        catch (err) {
          if (!err.response) throw err;
          return reasonOf(err, 'Oturumlar kapatılamadı.');
        }
      }}
      onDone={() => { setMessage(closing.subject + ' bütün cihazlardan çıkarıldı.'); setAttempt(n => n + 1); }}>
      <p>{closing.subject} bütün cihazlarda yeniden giriş yapmak zorunda kalır. Şifre değişmez. Başkası şifreyi biliyorsa hesap sahibi şifresini de yenilemeli.</p>
    </ConfirmDialog>}
  </section>;
}
