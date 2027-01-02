import { useEffect, useState } from 'react';
import api from '../services/api';
import { reasonOf } from '../services/schoolLanguage';

const weekdays = ['Pazartesi', 'Salı', 'Çarşamba', 'Perşembe', 'Cuma', 'Cumartesi', 'Pazar'];
const stamp = value => new Date(value).toLocaleString('tr-TR', {
  timeZone: 'Europe/Istanbul', dateStyle: 'short', timeStyle: 'short',
});
const action = 'rounded-xl bg-indigo-600 px-4 py-2 text-sm font-medium text-white disabled:opacity-50';

export default function CalendarSettings({ teachers, dark }) {
  const [selected, setSelected] = useState('');
  const teacher = teachers.find(t => t.id === selected) || teachers[0];
  const teacherId = teacher?.id;
  const [data, setData] = useState(null);
  const [version, setVersion] = useState(0);
  const [saving, setSaving] = useState(false);
  const [message, setMessage] = useState('');
  const [error, setError] = useState('');
  const field = `block mt-1 w-full rounded-xl border p-2.5 text-sm ${dark ? 'bg-slate-950 border-slate-700' : 'bg-white border-slate-300'}`;

  useEffect(() => {
    const controller = new AbortController();
    const signal = controller.signal;
    setData(null);
    setError('');
    Promise.all([
      api.get('/holidays/', { signal }),
      teacherId && api.get('/availability/', { params: { teacher_id: teacherId }, signal }),
    ]).then(([calendar, hours]) => {
      if (!signal.aborted) setData({ ...calendar.data, windows: hours?.data || [] });
    }).catch(() => {
      if (!signal.aborted) setError('Takvim yüklenemedi.');
    });
    return () => controller.abort();
  }, [teacherId, version]);

  async function save(request, form) {
    setSaving(true);
    setMessage('');
    setError('');
    try {
      const response = await request;
      form?.reset();
      setMessage(response.data?.message || (form ? 'Müsaitlik eklendi.' : 'Kayıt kaldırıldı.'));
      setVersion(v => v + 1);
    } catch (err) {
      setError(reasonOf(err, 'Takvim güncellenemedi. Alanları kontrol edin.'));
    } finally {
      setSaving(false);
    }
  }

  function submit(event) {
    event.preventDefault();
    const form = event.currentTarget;
    const body = new FormData(form);
    const values = Object.fromEntries(body);
    if (form.name === 'upload') {
      return save(api.postForm('/availability/upload-document/' + teacherId, body), form);
    }
    if (form.name === 'availability') {
      return save(api.post('/availability/', { ...values, teacher_id: teacherId }), form);
    }
    if (values.start >= values.end) {
      setMessage('');
      setError('Bitiş başlangıçtan sonra olmalı.');
      return;
    }
    const leave = values.kind === 'leave';
    const target = leave ? { teacher_id: teacherId, reason: values.name.trim() } : { name: values.name.trim() };
    save(api.post(leave ? '/holidays/teacher-leaves' : '/holidays/', {
      ...target, start_datetime: values.start + ':00+03:00', end_datetime: values.end + ':00+03:00',
    }), form);
  }

  function entry(path, text) {
    return <li key={path} className="flex items-center justify-between gap-4 border-b border-slate-500/20 py-2 text-sm">
      <span>{text}</span>
      <button type="button" className="text-rose-500" onClick={() => save(api.delete(path))}>Kaldır</button>
    </li>;
  }

  return <section className="min-w-0 space-y-4">
    <div className="flex flex-wrap items-end justify-between gap-3">
      <label className="min-w-0 grow">Öğretmen
        <select disabled={saving || !teachers.length} className={field} value={teacherId || ''}
          onChange={e => { setSelected(e.target.value); setData(null); setMessage(''); }}>
          {!teachers.length && <option value="">Aktif öğretmen yok</option>}
          {teachers.map(t => <option key={t.id} value={t.id}>{t.name}</option>)}
        </select><small>Programını düzenleyeceğiniz kişiyi seçin.</small>
      </label>
      <button className="rounded-xl bg-slate-500/10 px-4 py-2" disabled={saving}
        onClick={() => setVersion(v => v + 1)}>Yenile</button>
    </div>
    {message && <p role="status" className="text-emerald-500">{message}</p>}
    {error && <p role="alert" className="text-rose-500">{error}</p>}
    {!data && !error && <p>Takvim yükleniyor…</p>}
    {data && <fieldset key={teacherId} disabled={saving} className="grid min-w-0 gap-6 lg:grid-cols-2">
      {teacherId && <div className="min-w-0 space-y-4">
        <h2 className="text-lg font-semibold">Haftalık müsaitlik · Türkiye saati</h2>
        <form name="availability" onSubmit={submit} className="grid grid-cols-2 gap-3">
          <label className="col-span-2">Gün<select className={field} name="day_of_week">
            {weekdays.map((day, i) => <option key={day} value={i}>{day}</option>)}
          </select><small>Bu aralık her hafta tekrarlanır.</small></label>
          <label>Başlangıç<input className={field} type="time" name="start_time" required /><small>İlk uygun saat.</small></label>
          <label>Bitiş<input className={field} type="time" name="end_time" required /><small>Son uygun saat.</small></label>
          <button className={action + ' col-span-2'}>Müsaitlik ekle</button>
        </form>
        {!data.windows.length ? <p className="text-sm">Haftalık saat kısıtı yok. İlk kayıtla birlikte sadece tanımlı aralıklar kullanılabilir.</p> :
          <ul>{data.windows.map(w => entry('/availability/' + w.id,
            weekdays[w.day_of_week] + ' · ' + w.start_time.slice(0, 5) + ' – ' + w.end_time.slice(0, 5)))}</ul>}
        <details className="print:hidden">
          <summary className="cursor-pointer font-medium">Ders programından aktar</summary>
          <form name="upload" onSubmit={submit} className="mt-3 space-y-3 text-sm">
            <p>PDF veya Excel dosyasında Gün, Başlangıç ve Bitiş sütunlarını kullanın. Pazartesi için 0, Pazar için 6 yazın. En fazla 5 MB.</p>
            <input type="file" className={field} accept=".pdf,.xlsx,.xls" name="file" required />
            <p>Çalışma saatlerindeki boş saatler bu öğretmenin haftalık programının yerini alır.</p>
            <button className={action}>Programı değiştir</button>
          </form>
        </details>
      </div>}
      <div className="min-w-0 space-y-4">
        <h2 id="tatiller" tabIndex={-1} className="scroll-mt-4 text-lg font-semibold">Kurum tatili ve öğretmen izni</h2>
        <form name="closure" onSubmit={submit} className="grid gap-3">
          <label>Kayıt türü<select className={field} name="kind">
            <option value="holiday">Kurum tatili · tüm öğretmenler</option>
            {teacherId && <option value="leave">İzin · {teacher.name}</option>}
          </select><small>Tatil herkesi, izin yalnız seçilen kişiyi kapsar.</small></label>
          <label>Ad veya açıklama<input name="name" maxLength={150} required className={field} /><small>Takvimde görünecek kısa adı yazın.</small></label>
          <label>Başlangıç (Türkiye saati)<input name="start" type="datetime-local" required className={field} /><small>Tatil veya iznin başlayacağı an.</small></label>
          <label>Bitiş (Türkiye saati)<input name="end" type="datetime-local" required className={field} /><small>Yeniden ders yapılabilecek ilk saat.</small></label>
          <button className={action}>Takvime ekle</button>
        </form>
        <p className="text-sm opacity-80">Türkiye resmî tatilleri otomatik kontrol edilir. Yarım günler saat 13.00’te başlar.</p>
        <ul>
          {data.holidays.map(h => entry('/holidays/' + h.id, h.name + ' · ' + stamp(h.start_datetime) + ' – ' + stamp(h.end_datetime)))}
          {data.leaves.filter(l => l.teacher_id === teacherId).map(l => entry('/holidays/teacher-leaves/' + l.id,
            'İzin · ' + (l.reason || teacher.name) + ' · ' + stamp(l.start_datetime) + ' – ' + stamp(l.end_datetime)))}
        </ul>
      </div>
    </fieldset>}
  </section>;
}
