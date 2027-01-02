import { useEffect, useRef, useState } from 'react';
import Badge from '../components/Badge';
import Button from '../components/Button';
import Input from '../components/Input';
import Skeleton from '../components/Skeleton';
import api from '../services/api';
import { formatDay } from '../services/calendarLayout';
import { kinds, results } from '../services/dataRequests';
import { reasonOf } from '../services/schoolLanguage';

const dated = value => new Date(value).toLocaleString('tr-TR', { timeZone: 'Europe/Istanbul', dateStyle: 'medium', timeStyle: 'short' });

// Aydınlatma yalnız okunur. Rıza istemez, geri alınmaz ve açık rızayla aynı bölümde durmaz.
export function Notice({ onRead }) {
  const [state, setState] = useState(null);
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);
  useEffect(() => {
    const controller = new AbortController();
    api.get('/users/me/privacy', { signal: controller.signal }).then(({ data }) => setState(data))
      .catch(() => { if (!controller.signal.aborted) setError('Aydınlatma metni alınamadı. Sayfayı yenileyin.'); });
    return () => controller.abort();
  }, []);

  async function read() {
    if (busy) return;
    setError('');
    setBusy(true);
    try {
      const { data } = await api.post('/users/me/privacy', { version: state.version });
      setState(data);
      onRead();
    } catch (err) {
      setError(reasonOf(err, 'Kaydedilemedi. Sayfayı yenileyip yeniden deneyin.'));
    } finally {
      setBusy(false);
    }
  }

  return <section aria-labelledby="notice-title" className="space-y-3 border-t border-line pt-4 text-sm">
    <h2 id="notice-title" className="text-base font-semibold">Aydınlatma metni (KVKK)</h2>
    {error && <p role="alert" className="font-medium text-danger">{error}</p>}
    {!state ? !error && <Skeleton className="h-24" /> : <>
      <p className="tabular-nums text-ink-muted">Sürüm {state.label}{state.effective && ' · ' + state.effective.split('-').reverse().join('.')}</p>
      <p className="max-w-3xl whitespace-pre-line leading-6 wrap-anywhere">{state.notice}</p>
      {state.retention && <p className="wrap-anywhere">Saklama süresi · {state.retention}</p>}
      {state.accepted ? <p role="status">Okuduğunuz kaydedildi · {dated(state.changed_at)}</p>
        : <Button variant="primary" aria-disabled={busy} onClick={read}>{busy ? 'Kaydediliyor…' : 'Okudum, bilgi edindim'}</Button>}
    </>}
  </section>;
}

export function MyConsents({ student }) {
  const [items, setItems] = useState(null);
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);
  const problem = useRef(null);
  useEffect(() => {
    const controller = new AbortController();
    api.get('/consents/mine', { signal: controller.signal }).then(({ data }) => setItems(data))
      .catch(() => { if (!controller.signal.aborted) setError('Açık rıza metinleri alınamadı. Sayfayı yenileyin.'); });
    return () => controller.abort();
  }, []);

  async function answer(key, student_id, given) {
    if (busy) return;
    setError('');
    setBusy(true);
    try {
      setItems((await api.put(`/consents/${key}/answer`, { student_id, given })).data);
    } catch (err) {
      setError(reasonOf(err, 'Yanıtınız kaydedilemedi. Sayfayı yenileyip yeniden deneyin.'));
      setTimeout(() => problem.current?.focus());
    } finally {
      setBusy(false);
    }
  }

  // Kurum açık rıza istemiyorsa bu bölüm hiç görünmez.
  if (!error && !items?.length) return null;
  return <section aria-labelledby="consent-title" className="space-y-4 border-t border-line pt-4 text-sm">
    <h2 id="consent-title" className="text-base font-semibold">Açık rıza</h2>
    <p className="max-w-3xl leading-6">İzin vermek zorunda değilsiniz. Vermezseniz ders, ödev ve diğer hizmetler değişmez. Yanıtınızı istediğiniz zaman değiştirebilirsiniz.</p>
    {error && <p ref={problem} tabIndex={-1} role="alert" className="focus-ring font-medium text-danger">{error}</p>}
    {items?.map(item => <article key={item.key} className="space-y-3 rounded-control border border-line p-4">
      <h3 className="font-semibold wrap-anywhere">{item.title}</h3>
      <p className="max-w-3xl whitespace-pre-line leading-6 wrap-anywhere">{item.text}</p>
      <ul className="divide-y divide-line">{item.students.map(person => <li key={person.student_id} className="flex flex-wrap items-center justify-between gap-3 py-3">
        <p className="min-w-0 space-y-1" role="status">
          {!student && <strong className="block wrap-anywhere">{person.name}</strong>}
          {person.given == null ? <Badge tone="plain">Yanıt verilmedi</Badge> : <Badge tone={person.given ? 'good' : 'bad'}>{person.given ? 'İzin verildi' : 'İzin verilmedi'}</Badge>}
          {person.answered_at && <span className="ml-2 tabular-nums text-ink-muted">{dated(person.answered_at)}</span>}
        </p>
        <div role="group" aria-label={`${item.title}, ${person.name}`} className="flex flex-wrap gap-2">
          {[[true, 'İzin veriyorum'], [false, 'İzin vermiyorum']].map(([given, label]) => <Button key={label} aria-pressed={person.given === given}
            aria-disabled={busy} onClick={() => { if (person.given !== given) answer(item.key, person.student_id, given); }}>{label}</Button>)}
        </div>
      </li>)}</ul>
    </article>)}
  </section>;
}

