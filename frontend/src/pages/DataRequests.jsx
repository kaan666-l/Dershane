import { useEffect, useRef, useState } from 'react';
import Badge from '../components/Badge';
import Button from '../components/Button';
import DataTable from '../components/DataTable';
import Input from '../components/Input';
import Skeleton from '../components/Skeleton';
import api from '../services/api';
import { formatDay, today } from '../services/calendarLayout';
import { deadline, kinds, results } from '../services/dataRequests';
import { reasonOf } from '../services/schoolLanguage';

const roles = { MUDUR: 'Müdür', OGRETMEN: 'Öğretmen', REHBERLIKCI: 'Rehberlikçi', OGRENCI_KOCU: 'Öğrenci koçu', OGRENCI: 'Öğrenci', VELI: 'Veli' };
const checks = { document: 'Kimlik belgesini gördüm', registered: 'Kayıtlı telefonundan veya e-postasından doğruladım' };
const dated = value => new Date(value).toLocaleDateString('tr-TR', { timeZone: 'Europe/Istanbul', dateStyle: 'medium' });
const tick = 'focus-ring mt-0.5 size-4 shrink-0 accent-accent';
const columns = [
  { key: 'person', label: 'Kişi', value: row => row.person },
  { key: 'kind', label: 'Konu', value: row => kinds[row.kind][1] },
  { key: 'received', label: 'Geldiği gün', className: 'tabular-nums', value: row => row.received_on, render: row => formatDay(row.received_on) },
  { key: 'state', label: 'Sonuç', value: row => results[row.state][0], render: row => <Badge tone={results[row.state][1]}>{results[row.state][0]}</Badge> },
  { key: 'answer', label: 'Yanıt', value: row => row.answer, render: row => <span className="wrap-anywhere">{row.answer || 'Kişinin verileriyle birlikte silindi'}
    <span className="block text-ink-muted">{dated(row.closed_at)} · {row.closed_by}</span></span> },
];

function Paper({ busy, onSubmit, onCancel }) {
  const [people, setPeople] = useState(null);
  const [kind, setKind] = useState('access');
  useEffect(() => {
    const controller = new AbortController();
    api.get('/users/', { signal: controller.signal }).then(({ data }) => setPeople(data.filter(person => !person.erased)))
      .catch(() => { if (!controller.signal.aborted) setPeople(false); });
    return () => controller.abort();
  }, []);
  if (people === null) return <Skeleton className="h-40" />;
  if (!people) return <p role="alert" className="font-medium text-danger">Kişi listesi alınamadı. Sayfayı yenileyin.</p>;
  return <form onSubmit={onSubmit} className="space-y-4 rounded-control border border-line p-4">
    <fieldset disabled={busy} className="grid min-w-0 gap-4 sm:grid-cols-2">
      <Input label="Kimin verisi" name="person_id" required defaultValue="">
        <option value="" disabled>Kişiyi seçin</option>
        {Object.entries(roles).map(([role, name]) => <optgroup key={role} label={name}>{people.filter(person => person.role === role)
          .map(person => <option key={person.id} value={person.id}>{person.first_name} {person.last_name}{person.class_branch && ' · ' + person.class_branch}</option>)}</optgroup>)}
      </Input>
      <Input label="Başvuran başka biriyse adı" name="requester_name" maxLength={120} help="Örneğin veli veya vekil. Kişinin kendisiyse boş bırakın." />
      <Input label="Konu" name="kind" value={kind} onChange={event => setKind(event.target.value)}>
        {Object.entries(kinds).map(([key, [, name]]) => <option key={key} value={key}>{name}</option>)}
      </Input>
      <Input label="Başvurunun geldiği gün" name="received_on" type="date" required max={today()} defaultValue={today()} help="30 günlük süre bu günden başlar." />
      <Input className="sm:col-span-2" label="Açıklama" name="detail" rows={2} maxLength={1000} minLength={10} required={['correct', 'object'].includes(kind)} />
    </fieldset>
    <div className="flex flex-wrap justify-end gap-2">
      <Button aria-disabled={busy} onClick={onCancel}>Vazgeç</Button>
      <Button type="submit" variant="primary" aria-disabled={busy}>{busy ? 'Kaydediliyor…' : 'Başvuruyu kaydet'}</Button>
    </div>
  </form>;
}

