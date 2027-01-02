import { useEffect, useRef, useState } from 'react';
import Badge from '../components/Badge';
import Button from '../components/Button';
import Input from '../components/Input';
import Skeleton from '../components/Skeleton';
import api from '../services/api';
import { permissionText, ways } from '../services/candidates';
import { reasonOf } from '../services/schoolLanguage';

const relations = { anne: 'Anne', baba: 'Baba', vasi: 'Vasi', diger: 'Diğer' };
const choice = 'flex min-w-0 cursor-pointer items-start gap-3 rounded-control border border-line p-3';
const tick = 'focus-ring mt-0.5 size-4 shrink-0 accent-accent';
const unsure = 'Kayıt doğrulanamadı. Pencereyi kapatıp yeniden açarak kontrol edin.';
const dated = value => new Date(value).toLocaleDateString('tr-TR', { timeZone: 'Europe/Istanbul', dateStyle: 'medium' });

// link boşsa yeni bağ kurulur. Taksit yetkisini yalnız müdür verir.
function Rights({ link, parents, manager, busy, onSubmit, onCancel }) {
  return <form onSubmit={onSubmit} noValidate aria-label={link ? link.name + ' yetkileri' : 'Veli bağla'} className="space-y-4">
    <fieldset disabled={busy} className="min-w-0 space-y-4">
      {!link && <Input label="Veli" name="parent_id" required defaultValue="">
        <option value="">Veli seçin</option>
        {parents.map(parent => <option key={parent.id} value={parent.id}>{parent.name} · {parent.email}</option>)}
      </Input>}
      <Input label="Yakınlığı" name="relation" defaultValue={link?.relation || ''}>
        <option value="">Belirtilmedi</option>
        {Object.entries(relations).map(([key, name]) => <option key={key} value={key}>{name}</option>)}
      </Input>
      <div className="grid gap-2 sm:grid-cols-2">
        <label className={choice}><input type="checkbox" name="guardian" className={tick} defaultChecked={link ? link.guardian : true} />
          <span><strong className="block">Yetkili veli</strong>Yoklama, ders programı, ödev, deneme ve öğretmen notlarını görür, bunlarla ilgili bildirim alır.</span></label>
        <label className={choice}><input type="checkbox" name="payer" className={tick} disabled={!manager} defaultChecked={Boolean(link?.payer)} />
          <span><strong className="block">Ödeme sorumlusu</strong>Sözleşme ve taksitleri görür, taksit hatırlatması alır.{!manager && ' Bunu yalnız müdür değiştirebilir.'}</span></label>
      </div>
      {!link?.verified_at && <label className={choice}><input type="checkbox" name="confirmed" className={tick} />
        <span><strong className="block">Kimliğini ve öğrenciyle bağını kontrol ettim</strong>Velayet kararı varsa ona da bakın. Kontrol eden olarak adınız ve tarih kaydedilir.</span></label>}
    </fieldset>
    <div className="flex flex-wrap justify-end gap-2">
      <Button aria-disabled={busy} onClick={() => { if (!busy) onCancel(); }}>Vazgeç</Button>
      <Button type="submit" variant="primary" aria-disabled={busy}>{busy ? 'Kaydediliyor…' : link ? 'Kaydet' : 'Veliyi bağla'}</Button>
    </div>
  </form>;
}

