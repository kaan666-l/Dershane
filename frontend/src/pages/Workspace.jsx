import { useEffect, useState } from 'react';
import api from '../services/api';
import AccountCode from './AccountCode';
import SecondStep from './SecondStep';
import Sessions from './Sessions';
import { plainText } from '../services/schoolLanguage';

function Privacy() {
  const [state, setState] = useState(null);
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);
  useEffect(() => {
    const controller = new AbortController();
    api.get('/users/me/privacy', { signal: controller.signal })
      .then(res => setState(res.data))
      .catch(() => { if (!controller.signal.aborted) setError('Bilgilendirme alınamadı.'); });
    return () => controller.abort();
  }, []);

  async function change() {
    setError('');
    setBusy(true);
    try {
      const res = await api.post('/users/me/privacy', { version: state.version, accepted: !state.accepted });
      setState(res.data);
    } catch {
      setError('Tercih kaydedilemedi. Sayfayı yenileyip tekrar deneyin.');
    } finally {
      setBusy(false);
    }
  }

  return <section className="space-y-3 border-t border-slate-500/30 pt-4 text-sm">
    <h2 className="text-base font-semibold">Aydınlatma metni (KVKK)</h2>
    {error && <p role="alert">{error}</p>}
    {state && <>
      <p>Sürüm {state.label}{state.effective && ' · ' + state.effective.split('-').reverse().join('.')}</p>
      {!state.accepted && <p className="rounded-xl bg-amber-500/15 p-3 font-medium">Güncel metin için okuma onayınız bekleniyor.</p>}
      <p className="max-w-3xl whitespace-pre-line break-words leading-6">{state.notice}</p>
      {state.retention && <p className="break-words">Saklama süresi · {state.retention}</p>}
      {state.changed_at && <p role="status">{state.accepted ? 'Onaylandı' : 'Onay geri alındı'} · {new Date(state.changed_at).toLocaleString('tr-TR')}</p>}
      <button disabled={busy} onClick={change} className="rounded-xl bg-indigo-600 px-4 py-2 text-white disabled:opacity-50">
        {state.accepted ? 'Onayı geri al' : 'Bilgilendirmeyi okudum'}
      </button>
    </>}
  </section>;
}

export function Profile({ me, role, students, dark }) {
  const fields = [['Ad soyad', me.first_name + ' ' + me.last_name], ['E-posta', me.email],
    ['Rol', role], ['Kurum', me.tenant_name], ['Eğitim dönemi', me.term],
    ['Kurum telefonu', me.office_phone], ['Kurum adresi', me.address], ['Destek e-postası', me.contact], ['Hesap durumu', me.is_active ? 'Aktif' : 'Pasif'],
    ['Branş', me.branch], ['Sınıf', me.class_branch || me.classroom_name || me.grade_level], ['Telefon', me.phone]];
  return <section className={'space-y-5 rounded-2xl border p-5 md:p-7 ' + (dark ? 'bg-slate-900 border-slate-800' : 'bg-white border-slate-200')}>
    <h1 className="text-2xl font-bold">Profilim</h1>
    <dl className="grid gap-5 sm:grid-cols-2 lg:grid-cols-3">
      {fields.filter(([, value]) => value).map(([label, value]) => <div key={label}>
        <dt className="text-sm opacity-70">{label}</dt><dd className="font-semibold [overflow-wrap:anywhere]">{value}</dd>
      </div>)}
    </dl>
    {!['OGRENCI', 'VELI'].includes(me.role) && <SecondStep />}
    <Sessions />
    <Privacy />
    {me.email_verified ? <p className="text-sm">E-posta doğrulandı.</p> : <AccountCode />}
    {students?.length > 0 && <div className="border-t border-slate-500/20 pt-4 space-y-2">
      <h2 className="font-bold">Bağlı öğrenciler</h2>
      {students.map(s => <p key={s.id}>{s.first_name} {s.last_name} {(s.class_branch || s.classroom_name) && '· ' + (s.class_branch || s.classroom_name)}</p>)}
    </div>}
  </section>;
}

export function Risks({ students }) {
  const [risks, setRisks] = useState(null);
  const [resolved, setResolved] = useState(false);
  const [saving, setSaving] = useState(false);
  async function resolve(event, id) {
    event.preventDefault();
    setSaving(true);
    try {
      const note = new FormData(event.currentTarget).get('note');
      await api.patch('/guidance/risks/' + id + '/resolve', { note });
      setRisks(rows => rows.filter(row => row.id !== id));
    } catch {
      setFailed(true);
    } finally {
      setSaving(false);
    }
  }
  const [failed, setFailed] = useState(false);
  useEffect(() => {
    const controller = new AbortController();
    api.get('/guidance/risks', { params: { resolved }, signal: controller.signal })
      .then(({ data }) => { if (!controller.signal.aborted) setRisks(data); })
      .catch(() => { if (!controller.signal.aborted) setFailed(true); });
    return () => controller.abort();
  }, [resolved]);
  return <section className="space-y-3 rounded-2xl border border-slate-500/20 p-5">
    <div className="flex flex-wrap items-center justify-between gap-2">
      <h2 className="text-lg font-bold">Rehberlik · {resolved ? 'Çözülen' : 'Açık'} risk kayıtları</h2>
      <button disabled={saving} onClick={() => { setRisks(null); setFailed(false); setResolved(!resolved); }}
        className="rounded-lg bg-slate-500/10 px-3 py-2 text-sm">{resolved ? 'Açık kayıtlar' : 'Çözülenler'}</button>
    </div>
    {failed ? <p role="alert">Risk kayıtları alınamadı.</p> : !risks ? <p>Yükleniyor…</p> :
      !risks.length ? <p>Bu listede kayıt yok.</p> : risks.map(r => <div key={r.id} className="grid gap-1 border-t border-slate-500/20 pt-3 text-sm sm:grid-cols-[1fr_6rem_2fr]">
        <strong>{students.find(s => s.id === r.student_id)?.name || 'Öğrenci'}</strong>
        <span className="font-medium text-amber-600">{{ LOW: 'Düşük', MEDIUM: 'Orta', HIGH: 'Yüksek', CRITICAL: 'Kritik' }[r.risk_level] || 'Belirtilmedi'}</span>
        <span className="break-words">{plainText(r.reason)}</span>
        {resolved ? <p className="sm:col-span-3 break-words">{r.resolution} {r.resolved_at && new Date(r.resolved_at).toLocaleString('tr-TR')}</p>
          : <form onSubmit={event => resolve(event, r.id)} className="sm:col-span-3 flex flex-wrap gap-2 py-2">
            <input name="note" required maxLength={500} placeholder="Çözüm notu" aria-label="Çözüm notu"
              className="min-w-0 flex-1 rounded-lg border border-slate-500 p-2" />
            <button disabled={saving} className="rounded-lg bg-indigo-600 px-4 text-white">Çözüldü</button>
          </form>}
      </div>)}
  </section>;
}
