import { useEffect, useRef, useState } from 'react';
import { CalendarPlus, CircleCheck, Download, FileUp, GraduationCap, TriangleAlert } from 'lucide-react';
import Badge from '../components/Badge';
import Button from '../components/Button';
import EmptyState from '../components/EmptyState';
import Input from '../components/Input';
import LineChart from '../components/LineChart';
import Segments from '../components/Segments';
import Skeleton from '../components/Skeleton';
import api from '../services/api';
import { formatDay, today } from '../services/calendarLayout';
import { byLesson, chronological, compareExams, studySuggestions, weakTopics } from '../services/examAnalysis';
import { reasonOf } from '../services/schoolLanguage';
import BulkExams from './BulkExams';
import ExamUploads from './ExamUploads';
import StudyPlan from './StudyPlan';
import { TopicTable, downloadTemplate, number, panel } from './examParts';

const url = '/guidance/exams';
const personalUrl = '/my-exams';
const shortDay = { day: 'numeric', month: 'short', year: 'numeric' };

// Personel (students) tek veya toplu sonuç yükler. Öğrenci (onStudy) kurum sonuçlarını görür ve kendi denemesini ayrı tutar.
// onPlan onaylanan etüdü personelin planlama ekranında açar.
export default function Exams({ students, studentId, dirtyRef, onPlan, onStudy }) {
  const [selected, select] = useState(studentId || '');
  const [reviewing, setReviewing] = useState(false);
  const [view, setView] = useState('single');
  const [correcting, setCorrecting] = useState(null); // Yerine yenisi yüklenen dosya.
  const student = students?.find(row => row.id === selected);
  if (onStudy) return <section className="space-y-5 text-ink">
    <h1 className="text-title">Deneme Analizi</h1>
    <Segments label="Deneme türü" value={view} onChange={setView} disabled={reviewing}
      options={[['single', 'Kurum denemeleri'], ['personal', 'Kişisel denemelerim']]} />
    <Results key={view} studentId={selected} personal={view === 'personal'} editable={view === 'personal'} dirtyRef={dirtyRef}
      onReview={setReviewing} onStudy={onStudy} />
  </section>;
  return <section className="space-y-5 text-ink">
    <h1 className="text-title">Deneme Analizi</h1>
    {students && <Segments label="Yükleme türü" value={view} onChange={next => { setCorrecting(null); setView(next); }} disabled={reviewing}
      options={[['single', 'Tek öğrenci'], ['bulk', 'Toplu yükleme'], ['history', 'Yükleme geçmişi']]} />}
    {view === 'history' ? <ExamUploads onCorrect={row => { setCorrecting(row); setView('bulk'); }} />
      : view === 'bulk' ? <BulkExams students={students} correcting={correcting} onCorrected={() => setCorrecting(null)} dirtyRef={dirtyRef} onReview={setReviewing} /> : <>
    {students && <Input label="Öğrenci" className="max-w-md" value={selected} disabled={reviewing}
      help={reviewing ? 'Önizlemeyi kaydedin veya vazgeçin, sonra başka öğrenci seçebilirsiniz.' : undefined} onChange={e => select(e.target.value)}>
      <option value="">Öğrenci seçin</option>
      {students.filter(s => s.status === 'Aktif').map(s => <option value={s.id} key={s.id}>{s.name} · {s.grade}</option>)}
    </Input>}
    {student && <p className="hidden wrap-anywhere print:block">Öğrenci: <strong>{student.name} · {student.grade}</strong></p>}
    {selected ? <Results key={selected} studentId={selected} editable={Boolean(students)} dirtyRef={dirtyRef} onReview={setReviewing}
      onPlan={onPlan && student ? topic => onPlan(student, topic) : undefined} />
      : <EmptyState icon={GraduationCap} title="Öğrenci seçilmedi">Sonuç yüklemek ve gelişimi görmek için bir öğrenci seçin.</EmptyState>}
    </>}
  </section>;
}