// Silmeden önce ne silineceği, neyin neden kalacağı ve varsa engel gösterilir.
function Erase({ item, busy, onConfirm }) {
  const [plan, setPlan] = useState(null);
  const [error, setError] = useState('');
  const [parents, setParents] = useState(true);
  const [sure, setSure] = useState(false);
  useEffect(() => {
    const controller = new AbortController();
    api.get(`/data-requests/${item.id}/plan`, { signal: controller.signal }).then(({ data }) => setPlan(data))
      .catch(err => { if (!controller.signal.aborted) setError(reasonOf(err, 'Silinecekler hesaplanamadı. Sayfayı yenileyin.')); });
    return () => controller.abort();
  }, [item.id]);
  if (error) return <p role="alert" className="font-medium text-danger">{error}</p>;
  if (!plan) return <Skeleton className="h-32" />;
  if (plan.obstacles.length) return <div className="space-y-2">
    <p className="font-medium">Silmeden önce yapılacaklar</p>
    <ul className="list-disc space-y-1 pl-5 leading-6">{plan.obstacles.map(text => <li key={text}>{text}</li>)}</ul>
  </div>;
  const held = plan.steps.filter(step => step.rows);
  return <div className="space-y-4">
    <dl className="divide-y divide-line">
      <div className="flex flex-wrap justify-between gap-2 py-2"><dt>{plan.keeps_name ? 'İletişim bilgileri, sınıf ve giriş' : 'Ad, iletişim bilgileri, sınıf ve giriş'}</dt><dd className="font-medium">Silinecek</dd></div>
      {held.map(step => <div key={step.part} className="flex flex-wrap justify-between gap-2 py-2">
        <dt>{step.title} <span className="tabular-nums text-ink-muted">({step.rows} kayıt)</span></dt>
        <dd className="font-medium tabular-nums">{step.keep_until ? formatDay(step.keep_until) + ' gününe kadar saklanacak' : 'Silinecek'}</dd>
      </div>)}
    </dl>
    {plan.keeps_name && <p className="leading-6">Saklanan kayıtların kime ait olduğu belli olsun diye ad da o güne kadar kalır.</p>}
    <p className="leading-6">İşlem geçmişi silinemez, ancak ad silinince orada “Silinen kişi” yazar. Yedeklerdeki kopya, yedek süresi dolunca silinir.</p>
    {plan.parents.length > 0 && <label className="flex items-start gap-2 leading-6"><input type="checkbox" className={tick} checked={parents} onChange={event => setParents(event.target.checked)} />
      <span>Kurumda başka öğrencisi olmayan velinin verileri de silinsin: <strong>{plan.parents.join(', ')}</strong></span></label>}
    {plan.reach.length > 0 && <p className="leading-6">Silme bitince hesap kapanır. Yanıtı iletmek için şimdi not alın: <strong className="wrap-anywhere">{plan.reach.join(' · ')}</strong></p>}
    {sure ? <div className="space-y-3 rounded-control border border-danger p-4">
      <p className="font-medium">{plan.name} için bu işlem geri alınamaz. Veriler silinsin mi?</p>
      <div className="flex flex-wrap justify-end gap-2">
        <Button aria-disabled={busy} onClick={() => { if (!busy) setSure(false); }}>Vazgeç</Button>
        <Button variant="primary" aria-disabled={busy} onClick={() => onConfirm({ accepted: true, parents: parents && plan.parents.length > 0 })}>
          {busy ? 'Siliniyor…' : 'Evet, kalıcı olarak sil'}</Button>
      </div>
    </div> : <Button variant="primary" onClick={() => setSure(true)}>Verileri sil ve başvuruyu sonuçlandır</Button>}
  </div>;
}

