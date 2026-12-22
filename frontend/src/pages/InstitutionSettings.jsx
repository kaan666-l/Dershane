import { useEffect, useState } from 'react';
import api from '../services/api';
import CalendarSettings from './CalendarSettings';

const tabs = ['Müsaitlik & Tatil', 'Derslikler', 'Veli bağlantısı', 'E-posta', 'Görünürlük', 'İşlem geçmişi'];
const visibility = '/tenants/me/visibility';
const smtp = '/tenants/me/smtp-settings';
const action = 'rounded-xl bg-indigo-600 px-4 py-2 font-medium text-white disabled:opacity-50';

export default function InstitutionSettings({ dark, staff, students }) {
  const [tab, setTab] = useState(tabs[0]);
  const [data, setData] = useState(null);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState('');
  const [message, setMessage] = useState('');
  const [version, setVersion] = useState(0);
  const teachers = staff.filter(s => (s.roles.includes('öğretmen') || s.roles.includes('öğrenci koçu')) && s.active !== false);
  const parents = staff.filter(s => s.roles.includes('veli') && s.active !== false);
  const field = `mt-1 block w-full rounded-xl border p-2.5 text-sm ${dark ? 'bg-slate-950 border-slate-700' : 'bg-white border-slate-300'}`;
  const rooms = tab === 'Derslikler';
  const mail = tab === 'E-posta';
  const directory = tab === 'Görünürlük';
  const history = tab === 'İşlem geçmişi';
  const url = rooms ? '/classrooms/' : directory ? visibility : history ? '/users/audit' : mail ? smtp : null;

  useEffect(() => {
    if (!url) return;
    const controller = new AbortController();
    api.get(url, { signal: controller.signal }).then(res => {
      if (!controller.signal.aborted) setData(res.data);
    }).catch(() => {
      if (!controller.signal.aborted) setError('Ayarlar alınamadı. Yeniden denemek için sekmeye tıklayın.');
    });
    return () => controller.abort();
  }, [url, version]);

  async function submit(event) {
    event.preventDefault();
    const form = event.currentTarget;
    const fields = Object.fromEntries(new FormData(form));
    setMessage('');
    setError('');
    setSaving(true);
    try {
      if (rooms) {
        const created = await api.post('/classrooms/', { ...fields, name: fields.name.trim() });
        setData(old => [...old, created.data]);
        setMessage('Derslik eklendi.');
      } else if (directory) {
        const result = await api.patch(visibility, { search_visible: fields.visible === 'on' });
        setData(result.data);
        setMessage('Görünürlük kaydedildi.');
      } else if (mail) {
        const clear = event.nativeEvent.submitter?.value === 'clear';
        if (clear) {
          for (const key of Object.keys(fields)) fields[key] = null;
        } else {
          if (!fields.smtp_password) delete fields.smtp_password;
          if (!fields.smtp_from_email) fields.smtp_from_email = null;
        }
        const result = await api.patch(smtp, fields);
        setData(result.data);
        setMessage(clear ? 'Kurumun özel e-posta ayarları kaldırıldı.' : 'SMTP ayarları kaydedildi.');
      } else {
        const result = await api.post('/users/link-parent', fields);
        setMessage(result.data.message);
      }
      form.reset();
    } catch (err) {
      const detail = err.response?.data?.detail;
      setError(typeof detail === 'string' ? detail : 'Kayıt yapılamadı. Alanları kontrol edin.');
    } finally {
      setSaving(false);
    }
  }

  return <section className="mx-auto max-w-5xl space-y-5">
    <h1 className="text-3xl font-bold">Kurum ayarları</h1>
    <nav className="flex flex-wrap gap-2">
      {tabs.map(name => <button key={name} disabled={saving} aria-pressed={tab === name}
        className={name === tab ? action : 'rounded-xl bg-slate-500/10 px-4 py-2'}
        onClick={() => { setTab(name); setMessage(''); setError(''); setData(null); setVersion(v => v + 1); }}>
        {name}
      </button>)}
    </nav>
    <div className={`space-y-4 rounded-2xl border p-6 ${dark ? 'border-slate-700 bg-slate-900' : 'border-slate-200 bg-white'}`}>
      {error && <p role="alert" className="text-rose-500">{error}</p>}
      {message && <p role="status" className="text-emerald-500">{message}</p>}
      {url && !data && !error && <p>Yükleniyor…</p>}
      {tab === tabs[0] && <CalendarSettings teachers={teachers} dark={dark} />}
      {history && data && <>
        <h2 className="font-semibold">Son 100 işlem</h2>
        {!data.length && <p>Henüz işlem yok.</p>}
        <ul className="divide-y divide-slate-500/20">{data.map((item, i) => (
          <li key={i} className="grid gap-1 py-3 text-sm sm:grid-cols-3">
            <span>{new Date(item.created_at).toLocaleString('tr-TR')}</span>
            <strong className="break-words">{item.first_name} {item.last_name}</strong>
            <span className="break-all">{item.version
              ? (item.action === 'ACCEPT' ? 'KVKK onayı' : 'KVKK onayı geri alındı') + ' · ' + item.version.slice(0, 8)
              : item.action + ' ' + item.path}</span>
          </li>
        ))}</ul>
      </>}
      {directory && data && <form onSubmit={submit} key={String(data.search_visible)} className="space-y-4">
        <label className="flex items-center gap-3 font-medium">
          <input type="checkbox" name="visible" defaultChecked={data.search_visible} disabled={saving} />
          Kurum adını giriş ekranındaki aramada göster
        </label>
        <p className="text-sm opacity-80">Gizli kurumlara kurum koduyla giriş yapılabilir.</p>
        <button disabled={saving} className={action}>Görünürlüğü kaydet</button>
      </form>}
      {rooms && data && <>
        <form onSubmit={submit}>
          <fieldset disabled={saving} className="grid items-end gap-3 md:grid-cols-4">
            <label>Derslik adı<input className={field} name="name" maxLength={100} required /></label>
            <label>Kapasite<input className={field} name="capacity" type="number" min="1" required /></label>
            <label>Sınıf seviyesi<input className={field} name="grade_level" type="number" min="0" defaultValue="0" required /></label>
            <button className={action}>Derslik ekle</button>
          </fieldset>
        </form>
        {!data.length && <p>Henüz derslik yok.</p>}
        <ul>{data.map(r => <li className="flex justify-between border-b border-slate-500/20 py-3" key={r.id}>
          <strong>{r.name}</strong><span>{r.grade_level > 0 ? r.grade_level + '. sınıf · ' : ''}{r.capacity} kişi</span>
        </li>)}</ul>
      </>}
      {tab === 'Veli bağlantısı' && <form onSubmit={submit}>
        <fieldset disabled={saving} className="grid gap-4">
          <label>Veli<select name="parent_id" className={field} required defaultValue="">
            <option value="">Veli seçin</option>
            {parents.map(p => <option value={p.id} key={p.id}>{p.name} · {p.email}</option>)}
          </select></label>
          <label>Öğrenci<select name="student_id" className={field} required defaultValue="">
            <option value="">Öğrenci seçin</option>
            {students.filter(s => s.status !== 'Pasif').map(s => <option value={s.id} key={s.id}>{s.name} · {s.grade}</option>)}
          </select></label>
          <p className="text-sm">Bir veliye birden fazla öğrenci bağlayabilirsiniz. Veli her öğrencinin etütlerini ve yoklama geçmişini ayrı görür.</p>
          <button className={action}>Öğrenciyi veliye bağla</button>
        </fieldset>
      </form>}
      {mail && data && <form onSubmit={submit} key={JSON.stringify(data)}>
        <fieldset disabled={saving} className="grid gap-4 md:grid-cols-2">
          <legend className="mb-4 text-lg font-semibold">{data.name} · SMTP</legend>
          <label>Sunucu<input className={field} name="smtp_server" defaultValue={data.smtp_server || ''} required /></label>
          <label>Port<input className={field} type="number" name="smtp_port" min="1" max="65535" defaultValue={data.smtp_port || 587} required /></label>
          <label>Kullanıcı<input className={field} name="smtp_username" defaultValue={data.smtp_username || ''} required /></label>
          <label>Gönderen adresi<input className={field} type="email" name="smtp_from_email" defaultValue={data.smtp_from_email || ''} /></label>
          <label className="md:col-span-2">Parola<input className={field} name="smtp_password" type="password" autoComplete="new-password" />
            <small>Sunucu, port veya kullanıcı değişirse parolayı yeniden girin. Diğer değişikliklerde boş bırakabilirsiniz.</small>
          </label>
          <button className={action}>Ayarları kaydet</button>
          {data.smtp_server && <button value="clear" formNoValidate>Sistem ayarlarına dön</button>}
        </fieldset>
      </form>}
    </div>
  </section>;
}