function Results({ studentId, personal = false, editable, dirtyRef, onReview, onPlan, onStudy }) {
  const [rows, setRows] = useState(null);
  const [failed, setFailed] = useState(false);
  const [version, refresh] = useState(0);
  useEffect(() => {
    const controller = new AbortController();
    setFailed(false);
    api.get(personal ? personalUrl + '/' : url + '/' + studentId, { signal: controller.signal })
      .then(({ data }) => { if (!controller.signal.aborted) setRows(data); })
      .catch(() => { if (!controller.signal.aborted) setFailed(true); });
    return () => controller.abort();
  }, [studentId, personal, version]);

  return <>
    {editable && <Upload studentId={studentId} personal={personal} exams={rows || []} dirtyRef={dirtyRef} onReview={onReview} onSaved={() => refresh(v => v + 1)} />}
    {!personal && <StudyPlan key={version} studentId={studentId} staff={editable} onPlan={onPlan} onStudy={onStudy} />}
    {failed ? <EmptyState role="alert" icon={TriangleAlert} title="Sonuçlar alınamadı"
      action={<Button onClick={() => refresh(v => v + 1)}>Tekrar dene</Button>}>Bağlantınızı kontrol edip tekrar deneyin.</EmptyState>
      : !rows ? <div className={panel} aria-busy="true"><p role="status" className="sr-only">Sonuçlar yükleniyor…</p>
        <Skeleton className="mb-3 h-5 w-1/3" /><Skeleton className="h-24" /></div>
      : !rows.length ? <EmptyState icon={GraduationCap} title="Henüz deneme yok">
        {personal ? 'İlk denemeni yukarıdan yükle.' : editable ? 'İlk sonuç belgesini yukarıdan yükleyin.' : 'Kurum sonuç yüklediğinde burada görünür.'}</EmptyState>
      : <Analysis key={rows[0].id} exams={rows} personal={personal} onStudy={onStudy} />}
  </>;
}