function Request({ item, busy, save, fail }) {
  const [refusing, setRefusing] = useState(false);
  const path = '/data-requests/' + item.id;
  const conclude = data => save(() => api.put(path + '/conclusion', data), data.accepted
    ? item.kind === 'erase' ? 'Veriler silindi. Yanıt aşağıdaki listede, başvurana iletin.' : 'Başvuru yanıtlandı.' : 'Başvuru gerekçesiyle kapatıldı.', { erased: data.accepted && item.kind === 'erase' });
  async function download() {
    try {
      const { data } = await api.get(path + '/copy', { responseType: 'blob' });
      const link = document.createElement('a');
      link.href = URL.createObjectURL(data);
      link.download = 'veri-kopyasi.xlsx';
      link.click();
      setTimeout(() => URL.revokeObjectURL(link.href), 1000);
    } catch { fail('Veri kopyası indirilemedi. Sayfayı yenileyip yeniden deneyin.'); }
  }
  const answerForm = accepted => <form key={String(accepted)} className="space-y-3" onSubmit={event => {
    event.preventDefault();
    conclude({ accepted, answer: new FormData(event.currentTarget).get('answer') });
  }}>
    <Input label={accepted ? 'Başvurana verilen yanıt' : 'Kabul edilmeme gerekçesi'} name="answer" rows={3} required minLength={10} maxLength={1000} readOnly={busy}
      help={item.from_account ? 'Başvuran bu metni Profilim sayfasında okur.' : 'Bu metni başvurana yazılı olarak da iletin.'} />
    <div className="flex justify-end"><Button type="submit" variant="primary" aria-disabled={busy}>{busy ? 'Kaydediliyor…' : accepted ? 'Yanıtla ve kapat' : 'Gerekçeyle kapat'}</Button></div>
  </form>;
  return <div className="space-y-4 rounded-control border border-line p-4">
    {item.detail && <p className="max-w-3xl whitespace-pre-line leading-6 wrap-anywhere">{item.detail}</p>}
    <p>{item.verified_at ? 'Kimlik: ' + (item.verified_how === 'account' ? 'başvuru kişinin kendi hesabından geldi.' : `${checks[item.verified_how].toLocaleLowerCase('tr')}, ${item.verified_by}, ${dated(item.verified_at)}.`)
      : 'Kimlik henüz kontrol edilmedi. Kontrol edilmeden bilgi verilmez ve veri silinmez.'}</p>
    {refusing ? answerForm(false) : !item.verified_at ? <form className="flex flex-wrap items-end gap-3" onSubmit={event => {
      event.preventDefault();
      const how = new FormData(event.currentTarget).get('how');
      save(() => api.put(path + '/identity', { how }), 'Kimlik kontrolü kaydedildi.', { stay: true });
    }}>
      <Input label="Nasıl kontrol ettiniz?" name="how" required defaultValue=""><option value="" disabled>Seçin</option>
        {Object.entries(checks).map(([key, name]) => <option key={key} value={key}>{name}</option>)}</Input>
      <Button type="submit" variant="primary" aria-disabled={busy}>Kontrol ettim</Button>
    </form> : item.kind === 'erase' ? <Erase item={item} busy={busy} onConfirm={conclude} /> : <>
      {item.kind === 'access' && <div className="space-y-2">
        <Button onClick={download}>Veri kopyasını indir (Excel)</Button>
        <p className="max-w-3xl leading-6">Kopyada öğretmen notları da vardır. Vermeden önce okuyun. Yalnız kimliğini kontrol ettiğiniz kişiye elden veya kayıtlı adresine verin.
          {item.role === 'OGRENCI' && item.requester && ' Ders veya ödeme bilgisini görme yetkisi olmayan veliye o bölümleri vermeyin.'}</p>
      </div>}
      {item.kind === 'correct' && <p className="leading-6">Önce kaydı düzeltin, sonra ne yaptığınızı yazın.</p>}
      {answerForm(true)}
    </>}
    <Button variant="quiet" aria-disabled={busy} onClick={() => { if (!busy) setRefusing(!refusing); }}>{refusing ? 'Kabul etmeye dön' : 'Başvuruyu kabul etmiyorum'}</Button>
  </div>;
}

function Expired({ items, busy, save }) {
  const [open, setOpen] = useState('');
  return <section aria-labelledby="expired-title" className="space-y-3 border-t border-line pt-4">
    <h3 id="expired-title" className="font-semibold">Saklama süresi dolanlar</h3>
    <p className="max-w-3xl leading-6">Süreleri Veri envanteri bölümünde siz belirlersiniz. Süresi belirlenmeyen kayıt burada görünmez. Bu listeyi en geç üç ayda bir boşaltın.</p>
    {!items.length && <p>Süresi dolan kayıt yok.</p>}
    <ul className="divide-y divide-line">{items.map(person => <li key={person.person_id} className="space-y-3 py-3">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <p className="min-w-0"><strong className="wrap-anywhere">{person.name}</strong> · {roles[person.role]}
          <span className="block text-ink-muted">Ayrıldığı gün {dated(person.left_at)} · {person.parts.map(part => part.title).join(', ')}</span></p>
        {open !== person.person_id && <Button aria-label={person.name + ' için süresi dolanları sil'} onClick={() => setOpen(person.person_id)}>Süresi dolanları sil</Button>}
      </div>
      {open === person.person_id && <div className="space-y-3 rounded-control border border-danger p-4">
        <p>{person.parts.map(part => part.title).join(', ')} kalıcı olarak silinecek. Bu işlem geri alınamaz.</p>
        <div className="flex flex-wrap justify-end gap-2">
          <Button aria-disabled={busy} onClick={() => { if (!busy) setOpen(''); }}>Vazgeç</Button>
          <Button variant="primary" aria-disabled={busy} onClick={() => save(() => api.delete('/data-requests/expired/' + person.person_id), 'Süresi dolan kayıtlar silindi.', { erased: true })}>
            {busy ? 'Siliniyor…' : 'Evet, kalıcı olarak sil'}</Button>
        </div>
      </div>}
    </li>)}</ul>
  </section>;
}

