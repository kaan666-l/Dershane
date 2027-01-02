import { useEffect, useRef, useState } from 'react';
import { Columns3, Download, FileUp, TriangleAlert } from 'lucide-react';
import Badge from '../components/Badge';
import Button from '../components/Button';
import Input from '../components/Input';
import Segments from '../components/Segments';
import api from '../services/api';
import { SKIP, checkChoices, firstChoices, reviewResults, toPayload } from '../services/bulkExam';
import { formatDay, today } from '../services/calendarLayout';
import { byLesson } from '../services/examAnalysis';
import { reasonOf } from '../services/schoolLanguage';
import ExamColumns, { SavedLayouts } from './ExamColumns';
import { TopicTable, downloadTemplate, number, panel } from './examParts';

const url = '/guidance/exams';
const states = { matched: ['good', 'Eşleşti'], conflict: ['bad', 'Numara ve ad aynı öğrenciyi göstermiyor'], ambiguous: ['warn', 'Birden fazla kayıt uyuyor'], missing: ['bad', 'Öğrenci bulunamadı'] };

export default function BulkExams({ students, correcting, onCorrected, dirtyRef, onReview }) {
  const [file, setFile] = useState(null);
  const [preview, setPreview] = useState(null);
  const [explaining, setExplaining] = useState(false); // Dosyanın sütunları eşleştiriliyor.
  const [choices, setChoices] = useState({});
  const [title, setTitle] = useState('');
  const [date, setDate] = useState('');
  const [filter, setFilter] = useState('all');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const [unread, setUnread] = useState(false); // Dosya okundu ama sütunları örnek dosyaya uymuyor.
  const [message, setMessage] = useState('');
  const picker = useRef(null);
  const heading = useRef(null);
  const notice = useRef(null);
  useEffect(() => { if (correcting) notice.current?.focus(); }, [correcting]);
  const view = explaining ? 'columns' : preview ? 'preview' : '';

  useEffect(() => {
    onReview(Boolean(view));
    if (dirtyRef) dirtyRef.current = Boolean(view);
    if (view === 'preview') heading.current.focus();
    return () => { onReview(false); if (dirtyRef) dirtyRef.current = false; };
  }, [view, onReview, dirtyRef]);

  // numbers kapalıysa belgedeki numaralar yayınevine aittir, öğrenciler yalnız adla eşleşir.
  async function read(chosen, numbers = true) {
    setFile(chosen);
    setExplaining(false);
    setBusy(true);
    setError('');
    setMessage('');
    setUnread(false);
    try {
      const { data } = await api.postForm(url + '/bulk/preview', { file: chosen, numbers });
      setPreview(data);
      setChoices(firstChoices(data.entries));
      setFilter(data.entries.some(entry => entry.status !== 'matched') ? 'attention' : 'all');
      setTitle(old => (chosen === file && old) || correcting?.title || data.title || '');
      setDate(old => (chosen === file && old) || correcting?.exam_date || data.exam_date || '');
    } catch (failure) {
      setError(reasonOf(failure, 'Belge okunamadı. Bağlantınızı ve dosyayı kontrol edin.'));
      setUnread(failure.response?.status === 422 && !/\.pdf$/i.test(chosen.name));
    } finally {
      setBusy(false);
    }
  }

  function close(text = '') {
    setPreview(null);
    setExplaining(false);
    setFile(null);
    setError('');
    setUnread(false);
    setMessage(text);
    setTimeout(() => picker.current?.focus());
  }

  const check = preview && checkChoices(preview.entries, choices);
  async function save(event) {
    event.preventDefault();
    if (busy) return;
    if (!title.trim() || !date) return setError('Deneme adını ve tarihini girin.');
    if (check.unset) return setError(`${check.unset} sonuç için öğrenci seçin veya sonucu atlayın.`);
    if (check.repeated.size) return setError('Aynı öğrenci birden fazla sonuçta seçili. Birini değiştirin veya atlayın.');
    if (!check.selected) return setError('Kaydedilecek sonuç yok. En az bir öğrenci seçin.');
    setBusy(true);
    setError('');
    try {
      const payload = { title: title.trim(), exam_date: date, digest: preview.digest, numbers: preview.numbers, corrects: correcting?.id, choices: toPayload(preview.entries, choices) };
      const { data } = await api.postForm(url + '/bulk', { file, payload: JSON.stringify(payload) });
      close(`${correcting ? 'Eski dosyanın sonuçları kalktı. ' : ''}${data.created} öğrencinin denemesi kaydedildi.${data.skipped ? ` ${data.skipped} sonuç atlandı.` : ''}`);
      onCorrected();
    } catch (failure) {
      setError(reasonOf(failure, failure.response ? 'Sonuçlar kaydedilemedi. Belgeyi yeniden okutun.'
        : 'Kaydın sonucu doğrulanamadı. Tekrar kaydetmeden önce bir öğrencinin denemelerini kontrol edin.'));
    } finally {
      setBusy(false);
    }
  }

  async function template(extension) {
    setError('');
    try {
      await downloadTemplate(url + '/bulk-template', 'ornek-toplu-deneme', extension);
    } catch {
      setError('Örnek dosya indirilemedi.');
    }
  }

  const problem = error && <p role="alert" className="flex items-start gap-2 text-sm font-medium text-danger">
    <TriangleAlert size={16} className="mt-0.5 shrink-0" />{error}</p>;

  if (explaining) return <ExamColumns file={file} onSaved={() => read(file)} onClose={() => preview ? setExplaining(false) : close()} />;

  if (!preview) return <section aria-label="Toplu sonuç belgesi yükle" className={panel + ' space-y-3 print:hidden'}>
    <h2 className="font-semibold">{correcting ? 'Düzeltilmiş dosyayı yükle' : 'Toplu sonuç belgesi yükle'}</h2>
    {correcting && <div ref={notice} tabIndex={-1} className="focus-ring space-y-2 rounded-control bg-canvas p-3 text-sm"><p className="wrap-anywhere"><strong>{correcting.title}</strong>, {formatDay(correcting.exam_date, { day: 'numeric', month: 'long', year: 'numeric' })}. Yeni dosyayı kaydettiğinizde “{correcting.file_name}” dosyasından gelen {correcting.students} sonuç kalkar, yerine yenileri yazılır. O ana kadar eski sonuçlar görünmeye devam eder.</p>
      <Button disabled={busy} onClick={onCorrected}>Düzeltmekten vazgeç</Button></div>}
    <p className="max-w-3xl text-sm text-ink-muted">Bir denemenin tüm öğrenci sonuçlarını tek dosyada seçin. Excel ve CSV&apos;de (en çok 1 MB) her satırda Öğrenci Adı Soyadı, Ders, Konu Adı, SS, D ve Y bulunmalı. Dosyanız farklıysa sütunlarını bir kez eşleştirirsiniz.
      Metin tabanlı PDF&apos;te (en çok 5 MB, 40 sayfa) her sayfa bir öğrenciye ait olmalı ve adı yazmalı. Belge saklanmaz, yalnız onayladığınız sonuçlar kaydedilir.</p>
    <div className="flex flex-wrap items-center gap-2">
      <label className={'relative inline-flex min-h-9 cursor-pointer items-center gap-2 rounded-control bg-accent px-3 py-1.5 text-sm font-medium text-white hover:bg-accent-hover has-focus-visible:outline-2 has-focus-visible:outline-offset-2 has-focus-visible:outline-accent-text ' + (busy ? 'opacity-60' : '')}>
        <FileUp size={16} />{busy ? 'Belge okunuyor…' : 'Toplu belge seç'}
        <input ref={picker} type="file" accept=".pdf,.xlsx,.csv" disabled={busy} onChange={event => {
          const [chosen] = event.target.files;
          event.target.value = ''; // Aynı dosya düzeltilip yeniden seçilebilsin.
          if (chosen) read(chosen);
        }} className="sr-only" />
      </label>
      <Button icon={Download} onClick={() => template('xlsx')}>Örnek toplu Excel</Button>
      <Button icon={Download} onClick={() => template('csv')}>Örnek toplu CSV</Button>
    </div>
    {problem}
    {unread && <Button icon={Columns3} onClick={() => { setError(''); setExplaining(true); }}>Sütunları eşleştir</Button>}
    <p role="status" className="text-sm font-medium text-emerald-700 in-[.scheme-dark]:text-emerald-300">{message}</p>
    <SavedLayouts />
  </section>;

  const blocked = student => preview.indistinct.includes(student.id);
  const active = students.filter(student => student.status === 'Aktif');
  const attention = preview.entries.filter(entry => entry.status !== 'matched' || check.repeated.has(entry.key));
  const shown = filter === 'attention' ? attention : preview.entries;
  return <form onSubmit={save} noValidate aria-label="Toplu sonuç önizleme" className={panel + ' space-y-4'}>
    <div>
      <h2 ref={heading} tabIndex={-1} className="focus-ring font-semibold">Önizleme · henüz kaydedilmedi</h2>
      <p className="text-sm text-ink-muted wrap-anywhere">{file.name}</p>
      {preview.layout && <div className="mt-2 flex flex-wrap items-center gap-3 text-sm"><span>“{preview.layout}” düzeniyle okundu.</span>
        <Button icon={Columns3} disabled={busy} onClick={() => setExplaining(true)}>Sütunları değiştir</Button></div>}
    </div>
    <div className="grid gap-3 sm:grid-cols-2">
      <Input label="Deneme adı" required maxLength={100} value={title} onChange={e => { setTitle(e.target.value); setError(''); }} />
      <Input label="Sınav tarihi" type="date" required max={today()} value={date} onChange={e => { setDate(e.target.value); setError(''); }} />
    </div>
    <p role="status" className="text-sm tabular-nums">{preview.entries.length} sonuç okundu, <strong>{check.selected} öğrenci kaydedilecek</strong>.
      {check.unset > 0 && ` ${check.unset} sonuç seçim bekliyor.`} {preview.divisor} yanlış bir doğruyu götürür.</p>
    {preview.empty.length > 0 && <details className="text-sm"><summary className="focus-ring w-fit cursor-pointer rounded-control font-medium text-accent-text">Sonucu olmayan {preview.empty.length} satır alınmadı</summary>
      <ul className="mt-1 list-disc pl-5 tabular-nums wrap-anywhere">{preview.empty.map(line => <li key={line}>{line}</li>)}</ul></details>}
    {preview.entries.some(entry => entry.number) && <label className="flex w-fit cursor-pointer items-start gap-3 text-sm">
      <input type="checkbox" checked={preview.numbers} disabled={busy} onChange={event => read(file, event.target.checked)} className="focus-ring mt-0.5 size-4 shrink-0 accent-accent" />
      <span>Belgedeki numaralar kurumumuzun öğrenci numaraları<span className="block text-ink-muted">Yayınevinin kendi numaralarıysa işareti kaldırın. Öğrenciler yalnız adla eşleşir, yaptığınız seçimler sıfırlanır.</span></span></label>}
    <Review result={reviewResults(preview.entries, choices, preview.divisor, students)} nets={preview.nets} divisor={preview.divisor} />
    <Segments label="Sonuç filtresi" value={filter} onChange={setFilter}
      options={[['attention', `Kontrol gerekenler (${attention.length})`], ['all', `Tümü (${preview.entries.length})`]]} />
    {!shown.length && <p className="text-sm">Kontrol gereken sonuç yok. Her sonuç tek öğrenciyle eşleşti.</p>}
    <ul className="divide-y divide-line">{shown.map(entry => {
      const [tone, text] = states[entry.status];
      const net = byLesson(entry.topics, preview.divisor).reduce((sum, row) => sum + row.net, 0);
      const options = entry.status === 'missing' ? active.map(student => ({ id: student.id, name: student.name, class_branch: student.grade, number: student.number })) : entry.candidates;
      return <li key={entry.key} className="grid gap-3 py-4 sm:grid-cols-2">
        <div className="min-w-0 space-y-1">
          <p className="font-medium wrap-anywhere">{entry.name}{entry.number && <span className="text-sm font-normal text-ink-muted"> · No {entry.number}</span>}</p>
          <p className="text-sm tabular-nums text-ink-muted">{entry.where} · {entry.topics.length} konu · {number(net)} net</p>
          <Badge tone={tone}>{text}</Badge>
        </div>
        <Input label="Kaydedilecek öğrenci" aria-label={entry.name + ' sonucu için öğrenci'} value={choices[entry.key]}
          error={check.repeated.has(entry.key) && 'Bu öğrenci başka bir sonuçta da seçili.'}
          help={entry.candidates.some(blocked) ? 'Aynı ad ve sınıfta birden fazla öğrenci var. Ayırt edilemedikleri için seçilemezler. Öğrencilere numara verirseniz ayrılırlar.' : undefined}
          onChange={e => { setChoices(prev => ({ ...prev, [entry.key]: e.target.value })); setError(''); }}>
          {entry.status !== 'matched' && <option value="">Öğrenci seçin</option>}
          {options.map(student => <option key={student.id} value={student.id} disabled={blocked(student)}>
            {[student.name, student.class_branch, student.number && `No ${student.number}`, blocked(student) && 'ayırt edilemiyor'].filter(Boolean).join(' · ')}</option>)}
          <option value={SKIP}>Bu sonucu atla</option>
        </Input>
        <details className="sm:col-span-2"><summary className="focus-ring cursor-pointer text-sm font-medium text-accent-text">Konu sonuçları</summary>
          <div className="mt-2"><TopicTable topics={entry.topics} divisor={preview.divisor} /></div></details>
      </li>;
    })}</ul>
    {problem}
    <div className="flex flex-wrap justify-end gap-2">
      <Button aria-disabled={busy} onClick={() => { if (!busy) close(); }}>Vazgeç</Button>
      <Button type="submit" variant="primary" aria-disabled={busy}>{busy ? 'Kaydediliyor…' : `Kontrol ettim, ${check.selected} sonucu kaydet`}</Button>
    </div>
  </form>;
}