function Upload({ studentId, personal, exams, dirtyRef, onReview, onSaved }) {
  const base = personal ? personalUrl : url;
  const [preview, setPreview] = useState(null);
  const [title, setTitle] = useState('');
  const [date, setDate] = useState('');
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
    const file = input.files[0];
    if (!file) return;
    setBusy(true);
    setError('');
    setMessage('');
    const form = new FormData();
    // Kişisel denemede öğrenci seçilmez, sunucu oturumdaki hesabı kullanır.
    if (!personal) form.append('student_id', studentId);
    form.append('file', file);
    try {
      const { data } = await api.postForm(base + '/preview', form);
      setPreview({ ...data, file: file.name });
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

  async function template(extension) {
    setError('');
    try {
      await downloadTemplate(base + '/template', 'ornek-deneme', extension);
    } catch {
      setError('Örnek dosya indirilemedi.');
    }
  }

  function close(text = '') {
    setPreview(null);
    setError('');
    setMessage(text);
    setTimeout(() => picker.current?.focus());
  }

  async function save(event) {
    event.preventDefault();
    if (busy) return;
    if (!title.trim() || !date) return setError('Deneme adını ve tarihini girin.');
    if (exams.some(exam => exam.exam_date === date && exam.title === title.trim())) return setError('Bu isim ve tarihte bir deneme zaten var.');
    setBusy(true);
    setError('');
    try {
      const result = { title: title.trim(), exam_date: date, topics: preview.topics };
      if (personal) await api.post(personalUrl + '/', result);
      else await api.post(url, { student_id: studentId, ...result });
      close(personal ? 'Deneme hesabınıza kaydedildi.' : 'Deneme kaydedildi.');
      onSaved();
    } catch (failure) {
      setError(reasonOf(failure, failure.response ? 'Deneme kaydedilemedi. Ad ve tarihi kontrol edin.'
        : 'Kaydın sonucu doğrulanamadı. Tekrar kaydetmeden önce sayfayı yenileyip listeyi kontrol edin.'));
    } finally {
      setBusy(false);
    }
  }

  const problem = error && <p role="alert" className="flex items-start gap-2 text-sm font-medium text-danger">
    <TriangleAlert size={16} className="mt-0.5 shrink-0" />{error}</p>;

  if (!preview) return <section aria-label="Sonuç belgesi yükle" className={panel + ' space-y-3 print:hidden'}>
    <h2 className="font-semibold">{personal ? 'Kendi denemeni yükle' : 'Sonuç belgesi yükle'}</h2>
    {personal && <p className="text-sm">Bu denemeler yalnız senin hesabında görünür. Kurum sonuçlarını ve rehberlik uyarılarını etkilemez.</p>}
    <p className="max-w-3xl text-sm text-ink-muted">{personal ? 'Yalnız kendi sonucunu' : 'Tek öğrencinin sonucunu'} içeren metin tabanlı PDF (en çok 5 MB), Excel veya CSV (en çok 1 MB) seçin.
      Tabloda Ders, Konu Adı, SS, D, Y ve isteğe bağlı % ya da Ders, Konu, Doğru, Yanlış, Boş sütunları olmalı. Ders sütunu yoksa her bölümün üstünde Türkçe veya Matematik gibi açık bir ders başlığı bulunmalı. Belge saklanmaz, yalnız onayladığınız sonuçlar kaydedilir.</p>
    <div className="flex flex-wrap items-center gap-2">
      <label className={'relative inline-flex min-h-9 cursor-pointer items-center gap-2 rounded-control bg-accent px-3 py-1.5 text-sm font-medium text-white hover:bg-accent-hover has-focus-visible:outline-2 has-focus-visible:outline-offset-2 has-focus-visible:outline-accent-text ' + (busy ? 'opacity-60' : '')}>
        <FileUp size={16} />{busy ? 'Belge okunuyor…' : 'Belge seç'}
        <input ref={picker} type="file" accept=".pdf,.xlsx,.csv" disabled={busy} onChange={read} className="sr-only" />
      </label>
      <Button icon={Download} onClick={() => template('xlsx')}>Örnek Excel</Button>
      <Button icon={Download} onClick={() => template('csv')}>Örnek CSV</Button>
    </div>
    {problem}
    <p role="status" className="text-sm font-medium text-emerald-700 in-[.scheme-dark]:text-emerald-300">{message}</p>
  </section>;

  const lessons = byLesson(preview.topics, preview.divisor);
  const net = lessons.reduce((sum, row) => sum + row.net, 0);
  return <form onSubmit={save} noValidate aria-label="Sonuç önizleme" className={panel + ' space-y-4'}>
    <div>
      <h2 ref={heading} tabIndex={-1} className="focus-ring font-semibold">Önizleme · henüz kaydedilmedi</h2>
      <p className="wrap-anywhere text-sm text-ink-muted">{preview.file}</p>
    </div>
    <p className={'flex items-start gap-2 text-sm ' + (preview.name_checked ? '' : 'text-amber-700 in-[.scheme-dark]:text-amber-300')}>
      {preview.name_checked ? <><CircleCheck size={16} className="mt-0.5 shrink-0" />{personal ? 'Belgedeki ad hesabındaki adla eşleşti: ' : 'Belgedeki ad seçili öğrenciyle eşleşti: '}{preview.student_name}</>
        : <><TriangleAlert size={16} className="mt-0.5 shrink-0" />{preview.student_name ? 'Belgedeki ad gizlenmiş, karşılaştırılamadı.' : 'Belgede öğrenci adı bulunamadı.'} {personal ? 'Belgenin sana ait olduğunu kontrol et.' : 'Belgenin seçili öğrenciye ait olduğunu kontrol edin.'}</>}
    </p>
    {preview.skipped_tables > 0 && <p className="text-sm text-amber-700 in-[.scheme-dark]:text-amber-300">
      Belgedeki {preview.skipped_tables} tablo sonuç başlıklarını taşımadığı için alınmadı. Eksik ders olup olmadığını kontrol edin.</p>}
    <div className="grid gap-3 sm:grid-cols-2">
      <Input label="Deneme adı" required maxLength={100} value={title} onChange={e => { setTitle(e.target.value); setError(''); }} />
      <Input label="Sınav tarihi" type="date" required max={today()} value={date} onChange={e => { setDate(e.target.value); setError(''); }} />
    </div>
    <p className="text-sm tabular-nums">{lessons.length} ders, {preview.topics.length} konu, <strong>{number(net)} net</strong>. {preview.divisor} yanlış bir doğruyu götürür, boşlar neti etkilemez.</p>
    <TopicTable topics={preview.topics} divisor={preview.divisor} />
    {problem}
    <div className="flex flex-wrap justify-end gap-2">
      <Button aria-disabled={busy} onClick={() => { if (!busy) close(); }}>Vazgeç</Button>
      <Button type="submit" variant="primary" aria-disabled={busy}>{busy ? 'Kaydediliyor…' : 'Kontrol ettim, kaydet'}</Button>
    </div>
  </form>;
}

function Change({ value }) {
  if (value == null) return <span className="text-ink-muted">Önceki yok</span>;
  const tone = value > 0 ? 'text-emerald-700 in-[.scheme-dark]:text-emerald-300' : value < 0 ? 'text-danger' : 'text-ink-muted';
  return <span className={'tabular-nums ' + tone}>{value > 0 ? '+' : ''}{number(value)} net</span>;
}

function Suggestions({ exam, previous, onStudy }) {
  const rows = studySuggestions(exam, previous);
  return <section className={panel + ' space-y-3'}>
    <h2 className="font-semibold">Etüt önerileri</h2>
    <p className="text-sm text-ink-muted">{exam.title} denemesinde yanlış ve boş toplamı en yüksek konular.</p>
    {!rows.length ? <p className="text-sm">Bu denemede yanlış veya boş yok.</p> :
      <ul className="divide-y divide-line text-sm">{rows.map(row => <li key={row.key} className="flex flex-wrap items-center justify-between gap-3 py-3">
        <div className="min-w-0 flex-1 basis-60 wrap-anywhere">
          <span className="block text-xs text-ink-muted">{row.lesson}</span><strong className="font-medium">{row.name}</strong>
          <p className="tabular-nums text-ink-muted">{row.wrong} yanlış, {row.blank} boş, {row.questions} soru
            {row.before != null && ` · Önceki denemede ${row.before} kayıp`}</p>
          <p>{row.advice}</p>
        </div>
        <Button icon={CalendarPlus} aria-label={row.name + ' için etüt iste'} onClick={() => onStudy(row.subject)}>Etüt iste</Button>
      </li>)}</ul>}
  </section>;
}

function Analysis({ exams, personal, onStudy }) {
  const [chosen, choose] = useState(exams[0].id);
  const index = Math.max(0, exams.findIndex(exam => exam.id === chosen));
  const exam = exams[index];
  const previous = exams[index + 1];
  const lessons = compareExams(exam, previous);
  const weak = weakTopics(exams);
  const [lesson, setLesson] = useState('');
  const lessonNames = [...new Set(weak.map(row => row.lesson))];
  const visible = weak.filter(row => !lessonNames.includes(lesson) || row.lesson === lesson).slice(0, 12);
  const questions = lessons.reduce((sum, row) => sum + row.questions, 0);
  const before = previous && byLesson(previous.topics, previous.divisor).reduce((sum, row) => sum + row.questions, 0);

  return <>
    <div className="grid gap-4 lg:grid-cols-2">
      <section className={panel}>
        <h2 className="font-semibold">Net gelişimi</h2>
        <p className="mb-4 text-sm text-ink-muted">{exams.length === 1 ? 'Çizgi için en az iki deneme gerekir.' : `${exams.length} deneme, eskiden yeniye`}</p>
        <LineChart label="Denemelere göre net" unit=" net" height={72} className="max-h-40" points={chronological(exams).map(row => ({
          key: row.id, label: `${row.title}, ${formatDay(row.exam_date, shortDay)}`, value: row.net }))} />
        <div className="mt-2 flex justify-between text-xs tabular-nums text-ink-muted">
          <span>{formatDay(exams.at(-1).exam_date, shortDay)}</span>{exams.length > 1 && <span>{formatDay(exams[0].exam_date, shortDay)}</span>}
        </div>
      </section>
      <section className={panel}>
        <Input label="İncelenen deneme" value={exam.id} onChange={e => choose(e.target.value)}>
          {exams.map(row => <option key={row.id} value={row.id}>{row.title} · {formatDay(row.exam_date, shortDay)}</option>)}
        </Input>
        <h2 className="hidden font-semibold wrap-anywhere print:block">{exam.title} · {formatDay(exam.exam_date, shortDay)}</h2>
        <p className="mt-4 text-3xl font-semibold tabular-nums">{number(exam.net)} <span className="text-base font-medium">net</span> {personal && <span className="align-middle text-base"><Badge>Kişisel</Badge></span>}</p>
        <p className="text-sm tabular-nums text-ink-muted">{questions} soru · net oranı %{number(exam.percent)}</p>
        <p className="mt-2 text-sm">{previous ? <>Önceki deneme ({previous.title}) ile fark: <Change value={exam.net - previous.net} /></> : 'Karşılaştırılacak daha eski deneme yok.'}</p>
        {previous && before !== questions && <p className="mt-1 text-xs text-ink-muted">Soru sayıları farklı ({before} → {questions}). Net oranı farkı {number(exam.percent - previous.percent)} puan.</p>}
      </section>
    </div>
    {/* Kurum denemelerinde öğrenci yalnız onaylanan çalışmayı görür. */}
    {onStudy && personal && <Suggestions exam={exam} previous={previous} onStudy={onStudy} />}
    <div className="grid items-start gap-4 lg:grid-cols-2">
      <section className={panel + ' space-y-3'}>
        <h2 className="font-semibold">Ders sonuçları</h2>
        <ul className="divide-y divide-line text-sm">{lessons.map(row => <li key={row.key} className="py-2.5">
          <div className="flex flex-wrap justify-between gap-x-3"><strong className="wrap-anywhere">{row.lesson}</strong>
            <span className="tabular-nums">{number(row.net)} net · <Change value={row.change} /></span></div>
          <p className="tabular-nums text-ink-muted">{row.correct} doğru, {row.wrong} yanlış, {row.blank} boş</p>
        </li>)}</ul>
        <div className="hidden print:block"><TopicTable topics={exam.topics} divisor={exam.divisor} /></div>
        <details className="print:hidden"><summary className="focus-ring cursor-pointer text-sm font-medium text-accent-text">Tüm konuları göster</summary>
          <div className="mt-3"><TopicTable topics={exam.topics} divisor={exam.divisor} /></div></details>
      </section>
      <section className={panel + ' space-y-3'}>
        <h2 className="font-semibold">Tekrar edilecek konular</h2>
        <p className="text-sm text-ink-muted">Kayıtlı tüm denemelerde yanlış ve boş toplamı en yüksek konular.</p>
        {lessonNames.length > 1 && <Input label="Ders" value={lessonNames.includes(lesson) ? lesson : ''} onChange={e => setLesson(e.target.value)}>
          <option value="">Tüm dersler</option>{lessonNames.map(name => <option key={name}>{name}</option>)}
        </Input>}
        {lessonNames.includes(lesson) && <p className="hidden text-sm print:block">Ders: <strong>{lesson}</strong></p>}
        {!visible.length ? <p className="text-sm">Yanlış veya boş bırakılan konu yok.</p> :
          <ul className="divide-y divide-line text-sm">{visible.map(row => <li key={row.key} className="flex flex-wrap justify-between gap-x-3 py-2.5">
            <span className="min-w-0 wrap-anywhere"><span className="block text-xs text-ink-muted">{row.lesson}</span>{row.name}</span>
            <span className="text-right tabular-nums">{row.wrong} yanlış, {row.blank} boş<span className="block text-xs text-ink-muted">{row.questions} soruda, {row.exams} denemede</span></span>
          </li>)}</ul>}
      </section>
    </div>
  </>;
}