// Müdür: kişisel veri başvurularını süresi içinde yanıtlar, saklama süresi dolan kayıtları siler.
export default function DataRequests({ onErased }) {
  const [data, setData] = useState(null);
  const [open, setOpen] = useState(''); // 'new' veya başvurunun kimliği
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const [message, setMessage] = useState('');
  const result = useRef(null);
  const load = signal => Promise.all(['', 'expired'].map(path => api.get('/data-requests/' + path, { signal })))
    .then(([items, expired]) => setData({ items: items.data, expired: expired.data }));
  useEffect(() => {
    const controller = new AbortController();
    load(controller.signal).catch(() => { if (!controller.signal.aborted) setError('Başvurular alınamadı. Sayfayı yenileyin.'); });
    return () => controller.abort();
  }, []);

  function show(name) {
    setOpen(name);
    setError('');
    setMessage('');
  }
  function fail(text) {
    setMessage('');
    setError(text);
    setTimeout(() => result.current?.focus());
  }
  async function save(request, done, { stay, erased } = {}) {
    if (busy) return;
    setError('');
    setMessage('');
    setBusy(true);
    try {
      await request();
      await load();
      if (!stay) setOpen('');
      if (erased) onErased();
      setMessage(done);
      setTimeout(() => result.current?.focus());
    } catch (err) {
      fail(reasonOf(err, 'Kayıt doğrulanamadı. Sayfayı yenileyip kontrol edin.'));
    } finally {
      setBusy(false);
    }
  }
  const waiting = data?.items.filter(item => item.state === 'open') || [];
  const closed = data?.items.filter(item => item.state !== 'open') || [];

  return <section aria-labelledby="requests-title" className="space-y-4">
    <div className="flex flex-wrap items-center justify-between gap-3">
      <h2 id="requests-title" className="text-lg font-bold">Kişisel Veri Başvuruları</h2>
      {data && open !== 'new' && <Button onClick={() => show('new')}>Kâğıt başvuru ekle</Button>}
    </div>
    <p className="max-w-3xl leading-6">Öğrenci, veli ve personel kendi bilgilerini sorabilir, düzeltilmesini veya silinmesini isteyebilir.
      Her başvuru en geç 30 gün içinde ücretsiz yanıtlanır.</p>
    {(error || message) && <p ref={result} tabIndex={-1} role={error ? 'alert' : 'status'} className={'focus-ring font-medium ' + (error ? 'text-danger' : '')}>{error || message}</p>}
    {!data && !error && <Skeleton className="h-24" />}
    {open === 'new' && <Paper busy={busy} onCancel={() => { if (!busy) show(''); }} onSubmit={event => {
      event.preventDefault();
      const form = Object.fromEntries(new FormData(event.currentTarget));
      save(() => api.post('/data-requests/', form), 'Başvuru kaydedildi. Şimdi başvuranın kimliğini kontrol edin.');
    }} />}
    {data && !waiting.length && <p>Yanıt bekleyen başvuru yok.</p>}
    <ul className="divide-y divide-line">{waiting.map(item => {
      const due = deadline(item.due_on, today());
      return <li key={item.id} className="space-y-3 py-4">
        <div className="flex flex-wrap items-start justify-between gap-3">
          <div className="min-w-0 space-y-1">
            <h3 className="font-semibold wrap-anywhere">{kinds[item.kind][1]} · {item.person}</h3>
            <p className="flex flex-wrap items-center gap-2"><Badge tone={due.tone}>{due.text}</Badge>
              <span className="text-ink-muted">{roles[item.role]}{item.requester && ' · başvuran ' + item.requester}</span></p>
          </div>
          <Button aria-expanded={open === item.id} aria-label={`${kinds[item.kind][1]}, ${item.person}: ${open === item.id ? 'kapat' : 'incele'}`}
            onClick={() => show(open === item.id ? '' : item.id)}>{open === item.id ? 'Kapat' : 'İncele'}</Button>
        </div>
        {open === item.id && <Request item={item} busy={busy} save={save} fail={fail} />}
      </li>;
    })}</ul>
    {closed.length > 0 && <section aria-labelledby="closed-title" className="space-y-3 border-t border-line pt-4">
      <h3 id="closed-title" className="font-semibold">Sonuçlanan başvurular</h3>
      <DataTable label="Sonuçlanan başvurular" rows={closed} columns={columns} searchLabel="Kişi ara" searchText={row => row.person} emptyText="Aramanıza uyan başvuru yok." />
    </section>}
    {data && <Expired items={data.expired} busy={busy} save={save} />}
  </section>;
}
