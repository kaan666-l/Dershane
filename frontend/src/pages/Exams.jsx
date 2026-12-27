import { useEffect, useState } from 'react';
import api from '../services/api';

const url = '/api/v1/guidance/exams';
const field = 'w-full min-w-0 rounded-xl border border-slate-500/50 bg-transparent p-2.5 text-sm';
const card = 'space-y-4 rounded-2xl border border-slate-500/25 p-4 sm:p-6';
const counts = { correct: 'Doğru', wrong: 'Yanlış', blank: 'Boş' };

export default function Exams({ students, studentId, divisor }) {
  const [selected, select] = useState(studentId || '');
  return <section className="space-y-5">
    <h1 className="text-3xl font-bold">Deneme Analizi</h1>
    {students && <select className={field} aria-label="Öğrenci" value={selected} onChange={e => select(e.target.value)}>
      <option value="">Öğrenci seçin</option>
      {students.filter(s => s.status === 'Aktif').map(s => <option value={s.id} key={s.id}>{s.name} · {s.grade}</option>)}
    </select>}
    {selected && <Results divisor={divisor} key={selected} studentId={selected} editable={Boolean(students)} />}
  </section>;
}

function Results({ studentId, editable, divisor }) {
  const [rows, setRows] = useState(null);
  const [version, refresh] = useState(0);
  const [topics, setTopics] = useState([0]);
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);
  useEffect(() => {
    const controller = new AbortController();
    api.get(url + '/' + studentId, { signal: controller.signal })
      .then(({ data }) => { if (!controller.signal.aborted) setRows(data); })
      .catch(() => { if (!controller.signal.aborted) setError('Sonuçlar alınamadı.'); });
    return () => controller.abort();
  }, [studentId, version]);

  async function save(event) {
    event.preventDefault();
    const form = event.currentTarget;
    const data = new FormData(form);
    setBusy(true);
    setError('');
    try {
      await api.post(url, {
        student_id: studentId, title: data.get('title'), exam_date: data.get('date'),
        topics: topics.map(i => ({
          topic: data.get('topic' + i), correct: Number(data.get('correct' + i)),
          wrong: Number(data.get('wrong' + i)), blank: Number(data.get('blank' + i)),
        })),
      });
      form.reset();
      setTopics([0]);
      refresh(v => v + 1);
    } catch (err) {
      const detail = err.response?.data?.detail;
      setError(typeof detail === 'string' ? detail : 'Tarihi, konu tekrarlarını ve soru sayılarını kontrol edin.');
    } finally {
      setBusy(false);
    }
  }

  return <>
    {editable && <form className={card} onSubmit={save}>
      <div className="grid gap-3 sm:grid-cols-2">
        <label>Deneme adı<input className={field} name="title" maxLength={100} required /></label>
        <label>Tarih<input className={field} name="date" type="date" required /></label>
      </div>
      {topics.map(i => <div key={i} className="grid grid-cols-3 items-end gap-2 sm:grid-cols-[2fr_1fr_1fr_1fr_auto]">
        <label className="col-span-3 sm:col-span-1">Ders ve konu<input className={field} name={'topic' + i} maxLength={100} required /></label>
        {Object.entries(counts).map(([name, label]) => <label key={name}>{label}
          <input className={field + ' tabular-nums'} type="number" name={name + i} min="0" max="500" required defaultValue="0" />
        </label>)}
        {topics.length > 1 && <button type="button" onClick={() => setTopics(topics.filter(t => t !== i))} className="p-2 text-sm">Kaldır</button>}
      </div>)}
      <p className="text-sm opacity-80">{divisor} yanlış bir doğruyu götürür. Boşlar neti etkilemez.</p>
      <div className="flex flex-wrap justify-between gap-2">
        <button type="button" disabled={topics.length >= 100} onClick={() => setTopics([...topics, topics.at(-1) + 1])}>+ Konu ekle</button>
        <button disabled={busy} className="rounded-xl bg-indigo-600 px-4 py-2 text-white">Denemeyi kaydet</button>
      </div>
    </form>}
    {error && <p role="alert">{error}</p>}
    {rows?.length === 0 && <p>Bu öğrenciye ait deneme yok.</p>}
    {rows?.map(row => <article key={row.id} className={card}>
      <header className="flex flex-wrap justify-between gap-3">
        <strong className="break-all">{row.title} · {row.exam_date.split('-').reverse().join('.')}</strong>
        <span className="tabular-nums">{row.net.toLocaleString('tr-TR')} net · %{row.percent.toFixed(1)} net oranı</span>
      </header>
      {row.topics.map(t => <div key={t.topic} className="flex flex-wrap justify-between gap-2 border-t border-slate-500/20 pt-3 text-sm">
        <span className="break-all">{t.topic}</span>
        <span className="tabular-nums">{t.correct} D · {t.wrong} Y · {t.blank} B · {(t.correct - t.wrong / row.divisor).toLocaleString('tr-TR')} net</span>
      </div>)}
    </article>)}
  </>;
}
