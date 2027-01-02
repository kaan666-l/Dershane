import { useEffect, useState } from 'react';
import ConfirmDialog from '../components/ConfirmDialog';
import Input from '../components/Input';
import api from '../services/api';
import { changeOf, dayName, dayOf, spanOf, whyTeacher } from '../services/lessonWeek';
import { reasonOf } from '../services/schoolLanguage';

const choice = 'flex cursor-pointer items-start gap-3 rounded-control border border-line px-3 py-2 has-checked:border-accent has-checked:bg-accent-soft';

function Choice({ name, value, current, onChange, title, children }) {
  return <label className={choice}>
    <input type="radio" name={name} value={value} checked={current === value} onChange={() => onChange(value)} className="focus-ring mt-1.5 shrink-0 accent-accent" />
    <span className="min-w-0"><span className="block font-medium">{title}</span>{children && <span className="block text-ink-muted">{children}</span>}</span>
  </label>;
}

// Yalnız seçilen günün dersi değişir. Öneriler yardımdır, çakışmayı kaydederken sunucu yeniden denetler.
export default function LessonChange({ hour, teachers, onClose, onDone }) {
  const url = `/class-schedules/${hour.lesson_id}/days/${hour.origin}`;
  const changed = hour.state !== 'usual';
  const [options, setOptions] = useState(null);
  const [values, setValues] = useState({ way: 'teacher', substitute: '', teacher: hour.teacher_id, slot: '', day: '', time: '' });
  const set = change => setValues(current => ({ ...current, ...change }));
  const { way, substitute, teacher, slot } = values;

  useEffect(() => {
    const controller = new AbortController();
    setOptions(null);
    api.get(url + '/options', { params: { teacher_id: teacher === hour.teacher_id ? undefined : teacher }, signal: controller.signal })
      .then(({ data }) => setOptions(data)).catch(() => { if (!controller.signal.aborted) setOptions(false); });
    return () => controller.abort();
  }, [url, teacher, hour.teacher_id]);

  async function confirm() {
    const body = way === 'restore' ? null : changeOf(values, hour);
    if (typeof body === 'string') return body;
    try {
      await (body ? api.put(url, body, { timeout: 15000 }) : api.delete(url, { timeout: 15000 }));
    } catch (error) {
      // Yanıt yoksa veya sunucu hata verdiyse sonuç belirsizdir, pencere yeniden göndermez.
      if (!(error.response?.status < 500)) throw error;
      return reasonOf(error, 'Ders değiştirilemedi. Seçiminizi kontrol edin.');
    }
  }

  const loading = options === null ? <p role="status">Uygun seçenekler aranıyor…</p>
    : options === false ? <p role="status">Öneriler alınamadı. Pencereyi kapatıp yeniden açın.</p> : null;
  return <ConfirmDialog title="Bu dersi değiştir" confirmLabel={way === 'cancel' ? 'O günkü dersi kaldır' : way === 'restore' ? 'Programdaki hâline döndür' : 'Değişikliği kaydet'}
    onConfirm={confirm} onClose={onClose} onDone={onDone}>
    <p className="mb-3"><strong>{hour.subject}</strong> · {hour.classroom} · {hour.teacher}<br />{dayName(dayOf(hour.start_datetime))} {spanOf(hour)}</p>
    <div role="radiogroup" aria-label="Yapılacak değişiklik" className="space-y-2">
      <Choice name="way" value="teacher" current={way} onChange={value => set({ way: value })} title="Derse başka öğretmen girsin">Gün ve saat aynı kalır.</Choice>
      {way === 'teacher' && <div role="radiogroup" aria-label="Derse girecek öğretmen" className="max-h-64 space-y-2 overflow-y-auto border-l-2 border-line py-1 pl-3">
        {loading || (options.closed ? <p>{options.closed}. O gün kimse ders veremez, dersi başka bir saate alabilirsiniz.</p>
          : !options.teachers.length ? <p>Bu saatte boş öğretmen yok. Dersi başka bir saate alabilirsiniz.</p>
            : options.teachers.map(person => <Choice key={person.id} name="substitute" value={person.id} current={substitute}
              onChange={value => set({ substitute: value })} title={person.name}>{whyTeacher(person)}</Choice>))}
      </div>}
      <Choice name="way" value="time" current={way} onChange={value => set({ way: value })} title="Ders başka bir saatte yapılsın">Telafi günü ve saati seçilir.</Choice>
      {way === 'time' && <div className="space-y-2 border-l-2 border-line py-1 pl-3">
        <Input label="Dersi verecek öğretmen" value={teacher} onChange={event => set({ teacher: event.target.value, slot: '' })}>
          {!teachers.some(person => person.id === hour.teacher_id) && <option value={hour.teacher_id}>{hour.teacher}</option>}
          {teachers.map(person => <option key={person.id} value={person.id}>{person.first_name} {person.last_name}</option>)}
        </Input>
        <div role="radiogroup" aria-label="Yeni saat" className="max-h-64 space-y-2 overflow-y-auto">
          {loading || <>{!options.slots.length && <p>Önümüzdeki üç haftada herkesin boş olduğu bir saat bulunamadı.</p>}
            {options.slots.map(free => <Choice key={free.start_datetime} name="slot" value={free.start_datetime} current={slot}
              onChange={value => set({ slot: value })} title={`${dayName(dayOf(free.start_datetime))} ${spanOf(free)}`}>
              {free.with_class ? 'Sınıfın o gün başka dersi de var.' : 'Sınıfın o gün başka dersi yok.'}</Choice>)}</>}
          <Choice name="slot" value="other" current={slot} onChange={value => set({ slot: value })} title="Başka bir gün ve saat yazacağım" />
        </div>
        {slot === 'other' && <div className="grid gap-3 sm:grid-cols-2">
          <Input label="Yeni gün" type="date" required value={values.day} onChange={event => set({ day: event.target.value })} />
          <Input label="Yeni başlangıç" type="time" required value={values.time} onChange={event => set({ time: event.target.value })} help="Dersin süresi aynı kalır." />
        </div>}
      </div>}
      {hour.state !== 'cancelled' && <Choice name="way" value="cancel" current={way} onChange={value => set({ way: value })} title="Ders o gün yapılmasın">Sonraki haftalar değişmez.</Choice>}
      {changed && <Choice name="way" value="restore" current={way} onChange={value => set({ way: value })} title="Programdaki hâline dönsün">Öğretmen ve saat haftalık programdaki gibi olur.</Choice>}
    </div>
    <p className="mt-3 text-ink-muted">Bildirim tercihi açıksa sınıftaki öğrencilere, velilerine ve öğretmenlere son hâli bildirilir.</p>
  </ConfirmDialog>;
}