const few = names => names.slice(0, 8).join(', ') + (names.length > 8 ? ` ve ${names.length - 8} kişi daha` : '');

// Yayından önce sayılar ve netler. Uyarılar kaydı engellemez, son kararı yükleyen verir.
function Review({ result: { lessons, absent }, nets, divisor }) {
  if (!lessons.length) return null;
  const odd = lessons.filter(row => row.odd.length);
  const warnings = [
    nets.differences.length > 0 && (nets.divisor ? `Dosyadaki netler ${nets.divisor} yanlışın bir doğruyu götürmesine göre hesaplanmış. Kurum ayarınız ${divisor} yanlış. Doğru olan ayarı Kurum Ayarları'ndan seçin.`
      : `Dosyada yazan net ile hesaplanan net ${nets.differences.length} yerde farklı: ${nets.differences.slice(0, 5).join('; ')}${nets.differences.length > 5 ? ' …' : ''}. Sütunları kontrol edin.`),
    ...odd.map(row => `${row.lesson} çoğunlukta ${row.questions} soru. Farklı olanlar: ${few(row.odd.map(item => `${item.name} (${item.questions})`))}.`),
    absent.length > 0 && `Sınıfı bu dosyada bulunan ${absent.length} öğrencinin sonucu yok: ${few(absent)}.`,
  ].filter(Boolean);
  return <section aria-label="Kaydetmeden önce kontrol" className="space-y-3 rounded-control border border-line p-4 text-sm">
    <h3 className="font-semibold">Kaydetmeden önce kontrol edin</h3>
    <div className="overflow-x-auto" tabIndex={0} role="region" aria-label="Ders ders sayı ve net"><table className="w-full text-left">
      <thead className="text-ink-muted"><tr className="border-b border-line"><th scope="col" className="py-1.5 pr-3 font-medium">Ders</th>{['Öğrenci', 'Soru', 'Ortalama net', 'En düşük', 'En yüksek'].map(name => <th key={name} scope="col" className="px-2 py-1.5 text-right font-medium">{name}</th>)}</tr></thead>
      <tbody className="divide-y divide-line">{lessons.map(row => <tr key={row.lesson}><th scope="row" className="py-1.5 pr-3 font-normal wrap-anywhere">{row.lesson}</th>
        {[row.students, row.questions, number(row.average), number(row.lowest), number(row.highest)].map((value, index) => <td key={index} className="px-2 py-1.5 text-right tabular-nums">{value}</td>)}</tr>)}</tbody>
    </table></div>
    {nets.checked > 0 && !nets.differences.length && <p>Dosyada yazan {nets.checked} net, hesaplanan netlerle aynı.</p>}
    {warnings.length > 0 && <ul className="space-y-1.5">{warnings.map(text => <li key={text} className="flex items-start gap-2 wrap-anywhere text-amber-700 in-[.scheme-dark]:text-amber-300"><TriangleAlert size={16} className="mt-0.5 shrink-0" />{text}</li>)}</ul>}
  </section>;
}