// Herkes kendi verisi, yetkili veli ayrıca çocuğunun verisi için başvurabilir. Kimliği açık oturum gösterir.
export function MyRequests() {
  const [data, setData] = useState(null);
  const [open, setOpen] = useState(false);
  const [kind, setKind] = useState('access');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const [message, setMessage] = useState('');
  const result = useRef(null);
  useEffect(() => {
    const controller = new AbortController();
    api.get('/data-requests/mine', { signal: controller.signal }).then(res => setData(res.data))
      .catch(() => { if (!controller.signal.aborted) setError('Başvurularınız alınamadı. Sayfayı yenileyin.'); });
    return () => controller.abort();
  }, []);

  async function send(event) {
    event.preventDefault();
    if (busy) return;
    const form = new FormData(event.currentTarget);
    setError('');
    setBusy(true);
    try {
      setData((await api.post('/data-requests/mine', { kind, detail: form.get('detail'), person_id: form.get('person_id') || data.people[0].id })).data);
      setOpen(false);
      setMessage('Başvurunuz kuruma iletildi. Yanıtı bu bölümde göreceksiniz.');
    } catch (err) {
      setError(reasonOf(err, 'Başvurunuz gönderilemedi. Sayfayı yenileyip yeniden deneyin.'));
    } finally {
      setBusy(false);
      setTimeout(() => result.current?.focus());
    }
  }

  return <section aria-labelledby="my-requests-title" className="space-y-4 border-t border-line pt-4 text-sm">
    <div className="flex flex-wrap items-center justify-between gap-3">
      <h2 id="my-requests-title" className="text-base font-semibold">Kişisel verilerim için başvuru</h2>
      {data && !open && <Button onClick={() => { setOpen(true); setError(''); setMessage(''); }}>Başvuru yap</Button>}
    </div>
    <p className="max-w-3xl leading-6">Kurumun hangi bilgilerinizi tuttuğunu sorabilir, yanlış bilginin düzeltilmesini veya verilerinizin silinmesini isteyebilirsiniz.
      Kurum en geç 30 gün içinde ücretsiz yanıtlar.</p>
    {(error || message) && <p ref={result} tabIndex={-1} role={error ? 'alert' : 'status'} className={'focus-ring font-medium ' + (error ? 'text-danger' : '')}>{error || message}</p>}
    {open && <form onSubmit={send} className="space-y-4 rounded-control border border-line p-4">
      <fieldset disabled={busy} className="grid min-w-0 gap-4 sm:grid-cols-2">
        {data.people.length > 1 && <Input label="Kimin verisi" name="person_id">
          {data.people.map((person, index) => <option key={person.id} value={person.id}>{person.name}{index === 0 && ' (ben)'}</option>)}</Input>}
        <Input label="Ne istiyorsunuz?" name="kind" value={kind} onChange={event => setKind(event.target.value)}>
          {Object.entries(kinds).map(([key, [name]]) => <option key={key} value={key}>{name}</option>)}</Input>
        <Input className="sm:col-span-2" label="Açıklama" name="detail" rows={3} minLength={10} maxLength={1000} required={['correct', 'object'].includes(kind)}
          help={kind === 'erase' ? 'Kayıt sürerken veriler silinemez. Sözleşme gibi kanunen saklanan kayıtlar süresi dolunca silinir.' : 'Hangi bilgi için başvurduğunuzu yazın.'} />
      </fieldset>
      <div className="flex flex-wrap justify-end gap-2">
        <Button aria-disabled={busy} onClick={() => { if (!busy) setOpen(false); }}>Vazgeç</Button>
        <Button type="submit" variant="primary" aria-disabled={busy}>{busy ? 'Gönderiliyor…' : 'Başvuruyu gönder'}</Button>
      </div>
    </form>}
    {data?.items.length > 0 && <ul className="divide-y divide-line">{data.items.map(item => <li key={item.id} className="space-y-1 py-3">
      <p className="flex flex-wrap items-center gap-2"><strong>{kinds[item.kind][1]} · {item.person}</strong><Badge tone={results[item.state][1]}>{results[item.state][0]}</Badge></p>
      <p className="tabular-nums text-ink-muted">{formatDay(item.received_on)}{item.state === 'open' && ` · En geç ${formatDay(item.due_on)} günü yanıtlanır`}</p>
      {item.answer && <p className="max-w-3xl whitespace-pre-line leading-6 wrap-anywhere">{item.answer}</p>}
    </li>)}</ul>}
  </section>;
}
