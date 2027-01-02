import { useEffect, useRef, useState } from 'react';
import { Download, FileUp, TriangleAlert } from 'lucide-react';
import Badge from '../components/Badge';
import Button from '../components/Button';
import Input from '../components/Input';
import Segments from '../components/Segments';
import api from '../services/api';
import { SKIP, checkChoices, firstChoices, toPayload } from '../services/bulkExam';
import { today } from '../services/calendarLayout';
import { byLesson } from '../services/examAnalysis';
import { reasonOf } from '../services/schoolLanguage';
import { TopicTable, downloadTemplate, number, panel } from './examParts';

const url = '/guidance/exams';
const states = { matched: ['good', 'Eşleşti'], ambiguous: ['warn', 'Aynı adla birden fazla kayıt'], missing: ['bad', 'Öğrenci bulunamadı'] };

export default function BulkExams({ students, dirtyRef, onReview }) {
  const [file, setFile] = useState(null);
  const [preview, setPreview] = useState(null);
  const [choices, setChoices] = useState({});
  const [title, setTitle] = useState('');
  const [date, setDate] = useState('');
  const [filter, setFilter] = useState('all');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const [message, setMessage] = useState('');
  const picker = useRef(null);
  const heading = useRef(null);
  const open = Boolean(preview);

  useEffect(() => {
    onReview(open);
    if (dirtyRef) dirtyRef.current = open;
    if (open) heading.current.focus();
    return () => { onReview(false); if (dirtyRef) dirtyRef.current = false; };
  }, [open, onReview, dirtyRef]);

  async function read(event) {
    const input = event.currentTarget;
    const chosen = input.files[0];
    if (!chosen) return;
    setBusy(true);
    setError('');
    setMessage('');
    try {
      const { data } = await api.postForm(url + '/bulk/preview', { file: chosen });
      setFile(chosen);
      setPreview(data);
      setChoices(firstChoices(data.entries));
      setFilter(data.entries.some(entry => entry.status !== 'matched') ? 'attention' : 'all');
      setTitle(data.title || '');
      setDate(data.exam_date || '');
    } catch (failure) {
      setError(reasonOf(failure, 'Belge okunamadı. Bağlantınızı ve dosyayı kontrol edin.'));
    } finally {
      // Aynı dosya düzeltilip yeniden seçilebilsin.
      input.value = '';
      setBusy(false);
    }
  }

  function close(text = '') {
    setPreview(null);
    setFile(null);
    setError('');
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
      const payload = { title: title.trim(), exam_date: date, digest: preview.digest, choices: toPayload(preview.entries, choices) };
      const { data } = await api.postForm(url + '/bulk', { file, payload: JSON.stringify(payload) });
      close(`${data.created} öğrencinin denemesi kaydedildi.${data.skipped ? ` ${data.skipped} sonuç atlandı.` : ''}`);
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

  if (!preview) return <section aria-label="Toplu sonuç belgesi yükle" className={panel + ' space-y-3 print:hidden'}>
    <h2 className="font-semibold">Toplu sonuç belgesi yükle</h2>
    <p className="max-w-3xl text-sm text-ink-muted">Bir denemenin tüm öğrenci sonuçlarını tek dosyada seçin. Excel ve CSV&apos;de (en çok 1 MB) her satırda Öğrenci Adı Soyadı, Ders, Konu Adı, SS, D ve Y bulunmalı.
      Metin tabanlı PDF&apos;te (en çok 5 MB, 40 sayfa) her sayfa bir öğrenciye ait olmalı ve adı yazmalı. Belge saklanmaz, yalnız onayladığınız sonuçlar kaydedilir.</p>
    <div className="flex flex-wrap items-center gap-2">
      <label className={'relative inline-flex min-h-9 cursor-pointer items-center gap-2 rounded-control bg-accent px-3 py-1.5 text-sm font-medium text-white hover:bg-accent-hover has-focus-visible:outline-2 has-focus-visible:outline-offset-2 has-focus-visible:outline-accent-text ' + (busy ? 'opacity-60' : '')}>
        <FileUp size={16} />{busy ? 'Belge okunuyor…' : 'Toplu belge seç'}
        <input ref={picker} type="file" accept=".pdf,.xlsx,.csv" disabled={busy} onChange={read} className="sr-only" />
      </label>
      <Button icon={Download} onClick={() => template('xlsx')}>Örnek toplu Excel</Button>
      <Button icon={Download} onClick={() => template('csv')}>Örnek toplu CSV</Button>
    </div>
    {problem}
    <p role="status" className="text-sm font-medium text-emerald-700 in-[.scheme-dark]:text-emerald-300">{message}</p>
  </section>;

  const blocked = student => preview.indistinct.includes(student.id);
  const active = students.filter(student => student.status === 'Aktif');
  const attention = preview.entries.filter(entry => entry.status !== 'matched' || check.repeated.has(entry.key));
  const shown = filter === 'attention' ? attention : preview.entries;
  return <form onSubmit={save} noValidate aria-label="Toplu sonuç önizleme" className={panel + ' space-y-4'}>
    <div>
      <h2 ref={heading} tabIndex={-1} className="focus-ring font-semibold">Önizleme · henüz kaydedilmedi</h2>
      <p className="text-sm text-ink-muted wrap-anywhere">{file.name}</p>
    </div>
    <div className="grid gap-3 sm:grid-cols-2">
      <Input label="Deneme adı" required maxLength={100} value={title} onChange={e => { setTitle(e.target.value); setError(''); }} />
      <Input label="Sınav tarihi" type="date" required max={today()} value={date} onChange={e => { setDate(e.target.value); setError(''); }} />
    </div>
    <p role="status" className="text-sm tabular-nums">{preview.entries.length} sonuç okundu, <strong>{check.selected} öğrenci kaydedilecek</strong>.
      {check.unset > 0 && ` ${check.unset} sonuç seçim bekliyor.`} {preview.divisor} yanlış bir doğruyu götürür.</p>
    <Segments label="Sonuç filtresi" value={filter} onChange={setFilter}
      options={[['attention', `Kontrol gerekenler (${attention.length})`], ['all', `Tümü (${preview.entries.length})`]]} />
    {!shown.length && <p className="text-sm">Kontrol gereken sonuç yok. Tüm adlar tek öğrenciyle eşleşti.</p>}
    <ul className="divide-y divide-line">{shown.map(entry => {
      const [tone, text] = states[entry.status];
      const net = byLesson(entry.topics, preview.divisor).reduce((sum, row) => sum + row.net, 0);
      const options = entry.status === 'missing' ? active.map(student => ({ id: student.id, name: student.name, class_branch: student.grade })) : entry.candidates;
      return <li key={entry.key} className="grid gap-3 py-4 sm:grid-cols-2">
        <div className="min-w-0 space-y-1">
          <p className="font-medium wrap-anywhere">{entry.name}{entry.number && <span className="text-sm font-normal text-ink-muted"> · No {entry.number}</span>}</p>
          <p className="text-sm tabular-nums text-ink-muted">{entry.where} · {entry.topics.length} konu · {number(net)} net</p>
          <Badge tone={tone}>{text}</Badge>
        </div>
        <Input label="Kaydedilecek öğrenci" aria-label={entry.name + ' sonucu için öğrenci'} value={choices[entry.key]}
          error={check.repeated.has(entry.key) && 'Bu öğrenci başka bir sonuçta da seçili.'}
          help={entry.candidates.some(blocked) ? 'Aynı ad ve sınıfta birden fazla öğrenci var. Hangisi olduğu ayırt edilemediği için seçilemezler.' : undefined}
          onChange={e => { setChoices(prev => ({ ...prev, [entry.key]: e.target.value })); setError(''); }}>
          {entry.status !== 'matched' && <option value="">Öğrenci seçin</option>}
          {options.map(student => <option key={student.id} value={student.id} disabled={blocked(student)}>
            {[student.name, student.class_branch, blocked(student) && 'ayırt edilemiyor'].filter(Boolean).join(' · ')}</option>)}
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
