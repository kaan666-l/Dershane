import { useEffect, useRef, useState } from 'react';
import Badge from '../components/Badge';
import Button from '../components/Button';
import DataTable from '../components/DataTable';
import Input from '../components/Input';
import Skeleton from '../components/Skeleton';
import api from '../services/api';
import { reasonOf } from '../services/schoolLanguage';

const states = { given: ['Veli izin verdi', 'good'], student_only: ['Yalnız öğrenci izin verdi', 'warn'],
  refused: ['İzin yok', 'bad'], waiting: ['Yanıt bekleniyor', 'plain'] };
const dated = value => new Date(value).toLocaleDateString('tr-TR', { timeZone: 'Europe/Istanbul', dateStyle: 'medium' });
const columns = [
  { key: 'name', label: 'Öğrenci', value: row => row.name },
  { key: 'class', label: 'Sınıf', value: row => row.class_branch },
  { key: 'state', label: 'Durum', value: row => states[row.state][0], render: row => <Badge tone={states[row.state][1]}>{states[row.state][0]}</Badge> },
  { key: 'answers', label: 'Yanıtlar', value: row => row.answers.length, render: row => row.answers.length ? <ul className="space-y-1">
    {row.answers.map((answer, i) => <li key={i}>{answer.name}: {answer.given ? 'izin verdi' : 'izin vermedi'}, {dated(answer.answered_at)}
      {!answer.checked && ' · veli bağı kontrol edilmedi'}</li>)}</ul> : '—' },
];
const filters = [{ key: 'state', label: 'Durum', value: row => states[row.state][0], options: Object.values(states).map(([name]) => name) }];

