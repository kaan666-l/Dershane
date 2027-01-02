import { useEffect, useState } from 'react';
import Badge from '../components/Badge';
import Button from '../components/Button';
import DataTable from '../components/DataTable';
import Skeleton from '../components/Skeleton';
import api from '../services/api';
import { stamp } from '../services/schoolLanguage';

const channels = { mail: 'E-posta', push: 'Mobil bildirim' };

// Uygulamanın dışına giden iletilerin durumu. Gösterilen her sayı sunucudaki kayıttan gelir.
export default function Deliveries() {
  const [data, setData] = useState(null);
  const [turn, setTurn] = useState(0);
  useEffect(() => {
    const controller = new AbortController();
    setData(null);
    api.get('/tenants/me/deliveries', { signal: controller.signal }).then(res => setData(res.data))
      .catch(() => { if (!controller.signal.aborted) setData(false); });
    return () => controller.abort();
  }, [turn]);

  const states = data && [
    ['Kurum e-postaları', data.mail, data.mail ? 'Açık' : 'Kapalı',
      data.mail ? 'Eksik ödev ve güvenlik uyarıları e-postayla da gider.' : 'Gönderim hesabı hazır değil. İletiler yalnız uygulama içinde görünür.'],
    ['Şifre yenileme kodu', data.codes, data.codes ? 'E-postayla gider' : 'Kapalı',
      data.codes ? 'Kişi giriş sayfasından kendisi ister.' : 'E-postayla gidemez. Şifresini unutana kişi listesinden giriş kodu verin.'],
    ['Mobil bildirim', data.push === 'open', { open: 'Açık', closed: 'Kapalı', unready: 'Hazır değil' }[data.push],
      { open: 'Bildirimler kayıtlı telefonlara da gider.', closed: 'Veri envanteri bölümünden açılır.',
        unready: 'Kurum açtı ama sunucuda hazır değil. Sistem yöneticinizle görüşün.' }[data.push]],
  ];

  return <section aria-labelledby="deliveries-title" className="space-y-4 border-t border-line pt-5">
    <div className="flex flex-wrap items-center justify-between gap-2">
      <h3 id="deliveries-title" className="font-bold">Gönderim durumu</h3>
      <Button onClick={() => setTurn(turn + 1)}>Yenile</Button>
    </div>
    {data === null ? <Skeleton className="h-32" /> : !data ? <p role="alert" className="font-medium text-danger">Gönderim durumu alınamadı. Yenileyin.</p> : <>
      <ul className="divide-y divide-line">{states.map(([name, good, label, help]) =>
        <li key={name} className="flex flex-wrap items-start justify-between gap-x-4 gap-y-1 py-3">
          <span className="min-w-0"><strong className="font-semibold">{name}</strong><span className="block text-sm text-ink-muted">{help}</span></span>
          <Badge tone={good ? 'good' : 'plain'}>{label}</Badge>
        </li>)}</ul>
      <p className="tabular-nums">{'Son 30 günde ' + data.sent.toLocaleString('tr-TR') + ' ileti gönderildi, '
        + (data.failed.length ? data.failed.length + (data.failed.length === 100 ? ' veya daha fazla' : '') + ' ileti teslim edilemedi.' : 'teslim edilemeyen ileti yok.')}</p>
      {data.failed.length > 0 && <DataTable label="Teslim edilemeyen iletiler" rows={data.failed} searchLabel="Kişi veya ileti ara"
        searchText={row => row.person + ' ' + row.title} emptyText="Teslim edilemeyen ileti yok."
        columns={[
          { key: 'person', label: 'Kime', value: row => row.person },
          { key: 'title', label: 'İleti', value: row => row.title },
          { key: 'channel', label: 'Kanal', className: 'whitespace-nowrap', value: row => channels[row.channel] },
          { key: 'created_at', label: 'Ne zaman', className: 'whitespace-nowrap tabular-nums', value: row => row.created_at, render: row => stamp(row.created_at) },
          { key: 'reason', label: 'Neden', value: row => row.reason },
        ]} />}
      <p className="text-sm text-ink-muted">Kabul edilen bir e-posta sonradan geri dönebilir. Geri dönen iletiler gönderen hesabın gelen kutusuna düşer.</p>
    </>}
  </section>;
}