// parents yalnız müdürde doludur, kişi listesini yalnız müdür görür.
export default function StudentContacts({ student, parents, manager, onNumber }) {
  const [data, setData] = useState(null);
  const [version, setVersion] = useState(0);
  const [open, setOpen] = useState(null); // 'new', 'number', 'emergency', 'edit-…' veya 'end-…'
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const [message, setMessage] = useState('');
  const problem = useRef(null);
  const result = useRef(null);
  const base = `/users/${student.id}`;

  useEffect(() => {
    const controller = new AbortController();
    api.get(base + '/parents', { signal: controller.signal }).then(({ data: found }) => { if (!controller.signal.aborted) setData(found); })
      .catch(() => { if (!controller.signal.aborted) setError('Veli bilgileri alınamadı.'); });
    return () => controller.abort();
  }, [base, version]);
  useEffect(() => { if (error) problem.current.focus(); }, [error]);
  useEffect(() => { if (message) result.current.focus(); }, [message]);

  const show = next => { setOpen(next); setError(''); setMessage(''); };

  async function save(request, done) {
    if (busy) return;
    setBusy(true);
    setError('');
    try {
      await request();
      setOpen(null);
      setMessage(done);
      setVersion(value => value + 1);
    } catch (err) {
      setError(reasonOf(err, unsure));
    } finally {
      setBusy(false);
    }
  }

  function saveRights(event, link) {
    event.preventDefault();
    const form = new FormData(event.currentTarget);
    const confirmed = form.has('confirmed');
    const rights = { relation: form.get('relation') || null, guardian: form.has('guardian'), confirmed,
      ...(manager && { payer: form.has('payer') }) };
    if (!link && !form.get('parent_id')) return setError('Listeden veliyi seçin.');
    if (!rights.guardian && !(manager ? rights.payer : link?.payer)) {
      return setError('En az bir yetki seçin. Hiçbirini görmeyecekse bağı kaldırın.');
    }
    if (!link && !confirmed) return setError('Önce kişinin kimliğini ve öğrenciyle bağını kontrol ettiğinizi onaylayın.');
    return link ? save(() => api.patch(`${base}/parents/${link.id}`, rights, { timeout: 10000 }), link.name + ' için yetkiler kaydedildi.')
      : save(() => api.post('/users/link-parent', { ...rights, student_id: student.id, parent_id: form.get('parent_id') }, { timeout: 10000 }),
        'Veli bağlandı.');
  }

  function saveEmergency(event) {
    event.preventDefault();
    const form = new FormData(event.currentTarget);
    const [name, phone] = ['name', 'phone'].map(key => form.get(key).trim());
    if (Boolean(name) !== Boolean(phone)) return setError('Acil durum kişisinin adını ve telefonunu birlikte yazın.');
    if (phone && !/^\+?[0-9][0-9 ()-]{6,}$/.test(phone)) return setError('Telefonu rakamlarla yazın, örneğin 0555 000 00 00.');
    return save(() => api.put(base + '/emergency-contact', name ? { name, phone } : {}, { timeout: 10000 }),
      name ? 'Acil durum kişisi kaydedildi.' : 'Acil durum kişisi silindi.');
  }

  function saveNumber(event) {
    event.preventDefault();
    const number = new FormData(event.currentTarget).get('number').trim() || null;
    return save(async () => {
      await api.put(base + '/student-number', { number }, { timeout: 10000 });
      onNumber();
    }, number ? 'Öğrenci numarası kaydedildi.' : 'Öğrenci numarası silindi.');
  }

  const linked = new Set(data?.parents.map(parent => parent.id));
  const free = parents.filter(parent => !linked.has(parent.id));
  return <div className="mt-6 space-y-6 border-t border-line pt-5 text-sm">
    {error && <p ref={problem} tabIndex={-1} role="alert" className="focus-ring font-medium text-danger">{error}</p>}
    {message && <p ref={result} tabIndex={-1} role="status" className="focus-ring font-medium">{message}</p>}
    {!data ? error ? <Button onClick={() => { setError(''); setVersion(value => value + 1); }}>Tekrar dene</Button> : <Skeleton className="h-28" /> : <>
      <section className="space-y-3" aria-labelledby="student-number">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <h3 id="student-number" className="font-semibold">Öğrenci numarası</h3>
          {manager && !open && !student.erased && <Button aria-label="Öğrenci numarasını düzenle" onClick={() => show('number')}>{data.student_number ? 'Düzenle' : 'Ekle'}</Button>}
        </div>
        {open === 'number' ? <form onSubmit={saveNumber} noValidate className="space-y-4">
          <Input label="Numara" name="number" maxLength={20} defaultValue={data.student_number || ''} help="Kaydı silmek için boş bırakın." disabled={busy} />
          <div className="flex flex-wrap justify-end gap-2">
            <Button aria-disabled={busy} onClick={() => { if (!busy) show(null); }}>Vazgeç</Button>
            <Button type="submit" variant="primary" aria-disabled={busy}>{busy ? 'Kaydediliyor…' : 'Kaydet'}</Button>
          </div>
        </form> : <p className="tabular-nums">{data.student_number || 'Numara verilmedi.'}</p>}
      </section>
      <section className="space-y-3" aria-labelledby="student-parents">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <h3 id="student-parents" className="font-semibold">Veliler</h3>
          {manager && student.status !== 'Pasif' && open !== 'new' && free.length > 0 && <Button onClick={() => show('new')}>Veli bağla</Button>}
        </div>
        {open === 'new' && <div className="rounded-control border border-line p-4">
          <Rights parents={free} manager={manager} busy={busy} onSubmit={event => saveRights(event)} onCancel={() => show(null)} /></div>}
        {!data.parents.length && <p>Bağlı veli yok.{manager && !free.length && ' Önce Öğretmenler sayfasından veli hesabı açın.'}</p>}
        <ul className="divide-y divide-line">{data.parents.map(parent => <li key={parent.id} className="space-y-3 py-3">
          <div className="flex flex-wrap items-start justify-between gap-3">
            <div className="min-w-0 space-y-1">
              <p className="font-medium wrap-anywhere">{parent.name}{parent.relation && ' · ' + relations[parent.relation]}</p>
              <p className="text-ink-muted wrap-anywhere tabular-nums">{[parent.email, parent.phone].filter(Boolean).join(' · ')}</p>
              <p className="flex flex-wrap gap-1.5">
                {parent.guardian && <Badge>Yetkili veli</Badge>}{parent.payer && <Badge>Ödeme sorumlusu</Badge>}
                {!parent.is_active && <Badge tone="plain">Hesabı pasif</Badge>}{!parent.verified_at && <Badge tone="warn">Kontrol edilmedi</Badge>}
              </p>
              {parent.verified_at && <p className="text-ink-muted">Kontrol eden: {parent.verified_by}, {dated(parent.verified_at)}</p>}
            </div>
            {!open && <div className="flex flex-wrap gap-2">
              <Button aria-label={parent.name + ' yetkilerini düzenle'} onClick={() => show('edit-' + parent.id)}>Düzenle</Button>
              <Button aria-label={parent.name + ' bağını kaldır'} onClick={() => show('end-' + parent.id)}>Bağı kaldır</Button>
            </div>}
          </div>
          {open === 'edit-' + parent.id && <Rights link={parent} manager={manager} busy={busy} onSubmit={event => saveRights(event, parent)} onCancel={() => show(null)} />}
          {open === 'end-' + parent.id && <div className="space-y-3 rounded-control border border-line p-4">
            <p className="leading-6">{parent.name}, {student.name} ile ilgili hiçbir kaydı artık göremez ve yeni bildirim almaz. Eski bildirimleri
              de listesinden kalkar. Oturumu açıksa hemen geçerli olur. Hesabı ve varsa diğer öğrencileri değişmez.</p>
            <div className="flex flex-wrap justify-end gap-2">
              <Button aria-disabled={busy} onClick={() => { if (!busy) show(null); }}>Vazgeç</Button>
              <Button variant="primary" aria-disabled={busy} onClick={() => save(() => api.delete(`${base}/parents/${parent.id}`, { timeout: 10000 }),
                parent.name + ' bağı kaldırıldı.')}>{busy ? 'Kaldırılıyor…' : 'Evet, bağı kaldır'}</Button>
            </div>
          </div>}
        </li>)}</ul>
      </section>
      <section className="space-y-3" aria-labelledby="student-emergency">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <h3 id="student-emergency" className="font-semibold">Acil durumda aranacak kişi</h3>
          {!open && <Button aria-label="Acil durum kişisini düzenle" onClick={() => show('emergency')}>{data.emergency_name ? 'Düzenle' : 'Ekle'}</Button>}
        </div>
        {open === 'emergency' ? <form onSubmit={saveEmergency} noValidate className="space-y-4">
          <fieldset disabled={busy} className="grid min-w-0 gap-4 sm:grid-cols-2">
            <Input label="Ad soyad" name="name" maxLength={120} defaultValue={data.emergency_name || ''} />
            <Input label="Telefon" name="phone" type="tel" maxLength={25} defaultValue={data.emergency_phone || ''} />
          </fieldset>
          <p className="text-ink-muted">Kaydı silmek için iki alanı da boş bırakın.</p>
          <div className="flex flex-wrap justify-end gap-2">
            <Button aria-disabled={busy} onClick={() => { if (!busy) show(null); }}>Vazgeç</Button>
            <Button type="submit" variant="primary" aria-disabled={busy}>{busy ? 'Kaydediliyor…' : 'Kaydet'}</Button>
          </div>
        </form> : data.emergency_name ? <p className="font-medium wrap-anywhere">{data.emergency_name} · <a className="focus-ring tabular-nums text-accent-text underline"
          href={'tel:' + data.emergency_phone.replace(/[^+\d]/g, '')}>{data.emergency_phone}</a></p> : <p>Kayıtlı kişi yok.</p>}
        <p className="text-ink-muted">Bu kişinin hesabı olmaz, öğrencinin kayıtlarını göremez ve bildirim almaz.</p>
      </section>
      {data.outreach && <section className="space-y-1" aria-labelledby="student-outreach">
        <h3 id="student-outreach" className="font-semibold">Tanıtım iletişimi</h3>
        <p>{'Aday başvurusunda ' + permissionText(data.outreach) + '.'} <span className="text-ink-muted">{ways[data.outreach.how]}, {dated(data.outreach.at)}</span></p>
        <p className="text-ink-muted">Kampanya ve tanıtım içindir. Aday Öğrenciler sayfasından değiştirilir.</p>
      </section>}
    </>}
  </div>;
}