// Müdür: açık rıza metinlerini yayımlar, yanıtları görür. Yayımlanan metin değişmez, yerine yenisi açılır.
export default function Consents() {
  const [items, setItems] = useState(null);
  const [open, setOpen] = useState(''); // 'new', 'see-…' veya 'end-…'
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const [message, setMessage] = useState('');
  const result = useRef(null);
  useEffect(() => {
    const controller = new AbortController();
    api.get('/consents/', { signal: controller.signal }).then(({ data }) => setItems(data))
      .catch(() => { if (!controller.signal.aborted) setError('Açık rıza metinleri alınamadı. Sayfayı yenileyin.'); });
    return () => controller.abort();
  }, []);

  function show(name) {
    setOpen(name);
    setError('');
    setMessage('');
  }
  async function save(request, done) {
    if (busy) return;
    setError('');
    setMessage('');
    setBusy(true);
    try {
      await request();
      setItems((await api.get('/consents/')).data);
      setOpen('');
      setMessage(done);
    } catch (err) {
      setError(reasonOf(err, 'Kayıt doğrulanamadı. Sayfayı yenileyip kontrol edin.'));
    } finally {
      setBusy(false);
      setTimeout(() => result.current?.focus());
    }
  }
  function publish(event) {
    event.preventDefault();
    const { title, text } = Object.fromEntries(new FormData(event.currentTarget));
    if (title.trim().length < 3 || text.trim().length < 20) {
      setError('Konuyu ve en az 20 harflik metni yazın.');
      return setTimeout(() => result.current?.focus());
    }
    save(() => api.post('/consents/', { title, text }), 'Metin yayımlandı. Öğrenciler ve yetkili veliler Profilim sayfasında yanıtlayabilir.');
  }

  return <section aria-labelledby="consents-title" className="space-y-4">
    <div className="flex flex-wrap items-center justify-between gap-3">
      <h2 id="consents-title" className="text-lg font-bold">Açık Rıza Metinleri</h2>
      {items && open !== 'new' && <Button onClick={() => show('new')}>Yeni metin</Button>}
    </div>
    <p className="max-w-3xl leading-6">Yalnız eğitim için gerekli olmayan bir iş için ekleyin. Örneğin fotoğrafın sosyal medyada paylaşılması.
      Ders, yoklama, ödev ve taksit kayıtları için açık rıza istenmez. Her konu için ayrı metin yazın.</p>
    {(error || message) && <p ref={result} tabIndex={-1} role={error ? 'alert' : 'status'} className={'focus-ring font-medium ' + (error ? 'text-danger' : '')}>{error || message}</p>}
    {!items && !error && <Skeleton className="h-24" />}
    {open === 'new' && <form onSubmit={publish} noValidate className="space-y-4 rounded-control border border-line p-4">
      <fieldset disabled={busy} className="min-w-0 space-y-4">
        <Input label="Konu" name="title" required maxLength={100} help="Örneğin: Etkinlik fotoğraflarının paylaşılması." />
        <Input label="Açık rıza metni" name="text" required rows={5} maxLength={3000}
          help="Hangi bilginin, ne için ve nerede kullanılacağını sade yazın. Yayımladıktan sonra değiştirilemez." />
      </fieldset>
      <div className="flex flex-wrap justify-end gap-2">
        <Button aria-disabled={busy} onClick={() => { if (!busy) show(''); }}>Vazgeç</Button>
        <Button type="submit" variant="primary" aria-disabled={busy}>{busy ? 'Yayımlanıyor…' : 'Yayımla'}</Button>
      </div>
    </form>}
    {items && !items.length && open !== 'new' && <p>Sorulan açık rıza yok.</p>}
    <ul className="divide-y divide-line">{items?.map(item => {
      const count = state => item.students.filter(row => row.state === state).length;
      return <li key={item.key} className="space-y-3 py-4">
        <div className="flex flex-wrap items-start justify-between gap-3">
          <div className="min-w-0 space-y-1">
            <h3 className="font-semibold wrap-anywhere">{item.title}</h3>
            <p className="flex flex-wrap items-center gap-2 text-ink-muted">
              <Badge tone={item.closed_at ? 'plain' : 'accent'}>{item.closed_at ? 'Artık sorulmuyor' : 'Soruluyor'}</Badge>
              {dated(item.created_at)}{item.closed_at && ' – ' + dated(item.closed_at)}</p>
            <p className="tabular-nums">{Object.entries(states).map(([key, [name]]) => `${name}: ${count(key)}`).join(' · ')}</p>
          </div>
          <div className="flex flex-wrap gap-2">
            <Button aria-expanded={open === 'see-' + item.key} aria-label={item.title + ' yanıtları'}
              onClick={() => show(open === 'see-' + item.key ? '' : 'see-' + item.key)}>{open === 'see-' + item.key ? 'Yanıtları gizle' : 'Yanıtları gör'}</Button>
            {!item.closed_at && <Button aria-label={item.title + ' metnini sormayı bırak'} onClick={() => show('end-' + item.key)}>Sormayı bırak</Button>}
          </div>
        </div>
        {open === 'end-' + item.key && <div className="space-y-3 rounded-control border border-line p-4">
          <p className="leading-6">Metin artık kimseye sorulmaz ve yanıtlar değiştirilemez. Bu konuda verilen izinlere dayanarak işlem yapmayı da bırakın.
            Metin ve yanıtlar kanıt olarak burada kalır.</p>
          <div className="flex flex-wrap justify-end gap-2">
            <Button aria-disabled={busy} onClick={() => { if (!busy) show(''); }}>Vazgeç</Button>
            <Button variant="primary" aria-disabled={busy} onClick={() => save(() => api.delete('/consents/' + item.key), 'Metin artık sorulmuyor.')}>
              {busy ? 'Kaydediliyor…' : 'Evet, sormayı bırak'}</Button>
          </div>
        </div>}
        {open === 'see-' + item.key && <div className="space-y-4">
          <p className="max-w-3xl whitespace-pre-line rounded-control bg-canvas p-4 leading-6 wrap-anywhere">{item.text}</p>
          <p className="leading-6">18 yaşından küçük öğrencide velinin izni gerekir. Biri izin vermediyse sonuç “İzin yok” olur.</p>
          <DataTable label={item.title + ' yanıtları'} rows={item.students.map(row => ({ ...row, id: row.student_id }))} columns={columns} filters={filters}
            searchLabel="Öğrenci ara" searchText={row => [row.name, row.class_branch].join(' ')} emptyText="Aktif öğrenci eklenince burada görünür." />
        </div>}
      </li>;
    })}</ul>
  </section>;
}
