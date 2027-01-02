import { useEffect, useRef, useState } from 'react';
import { TriangleAlert } from 'lucide-react';
import Badge from '../components/Badge';
import Button from '../components/Button';
import Input from '../components/Input';
import api from '../services/api';
import { reasonOf } from '../services/schoolLanguage';
import { LIMIT, actions, choices, standingNames } from '../services/terms';

const money = new Intl.NumberFormat('tr-TR', { style: 'currency', currency: 'TRY' });
const collator = new Intl.Collator('tr', { numeric: true });
const people = count => count + ' öğrenci';

// Müdür: seçilen öğrencileri yeni sınıfa geçirir, mezun eder, ayrıldı veya dondurdu olarak kaydeder. Geçmiş kayıtlar değişmez.
export default function TermChange({ students, classrooms, onDone }) {
  const [filter, setFilter] = useState({ state: 'Aktif', grade: '', search: '' });
  const [chosen, setChosen] = useState([]);
  const [action, setAction] = useState('continue');
  const [room, setRoom] = useState('');
  const [preview, setPreview] = useState(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const [message, setMessage] = useState('');
  const heading = useRef(null);
  const problem = useRef(null);
  const result = useRef(null);

  useEffect(() => { if (preview) heading.current.focus(); }, [preview]);
  useEffect(() => { if (error) problem.current.focus(); }, [error]);
  useEffect(() => { if (message) result.current.focus(); }, [message]);

  const open = students.filter(student => !student.erased);
  const states = standingNames.filter(name => name === 'Aktif' || open.some(student => student.standing === name));
  const grades = [...new Set(open.map(student => student.grade).filter(grade => grade !== '—'))].sort(collator.compare);
  const found = choices(students, { ...filter, chosen }).sort((a, b) => collator.compare(a.name, b.name));
  const rest = found.filter(student => !chosen.includes(student.id));
  const good = preview?.rows.filter(row => !row.problem) || [];
  const wrong = preview?.rows.filter(row => row.problem) || [];
  const body = ids => ({ student_ids: ids, action, classroom_id: action === 'continue' ? room : null });
  const change = set => event => { set(event.target.value); setError(''); };
  const narrow = key => event => setFilter({ ...filter, [key]: event.target.value });

  async function look(event, ids = chosen) {
    event.preventDefault();
    if (busy) return;
    setMessage('');
    setError('');
    if (!ids.length) return setError('En az bir öğrenci seçin.');
    if (ids.length > LIMIT) return setError(`Bir seferde en fazla ${LIMIT} öğrenci seçin.`);
    if (action === 'continue' && !room) return setError('Öğrencilerin geçeceği sınıfı seçin.');
    setBusy(true);
    try {
      const { data } = await api.post('/users/students/term/preview', body(ids), { timeout: 20000 });
      setChosen(ids);
      setPreview(data);
    } catch (err) {
      setError(reasonOf(err, 'Ön izleme alınamadı. Bağlantınızı kontrol edip tekrar deneyin.'));
    } finally {
      setBusy(false);
    }
  }

  async function save(event) {
    event.preventDefault();
    if (busy) return;
    setBusy(true);
    setError('');
    try {
      const { data } = await api.post('/users/students/term', body(chosen), { timeout: 60000 });
      setPreview(null);
      setChosen([]);
      setMessage(people(data.changed) + ' için kaydedildi: ' + actions[action][0].toLocaleLowerCase('tr') + '.');
      onDone();
    } catch (err) {
      setError(reasonOf(err, err.response?.status < 500 ? 'İşlem yapılamadı. Seçime dönüp ön izlemeyi yenileyin.'
        : 'İşlemin sonucu doğrulanamadı. Seçime dönüp ön izlemeyi yenileyin, yapılmışsa öğrencilerin yanında yazar.'));
    } finally {
      setBusy(false);
    }
  }

  const warning = error && <p ref={problem} tabIndex={-1} role="alert" className="focus-ring flex items-start gap-2 font-medium text-danger">
    <TriangleAlert size={16} className="mt-0.5 shrink-0" />{error}</p>;

  return <details className="rounded-panel border border-line bg-surface p-4 text-sm sm:px-6 print:hidden">
    <summary className="focus-ring cursor-pointer font-semibold">Yeni döneme geçiş · sınıf değişikliği, mezuniyet, ayrılma ve dondurma</summary>
    {!preview ? <form onSubmit={look} noValidate aria-label="Yeni döneme geçiş" className="mt-4 space-y-4">
      <p className="max-w-3xl text-ink-muted">Öğrencileri seçin, ne olacağını belirtin. Önce ön izleme açılır, onaylayana kadar hiçbir şey değişmez.
        Geçen dönemin sınavları, yoklamaları ve borçları öğrencide olduğu gibi kalır.</p>
      <fieldset disabled={busy} className="min-w-0 space-y-4">
        <div className="grid items-start gap-4 sm:grid-cols-2 xl:grid-cols-3">
          <Input label="Şimdiki sınıf" value={filter.grade} onChange={narrow('grade')}>
            <option value="">Bütün sınıflar</option>
            {grades.map(grade => <option key={grade}>{grade}</option>)}
          </Input>
          <Input label="Kayıt durumu" value={filter.state} onChange={narrow('state')}>
            {states.map(name => <option key={name}>{name}</option>)}
          </Input>
          <Input label="Seçilecek öğrenciyi ara" help="Ad veya numara yazın." value={filter.search} onChange={narrow('search')}
            onKeyDown={event => { if (event.key === 'Enter') event.preventDefault(); }} />
        </div>
        <section className="space-y-2" aria-labelledby="term-students">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <h3 id="term-students" className="font-semibold">Öğrenciler <span role="status" className="font-normal tabular-nums text-ink-muted">· {chosen.length} seçili</span></h3>
            <span className="flex flex-wrap gap-2">
              {rest.length > 0 && <Button onClick={() => setChosen([...chosen, ...rest.map(student => student.id)])}>Listedeki {people(rest.length)} seç</Button>}
              {chosen.length > 0 && <Button onClick={() => setChosen([])}>Seçimi temizle</Button>}
            </span>
          </div>
          {!found.length ? <p>Bu süzgeçte öğrenci yok.</p> :
            <div className="grid max-h-72 gap-1 overflow-y-auto rounded-control border border-line p-2 sm:grid-cols-2 xl:grid-cols-3">{found.map(student =>
              <label key={student.id} className="flex min-w-0 cursor-pointer items-center gap-3 rounded-control p-2">
                <input type="checkbox" className="focus-ring size-4 shrink-0 accent-accent" checked={chosen.includes(student.id)}
                  onChange={event => setChosen(event.target.checked ? [...chosen, student.id] : chosen.filter(id => id !== student.id))} />
                <span className="min-w-0 wrap-anywhere">{student.name} <span className="text-ink-muted">· {student.grade === '—' ? 'sınıfı yok' : student.grade}
                  {student.standing !== 'Aktif' && ' · ' + student.standing}</span></span>
              </label>)}</div>}
        </section>
        <div className="grid items-start gap-4 sm:grid-cols-2 xl:grid-cols-3">
          <Input label="Seçilenler için" name="action" value={action} onChange={change(setAction)}>
            {Object.entries(actions).map(([key, [name]]) => <option key={key} value={key}>{name}</option>)}
          </Input>
          {action === 'continue' && <Input label="Yeni sınıf" name="classroom_id" required value={room} onChange={change(setRoom)}
            help={classrooms?.length ? 'Kaydı kapalı öğrenci seçilirse hesabı yeniden açılır.' : 'Kayıtlı sınıf yok. Önce derslik ekleyin.'}>
            <option value="">Sınıf seçin</option>
            {classrooms?.map(item => <option key={item.id} value={item.id}>{item.name}</option>)}
          </Input>}
        </div>
      </fieldset>
      {warning}
      <p ref={result} tabIndex={-1} role="status" className="focus-ring font-medium text-emerald-700 in-[.scheme-dark]:text-emerald-300">{message}</p>
      <div className="flex justify-end">
        <Button type="submit" variant="primary" aria-disabled={busy}>{busy ? 'Hazırlanıyor…' : 'Ön izlemeyi aç'}</Button>
      </div>
    </form> : <form onSubmit={save} noValidate aria-label="Yeni döneme geçiş ön izleme" className="mt-4 space-y-4">
      <h2 ref={heading} tabIndex={-1} className="focus-ring text-base font-semibold">Ön izleme · henüz kaydedilmedi</h2>
      <p className="tabular-nums"><strong>{actions[action][1](good.length, preview.classroom)}</strong>
        {wrong.length > 0 && ` ${people(wrong.length)} için bu işlem yapılamıyor.`}</p>
      {preview.capacity !== null && preview.members > preview.capacity && <p className="flex items-start gap-2 tabular-nums">
        <TriangleAlert size={16} className="mt-0.5 shrink-0 text-amber-700 in-[.scheme-dark]:text-amber-300" />
        <span>{preview.classroom} sınıfında {people(preview.members)} olacak, derslik {preview.capacity} kişilik.</span></p>}
      <ul className="max-h-[32rem] divide-y divide-line overflow-y-auto rounded-control border border-line" tabIndex={0} aria-label="Seçilen öğrenciler">
        {[...wrong, ...good].map(row => <li key={row.student_id} className="grid gap-2 p-3 sm:grid-cols-2">
          <div className="min-w-0">
            <p className="font-medium wrap-anywhere">{row.name}</p>
            <p className="text-ink-muted wrap-anywhere">{row.class_name || 'Sınıfı yok'}</p>
          </div>
          <div className="min-w-0 space-y-1 tabular-nums">
            {row.problem && <p className="wrap-anywhere"><Badge tone="bad">Yapılamıyor</Badge> {row.problem}</p>}
            <p>{Number(row.remaining) ? 'Kalan borcu: ' + money.format(row.remaining) : 'Ödenmemiş taksiti yok'}</p>
            {row.planned > 0 && <p>{row.planned} planlı etüt veya görüşmesi var</p>}
          </div>
        </li>)}
      </ul>
      <p className="max-w-3xl text-ink-muted">Ödenmemiş taksitler sözleşmede kalır. Planlı etüt ve görüşmeler kendiliğinden iptal edilmez, gerekirse takvimden iptal edin.
        {action === 'left' && ' Ayrılma dosyası kullanıyorsanız her öğrenci için açılır.'}
        {action === 'paused' && ' Dondurulan kayıtta verilerin saklama süresi başlamaz.'}</p>
      {warning}
      <div className="flex flex-wrap justify-end gap-2">
        <Button aria-disabled={busy} onClick={() => { if (!busy) { setPreview(null); setError(''); } }}>Seçime dön</Button>
        {wrong.length > 0 ? good.length > 0 && <Button variant="primary" aria-disabled={busy} onClick={event => look(event, good.map(row => row.student_id))}>
          {busy ? 'Hazırlanıyor…' : `Yapılamayanları çıkar, ${people(good.length)} kalsın`}</Button>
          : <Button type="submit" variant="primary" aria-disabled={busy}>{busy ? 'Kaydediliyor…' : `Kontrol ettim, ${people(good.length)} için kaydet`}</Button>}
      </div>
    </form>}
  </details>;
}
