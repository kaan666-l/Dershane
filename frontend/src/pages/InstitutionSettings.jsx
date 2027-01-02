import { useEffect, useState } from 'react';
import { Building2, Mail, SlidersHorizontal, CalendarDays, ShieldCheck, Landmark, Check, Upload, LockKeyhole, ClipboardList, ClipboardCheck, Files } from 'lucide-react';
import ConfirmDialog from '../components/ConfirmDialog';
import api from '../services/api';
import CalendarSettings from './CalendarSettings';
import Consents from './Consents';
import DataRequests from './DataRequests';
import Deliveries from './Deliveries';
import DataInventory from './DataInventory';
import EnrolmentRules, { EnrolmentSample } from './EnrolmentRules';
import InstitutionLogo from './InstitutionLogo';
import AuditHistory from './AuditHistory';
import PaperRules from './PaperRules';
import SecurityEvents from './SecurityEvents';
import { reasonOf } from '../services/schoolLanguage';

const tabs = [
  ['identity', 'Kurum kimliği', 'Kurum Kimliği ve Dönem', Building2],
  ['email', 'E-posta', 'E-posta ve Bildirimler', Mail],
  ['rules', 'Eğitim kuralları', 'Etüt, Yoklama ve Sınav Kuralları', SlidersHorizontal],
  ['hours', 'Çalışma saatleri', 'Takvim ve Çalışma Saatleri', CalendarDays],
  ['enrolment', 'Kayıt ve ayrılma', 'Kayıt ve Ayrılma İşlemleri', ClipboardCheck],
  ['papers', 'Öğrenci belgeleri', 'Öğrencilerden İstenen Belgeler', Files],
  ['privacy', 'Gizlilik', 'Gizlilik (KVKK) ve İşlem Geçmişi', ShieldCheck],
  ['data', 'Veri envanteri', 'Veri Envanteri ve KVKK Değerlendirmesi', ClipboardList],
  ['security', 'Giriş güvenliği', 'Giriş Güvenliği', LockKeyhole],
  ['finance', 'Finans ve kullanım', 'Finans Bilgileri ve Kurum Kullanımı', Landmark],
];
const base = '/tenants/me/';
const action = 'rounded-xl bg-indigo-600 px-4 py-2.5 text-sm font-semibold text-white hover:bg-indigo-700 disabled:opacity-50';
const grid = 'grid min-w-0 gap-5 sm:grid-cols-2';
const input = 'mt-1.5 block min-w-0 w-full rounded-xl border border-slate-400/60 bg-transparent px-3 py-2.5 font-normal focus:outline-indigo-500';
const hint = 'mt-1.5 block text-xs font-normal leading-5 opacity-75';
const days = ['Pazartesi', 'Salı', 'Çarşamba', 'Perşembe', 'Cuma', 'Cumartesi', 'Pazar'];
const providers = [
  ['Gmail', 'smtp.gmail.com', 587], ['Yandex Mail', 'smtp.yandex.com', 465],
  ['Microsoft 365', 'smtp.office365.com', 587], ['Diğer (Özel Sunucu)', '', 587],
];
const events = [
  ['absence', 'Devamsızlık', 'Öğrenci yok yazıldığında velisine haber ver.'],
  ['homework', 'Yeni ödev', 'Ödev verilen öğrencilere haber ver.'],
  ['missing', 'Eksik ödev', 'Ödev eksik işaretlendiğinde öğrenciye ve velisine haber ver.'],
  ['submission', 'Ödev teslimi', 'Teslim dosyası geldiğinde öğretmene haber ver.'],
  ['session', 'Etüt ve görüşmeler', 'Planlama ve iptallerde katılımcılara haber ver.'],
  ['schedule', 'Ders programı değişikliği', 'Bir dersin öğretmeni veya saati değişince sınıfa, velilerine ve öğretmene haber ver.'],
  ['risk', 'Başarı düşüşü', 'Yeni uyarıları rehberlik ekibine ve koçlara ilet.'],
];

function Toggle({ title, help, checked, change, channel }) {
  return <label className="flex cursor-pointer items-center justify-between gap-4 py-3">
    <span className="font-semibold">{title}
      <small className={hint}>{help}</small>
      {channel && <span className="mt-2 inline-block rounded-md bg-indigo-500/10 px-2 py-1 text-xs font-medium text-indigo-800 in-[.scheme-dark]:text-indigo-200">{channel}</span>}</span>
    <input type="checkbox" role="switch" aria-label={title} checked={checked} onChange={e => change(e.target.checked)}
      className="h-6 w-11 shrink-0 cursor-pointer appearance-none rounded-full bg-slate-400 p-1 before:block before:size-4 before:rounded-full before:bg-white before:transition-transform checked:bg-indigo-600 checked:before:translate-x-5" />
  </label>;
}

function mailDraft(data) {
  const { smtp_server: host, smtp_port: port, smtp_username, smtp_from_email, sender, events } = data;
  return { custom: Boolean(host || smtp_username), host: host || '', port: port || 587, sender, events,
    email: smtp_from_email || (smtp_username?.includes('@') ? smtp_username : '') || '', password: '' };
}

function mailPayload(d, saved) {
  if (!d.custom) return { sender: '', events: d.events, smtp_server: null, smtp_port: null,
    smtp_from_email: null, smtp_password: null, smtp_username: null };
  return { sender: d.sender, events: d.events, smtp_server: d.host, smtp_port: d.port,
    smtp_from_email: d.email, smtp_username: d.email === saved.email && saved.username ? saved.username : d.email,
    ...(d.password ? { smtp_password: d.password } : {}) };
}

function EmailSettings({ d, saved, change, field, test, dirty }) {
  const current = providers.findIndex(([, host, port]) => host && host === d.host && port === d.port);
  const [testResult, setTestResult] = useState(null);
  const [technical, setTechnical] = useState(d.custom && current < 0);
  const requiresPassword = d.email !== saved.email || d.host !== saved.host || d.port !== saved.port;
  return <div className="space-y-5">
    <h3 className="font-bold">E-posta Gönderimi</h3>
    <div className={grid}>
      {['Dershane Sistemi Üzerinden Gönder', 'Kurumun Kendi E-posta Hesabını Kullan'].map((name, i) =>
        <label key={name} className={'cursor-pointer rounded-xl border p-4 ' +
          (d.custom === Boolean(i) ? 'border-indigo-500 bg-indigo-500/10' : 'border-slate-400/50')}>
          <input className="mr-2 accent-indigo-600" type="radio" name="delivery" checked={d.custom === Boolean(i)}
            onChange={() => change({ custom: Boolean(i) })} />
          <strong>{name}</strong>
          <span className={hint}>{i ? 'İsteğe bağlı. İletiler kurum hesabınızdan gider.' :
            'Önerilen · Ayar gerektirmez. Yanıtlar varsa destek adresinize gelir.'}</span>
        </label>)}
    </div>
    {!d.custom && saved.custom && <p>Kaydettiğinizde kurum hesabının bağlantı bilgileri kaldırılır.</p>}
    {d.custom && <>
      <p>Önce e-posta sağlayıcınızı seçin. Hesabınızın uygulama üzerinden gönderime izin vermesi gerekir.</p>
      <div className="flex flex-wrap gap-2">
        {providers.map(([name, host, port], i) => <button key={name} type="button"
          className="rounded-lg border border-slate-400/50 px-3 py-2 aria-pressed:bg-indigo-600 aria-pressed:text-white"
          aria-pressed={current < 0 ? i === 3 && technical : i === current}
          onClick={() => { change({ host, port, password: '' }); setTechnical(!host); }}>{name}</button>)}
      </div>
      {d.host === 'smtp.office365.com' && <p className={hint}>
        Bu ayar, uygulama şifresiyle gönderime izin veren kurum hesapları içindir. Kişisel Outlook.com hesapları desteklenmiyor.
      </p>}
      <div className={grid}>
        {field('sender', 'Gönderen Adı', 'Boş bırakırsanız kurum adınız kullanılır.', { maxLength: 100 })}
        {field('email', 'Kurum E-posta Adresi', 'Gönderim yapacak hesabın adresini yazın.', { type: 'email', required: true })}
        {field('password', 'Uygulama Şifresi', <>Normal giriş şifrenizi kullanmayın. Hesabınızın güvenlik bölümünden bir uygulama şifresi alın.<br />
          {requiresPassword ? 'Hesap veya bağlantı değiştiğinde şifreyi yeniden yazın.' : 'Şifreyi değiştirmeyecekseniz boş bırakın.'}</>,
        { type: 'password', required: requiresPassword, autoComplete: 'new-password', maxLength: 1024 })}
      </div>
      <details open={technical} onToggle={e => setTechnical(e.currentTarget.open)} className="rounded-xl bg-slate-500/5 p-4">
        <summary className="cursor-pointer font-semibold">Teknik Bağlantı Ayarları (Bilgi işlem / teknik ekip için)</summary>
        <p className="my-3">Özel sağlayıcınızdan aldığınız giden posta sunucusunu ve güvenli bağlantı türünü seçin.</p>
        <div className={grid}>
          {field('host', 'Sunucu adresi', 'Yalnız internete açık posta sunucuları kullanılabilir.', { maxLength: 253 })}
          <label>Güvenli bağlantı<select className={input} value={d.port} onChange={e => change({ port: Number(e.target.value) })}>
            <option value="587">587 numaralı güvenli bağlantı</option><option value="465">465 numaralı güvenli bağlantı</option>
          </select><small className={hint}>Sağlayıcınızın verdiği numarayı seçin.</small></label>
        </div>
      </details>
    </>}
    <button type="button" disabled={dirty} className={action} onClick={async () => {
      setTestResult('Gönderim deneniyor…');
      setTestResult(await test());
    }}>Test E-postası Gönder</button>
    <p className={hint}>{dirty ? 'Denemeden önce değişiklikleri kaydedin.' : 'Deneme yalnızca kendi giriş adresinize gider.'}</p>
    {testResult && !dirty && <p role="status" className="font-medium">{testResult}</p>}
    <Deliveries />
    <h3 className="border-t border-slate-500/25 pt-5 font-bold">Bildirim tercihleri</h3>
    <p className="text-sm opacity-80">Her seçeneğin yanında bildirimin hangi yolla iletildiği gösterilir.</p>
    <div className="divide-y divide-slate-500/20">{events.map(([key, title, help]) =>
      <Toggle key={key} title={title} help={help} checked={d.events[key]}
        channel={key === 'missing' ? 'Uygulama içi + E-posta' : 'Uygulama içi bildirim'}
        change={on => change({ events: { ...d.events, [key]: on } })} />)}</div>
    <p className={hint}>Uygulama içi bildirimler bildirim kutusunda görünür. Mobil bildirim açıksa eksik ödev telefona da gider.</p>
  </div>;
}

function size(bytes) {
  const [unit, name] = bytes >= 1073741824 ? [1073741824, 'GB'] : bytes >= 1048576 ? [1048576, 'MB'] : [1024, 'KB'];
  return (bytes / unit).toLocaleString('tr-TR', { maximumFractionDigits: 1 }) + ' ' + name;
}

function Usage() {
  const [data, setData] = useState(null);
  useEffect(() => {
    const controller = new AbortController();
    api.get(base + 'usage', { signal: controller.signal }).then(res => setData(res.data))
      .catch(() => { if (!controller.signal.aborted) setData(false); });
    return () => controller.abort();
  }, []);
  if (!data) return <p>{data === null ? 'Kullanım hesaplanıyor…' : 'Kullanım özeti alınamadı.'}</p>;
  return <section className="space-y-4">
    <h2 className="text-lg font-bold">Kurum Kullanım Özeti</h2>
    <dl className="grid grid-cols-2 gap-3 sm:grid-cols-3">
      {[['Aktif öğrenci', data.students], ['Aktif personel', data.staff], ['Aktif sözleşme', data.contracts],
        ['Ödev', data.homeworks], ['Etüt ve görüşme', data.sessions], ['Dosya', data.files]].map(([title, count]) =>
        <div key={title} className="rounded-xl bg-slate-500/10 p-4">
          <dt>{title}</dt><dd className="mt-1 text-xl font-bold">{count}</dd>
        </div>)}
    </dl>
    <p className="tabular-nums">Dosya alanı · {size(data.bytes)} / {size(data.limit)} kullanılıyor</p>
    <p>{data.scanned ? 'Yüklenen dosyalar virüs taramasından geçer. Taranamayan dosya kabul edilmez.'
      : 'Virüs taraması kurulu değil. Dosyaların yalnız yapısı denetlenir: çalışabilen içerik, gömülü dosya veya şifre içeren PDF kabul edilmez.'}</p>
  </section>;
}

// Sunucunun reddettiği alanın formdaki adı.
function rejectedField(err) {
  const detail = err.response?.data?.detail;
  const name = Array.isArray(detail) ? detail[0]?.loc?.at(-1) : '';
  const mail = { smtp_server: 'host', smtp_from_email: 'email', smtp_username: 'email', smtp_password: 'password' };
  return typeof name === 'string' ? mail[name] || name : '';
}

const failure = err => reasonOf(err, 'İşlem tamamlanamadı. Alanları kontrol edip yeniden deneyin.');

export default function InstitutionSettings({ dark, me, staff, dirtyRef, updateMe, onErased }) {
  const [tab, setTab] = useState('identity');
  const [data, setData] = useState(null);
  const [d, setDraft] = useState(null);
  const [file, setFile] = useState(undefined);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const [message, setMessage] = useState('');
  const [invalid, setInvalid] = useState('');
  const [nextTab, setNextTab] = useState('');
  const dirty = file !== undefined || (d !== null && JSON.stringify(d) !== JSON.stringify(data[tab]));
  const canSave = dirty || (tab === 'hours' && !data?.working_hours_configured);
  const teachers = staff.filter(s => (s.roles.includes('öğretmen') || s.roles.includes('öğrenci koçu')) && s.active !== false);

  useEffect(() => {
    const controller = new AbortController();
    const options = { signal: controller.signal };
    Promise.all([api.get(base + 'settings', options), api.get(base + 'smtp-settings', options)])
      .then(([settings, mail]) => {
        if (controller.signal.aborted) return;
        setData({ ...settings.data, tenant: mail.data.id, email: mailDraft(mail.data), username: mail.data.smtp_username });
        setDraft(settings.data.identity);
      }).catch(() => { if (!controller.signal.aborted) setError('Kurum ayarları alınamadı. Sayfayı yenileyin.'); });
    return () => controller.abort();
  }, []);

  useEffect(() => {
    dirtyRef.current = dirty;
    function warn(e) { e.preventDefault(); e.returnValue = true; }
    if (dirty) window.addEventListener('beforeunload', warn);
    return () => { dirtyRef.current = false; window.removeEventListener('beforeunload', warn); };
  }, [dirty, dirtyRef]);

  if (!data) return <p role="status">{error || 'Ayarlar alınıyor…'}</p>;
  const logo = file === undefined ? data.logo : file;
  function change(values) {
    setDraft({ ...d, ...values });
    setMessage('');
    setError('');
    setInvalid('');
  }
  function navigate(key) {
    if (key === tab) return;
    if (dirty) setNextTab(key);
    else openTab(key);
  }
  function fail(form, text, key) {
    setError(text);
    setInvalid(key);
    // Hata metni alana bağlandıktan sonra odaklanır.
    if (key) setTimeout(() => form.elements[key]?.focus());
  }
  function openTab(key) {
    setMessage('');
    setError('');
    setInvalid('');
    setDraft(data[key]);
    setFile(undefined);
    setTab(key);
  }
  function field(key, label, help, props = {}) {
    const Tag = props.rows ? 'textarea' : 'input';
    return <label className="min-w-0 font-semibold">{label}
      <Tag className={input + (invalid === key ? ' border-danger!' : '')} name={key} value={d[key] ?? ''} aria-invalid={invalid === key || undefined}
        aria-describedby={invalid === key ? 'settings-error' : undefined} {...props} onChange={e => {
        const value = e.target.value;
        change({ [key]: props.type === 'number' && value ? Number(value) : value });
      }} />
      <small className={hint}>{help}</small>
    </label>;
  }
  const number = (key, title, help, min, max) => field(key, title, help, { min, max, type: 'number', required: true });
  async function testEmail() {
    setBusy(true);
    setMessage('');
    setError('');
    try { return (await api.post(base + 'test-email')).data.message; }
    catch (err) { return failure(err); }
    finally { setBusy(false); }
  }
  async function save(e) {
    e.preventDefault();
    if (!canSave || busy) return;
    const target = e.currentTarget;
    setError('');
    setInvalid('');
    setMessage('');
    if (tab === 'email' && d.custom && !d.host) return fail(target, 'E-posta sağlayıcınızı seçin veya özel sunucu adresini yazın.', 'host');
    if (tab === 'hours' && !d.days.length) return fail(target, 'En az bir açık gün seçin.', 'days');
    if (tab === 'hours' && d.start >= d.end) return fail(target, 'Açılış kapanıştan önce olmalı.', 'end');
    if (tab === 'rules' && d.critical < d.high) return fail(target, 'Kritik oran yüksek uyarı oranından az olamaz.', 'critical');
    if (tab === 'identity' && d.term && (!/^20\d\d-20\d\d$/.test(d.term) || Number(d.term.slice(-4)) !== Number(d.term.slice(0, 4)) + 1))
      return fail(target, 'Dönem için ardışık iki yıl yazın. Örneğin 2026-2027.', 'term');
    setBusy(true);
    let saved;
    try {
      if (tab === 'email') {
        const payload = mailPayload(d, { ...data.email, username: data.username });
        const res = await api.patch(base + 'smtp-settings', payload);
        saved = { ...data, email: mailDraft(res.data), username: res.data.smtp_username };
      } else {
        const values = tab === 'identity' ? { ...d, contact: d.contact || null } : d;
        const res = await api.patch(base + 'settings', { [tab]: values });
        saved = { ...data, ...res.data };
        if (file !== undefined) {
          const form = new FormData();
          if (file) form.set('file', file);
          const response = file ? await api.putForm(base + 'logo', form) : await api.delete(base + 'logo');
          saved.logo = response.data.logo;
          setFile(undefined);
        }
      }
      setMessage('Değişiklikler kaydedildi.');
    } catch (err) {
      fail(target, (saved ? 'Kurum bilgileri kaydedildi. Logo değişmedi. ' : '') + failure(err), saved ? '' : rejectedField(err));
    } finally {
      if (saved) {
        setData(saved);
        setDraft(saved[tab]);
        const { name, term, address, contact, phone, support, support_phone } = saved.identity;
        updateMe(me => me?.tenant_id !== saved.tenant ? me : ({ ...me, tenant_name: name, term, address, contact, office_phone: phone, support, support_phone,
          tenant_logo: saved.logo, study_minutes: saved.rules.minutes, exam_divisor: saved.rules.divisor }));
      }
      setBusy(false);
    }
  }

  const card = 'min-w-0 space-y-5 rounded-2xl border p-4 sm:p-6 ' +
    (dark ? 'border-slate-700 bg-slate-900' : 'border-slate-200 bg-white shadow-sm');
  return <section className="mx-auto max-w-5xl space-y-5 text-sm">
    {nextTab && <ConfirmDialog title="Kaydedilmemiş değişiklikler var" confirmLabel="Kaydetmeden geç"
      onClose={() => setNextTab('')} onDone={() => openTab(nextTab)}>
      Kaydetmeden geçerseniz bu bölümdeki değişiklikler silinir.
    </ConfirmDialog>}
    <h1 className="text-2xl font-bold tracking-tight sm:text-3xl">Kurum ayarları</h1>
    <nav aria-label="Ayar bölümleri" className="grid grid-cols-2 gap-2 sm:grid-cols-3">
      {tabs.map(([key, name, , Icon]) => <button key={key} type="button" aria-pressed={key === tab} disabled={busy}
        onClick={() => navigate(key)} className="flex items-center gap-2 rounded-xl bg-slate-500/10 px-3 py-3 text-left font-medium hover:bg-indigo-500/15 aria-pressed:bg-indigo-600 aria-pressed:text-white sm:gap-3 sm:px-4">
        <Icon size={18} className="shrink-0" />{name}
      </button>)}
    </nav>
    <form className={card} onSubmit={save}>
      <h2 className="border-b border-slate-500/20 pb-4 text-lg font-bold">{tabs.find(t => t[0] === tab)[2]}</h2>
      <fieldset disabled={busy} className="min-w-0 space-y-5" key={tab}>
        {tab === 'identity' && <>
          <div className="flex flex-wrap items-center gap-3">
            {logo && <InstitutionLogo key={logo.name || logo} logo={logo} />}
            <label className="inline-flex cursor-pointer items-center gap-2 rounded-xl border border-slate-400/60 px-3 py-2 font-medium focus-within:ring-2">
              <Upload size={16} />{logo ? 'Logoyu değiştir' : 'Logo yükle'}
              <input className="sr-only" type="file" accept="image/png,image/jpeg,image/webp" onChange={e => {
                const image = e.target.files[0];
                e.target.value = '';
                if (!image) return;
                setMessage('');
                if (image.size > 2097152 || !['image/png', 'image/jpeg', 'image/webp'].includes(image.type))
                  return setError('En fazla 2 MB boyutunda PNG, JPEG veya WebP seçin.');
                setFile(image);
                setError('');
              }} />
            </label>
            {logo && <button type="button" className="focus-ring rounded-control font-medium text-danger" onClick={() => {
              setFile(data.logo ? null : undefined); setMessage(''); setError('');
            }}>Kaldır</button>}
          </div>
          <p className={hint}>Üst barda görünür. PNG, JPEG veya WebP yükleyin. En fazla 2 MB.</p>
          <div className={grid}>
            {field('name', 'Kurum adı', 'Girişte ve üst barda bu ad görünür.', { required: true, maxLength: 200 })}
            {field('code', 'Kurum Kısa Adı', 'Giriş için kullanılır ve değiştirilemez.', { value: data.code, readOnly: true })}
            {field('term', 'Aktif eğitim dönemi', 'Üst barda ve profilde görünür. Örnek 2026-2027.', { placeholder: '2026-2027', maxLength: 9 })}
            {field('phone', 'Telefon', 'Velilerin arayabileceği numarayı yazın.', { type: 'tel', maxLength: 30 })}
            {field('contact', 'Destek e-postası', 'Velilerin sorularını ileteceği adres.', { type: 'email' })}
            {field('support', 'Destek sorumlusu', 'Uygulama açılmadığında personelin arayacağı kişi. Öğrenci ve veli görmez.', { maxLength: 100, required: Boolean(d.support_phone) })}
            {field('support_phone', 'Destek sorumlusunun telefonu', 'Kesinti için basılan yoklama listelerinin altında yazar.', { type: 'tel', maxLength: 30, required: Boolean(d.support) })}
            {field('address', 'Kurum adresi', 'Profilde görünecek açık adresi yazın.', { rows: 2, maxLength: 500 })}
          </div>
          <Toggle title="Giriş Ekranında Kurum Adımız Çıksın" help="Kapalıysa kurumunuz aramada görünmez. Kısa adla giriş yapılabilir."
            checked={d.search_visible} change={search_visible => change({ search_visible })} />
        </>}
        {tab === 'email' && <EmailSettings key={[data.email.host, data.email.email, data.email.port].join(':')} d={d} saved={data.email} change={change} field={field} test={testEmail} dirty={dirty} />}
        {tab === 'rules' && <div className={grid}>
          {number('minutes', 'Varsayılan etüt süresi (dakika)', 'Yeni etütlerde bitiş saati otomatik önerilir. 30–120 dakika.', 30, 120)}
          {number('weekly', 'Haftalık etüt ve koçluk hakkı', 'Bir öğrencinin bir haftada alabileceği toplam randevu.', 1, 50)}
          {number('cancellation', 'İptal için en az süre (saat)', 'Müdür dışındaki kişiler bu süre içinde iptal edemez.', 0, 168)}
          {number('offer', 'Boşalan saati ayırma süresi (saat)', 'Boşalan etüt saati sıradaki öğrenciye bu kadar süre ayrılır, sonra sonrakine geçer.', 1, 72)}
          {number('absences', 'Devamsızlık uyarısı', 'Bu kadar yok kaydında sorumlu ekibe haber verilir.', 1, 100)}
          <label className="font-semibold sm:col-span-2">Sınav Net Hesabı
            <select className={input} value={d.divisor} onChange={e => change({ divisor: Number(e.target.value) })}>
              <option value="4">4 yanlış 1 doğru götürür (TYT / AYT)</option>
              <option value="3">3 yanlış 1 doğru götürür (LGS)</option>
            </select><small className={hint}>Yalnız yeni kaydedilen denemelere uygulanır. Eski netler değişmez.</small>
          </label>
          <h3 className="font-semibold sm:col-span-2">Başarı Düşüşü Uyarı Oranı</h3>
          {number('high', 'Yüksek uyarı (%)', 'Başarı bu oranda düştüğünde uyarı oluşur.', 1, 100)}
          {number('critical', 'Kritik uyarı (%)', 'Yüksek uyarı oranına eşit veya daha büyük olmalı.', 1, 100)}
        </div>}
        {tab === 'security' && <>
          <Toggle title="Müdür hesaplarında iki adımlı doğrulama zorunlu olsun" checked={d.second_step} change={second_step => change({ second_step })}
            help="Açmadan önce Profilim sayfasında kendi doğrulamanızı kurun." />
          <p>Doğrulaması olmayan müdürler kilitlenmez. Sonraki işlemlerinde kurulum sayfasını görür, kurulum bitince çalışmaya devam eder.</p>
          <p>Telefonunu ve kurtarma kodlarını kaybeden personelin doğrulamasını Öğretmenler sayfasından sıfırlayabilirsiniz.</p>
        </>}
        {tab === 'hours' && <>
          {!data.working_hours_configured && <aside className="space-y-3 rounded-xl border border-amber-500/35 bg-amber-500/10 p-4">
            <h3 className="font-semibold">Kurum çalışma saatleri henüz belirlenmedi.</h3>
            <p className="leading-6">Uygun saatler tüm gün (00:00–23:59) aranır. Ders programı aktarılırken 08:00–19:00 kullanılır.
              İkisinde de aynı saatleri kullanmak için gün ve saatlerinizi kaydedin.</p>
            <button type="button" className="rounded-lg border border-amber-500/60 px-3 py-2 text-left font-semibold"
              onClick={() => change({ days: [0, 1, 2, 3, 4, 5], start: '09:00', end: '19:00' })}>
              Tipik Saatleri Uygula (Pzt–Cmt, 09:00–19:00)
            </button>
            <p className="text-xs">Bu düğme yalnızca formu doldurur. Onaylamak için Kaydet’e basın.</p>
          </aside>}
          <h3 className="font-semibold">Açık olunan günler</h3>
          <div role="group" aria-label="Açık olunan günler" aria-describedby={invalid === 'days' ? 'settings-error' : undefined}
            className="flex flex-wrap gap-2">{days.map((day, i) =>
            <button key={day} type="button" aria-pressed={d.days.includes(i)}
              className="rounded-lg border border-slate-400/60 px-3 py-2 aria-pressed:bg-indigo-600 aria-pressed:text-white"
              onClick={() => change({ days: d.days.includes(i) ? d.days.filter(n => n !== i) : [...d.days, i].sort() })}>
              {day}
            </button>)}</div>
          <p className={hint}>Etüt ve görüşme yalnız seçili günlerde, çalışma saatleri içinde planlanabilir.</p>
          <div className={grid}>
            {field('start', 'Açılış', 'İlk etüdün başlayabileceği saat.', { type: 'time', required: true })}
            {field('end', 'Kapanış', 'Son etüdün bitmesi gereken saat.', { type: 'time', required: true })}
          </div>
          <p>Saat Dilimi · Türkiye (İstanbul)<small className={hint}>Bütün gün ve saatler Türkiye saatine göredir.</small></p>
          <div className="space-y-2 rounded-xl bg-indigo-500/10 p-4">
            <a href="#tatiller" className="font-semibold underline underline-offset-4">Tatil ve yarım günlere git</a>
            <p>Her eğitim yılı başında resmî ve dinî tatil günlerini kontrol etmeyi unutmayın. Yarım gün tatillerde kısıt 13.00’te başlar.</p>
          </div>
        </>}
        {tab === 'privacy' && <>
          <h3 className="font-semibold">Aydınlatma Metni ve Sürümü</h3>
          <div className="grid gap-4">
            {field('notice', 'Aydınlatma metni (KVKK)', 'Bu metin bir taslaktır. Kurumunuza göre düzenleyin. İçinde onay veya izin istemeyin, izin gerekiyorsa aşağıdan ayrı metin ekleyin.', { rows: 6, minLength: 10, maxLength: 10000, required: true })}
            <div className={grid}>
              {field('label', 'Sürüm numarası', 'Metin veya tarih değişirse sürümü artırın. Örneğin v1.1.', { required: true })}
              {field('effective', 'Yürürlük tarihi', 'Yeni sürüm bu tarihte yürürlüğe girer ve herkese yeniden okutulur.', { type: 'date', required: true })}
            </div>
            {field('retention', 'Veri saklama süresi notu', 'Profilde bilgi olarak gösterilir. Otomatik silme başlatmaz.', { rows: 2, maxLength: 500 })}
          </div>
        </>}
        {tab === 'enrolment' && <EnrolmentRules d={d} change={change} />}
        {tab === 'papers' && <PaperRules d={d} change={change} />}
        {tab === 'data' && <DataInventory d={d} change={change} />}
        {tab === 'finance' && <div className={grid}>
          {field('title', 'Resmî unvan', 'Boşsa sözleşmelerde kurum adı kullanılır.', { maxLength: 200 })}
          {field('office', 'Vergi dairesi', 'Varsa bağlı olduğunuz daireyi yazın.', { maxLength: 100 })}
          {field('tax_number', 'Vergi numarası', 'İsteğe bağlı, 10 veya 11 rakam.', { inputMode: 'numeric', pattern: '[0-9]{10,11}' })}
          {field('iban', 'IBAN', 'İsteğe bağlı, TR ile başlayan 26 karakter.', { maxLength: 34 })}
          {field('billing_address', 'Fatura adresi', 'Boşsa sözleşmelerde kurum adresi kullanılır.', { maxLength: 500, rows: 2 })}
          {number('reminder_days', 'Vade hatırlatması (gün)', 'Finans ekranında taksitler vadeden bu kadar gün önce işaretlenir.', 0, 30)}
        </div>}
      </fieldset>
      <div className="flex flex-wrap items-center justify-between gap-3 border-t border-slate-500/25 pt-4">
        <div className="min-w-0 space-y-1">
          {dirty && <p role="status" className="font-medium text-amber-700 in-[.scheme-dark]:text-amber-300">Kaydedilmemiş değişiklikler var.</p>}
          {error && <p id="settings-error" role="alert" className="text-rose-600 in-[.scheme-dark]:text-rose-300">{error}</p>}
          {message && <p role="status" className="text-emerald-700 in-[.scheme-dark]:text-emerald-300">{message}</p>}
        </div>
        <button type="submit" className={action + ' inline-flex items-center gap-2'} disabled={!canSave || busy}>
          <Check size={17} />{busy ? 'İşlem sürüyor…' : 'Kaydet'}
        </button>
      </div>
    </form>
    {tab === 'hours' && <div className={card}><CalendarSettings teachers={teachers} dark={dark} /></div>}
    {tab === 'enrolment' && (data.enrolment.join.length > 0 || data.enrolment.leave.length > 0) && <div className={card}>
      <EnrolmentSample rules={data.enrolment} institution={data.finance.title || data.identity.name} /></div>}
    {tab === 'privacy' && <><div className={card}><DataRequests onErased={onErased} /></div>
      <div className={card}><Consents /></div>
      <div className={card}><AuditHistory key={data.privacy.label} /></div></>}
    {tab === 'security' && <div className={card}><SecurityEvents me={me} /></div>}
    {tab === 'finance' && <div className={card}><Usage /></div>}
    {tab === 'identity' && <>
      <Classrooms dark={dark} />
      <p className="text-sm">Velileri bağlamak, yetkilerini değiştirmek veya bağı kaldırmak için Öğrenciler sayfasında öğrencinin bilgilerini açın.</p>
    </>}
  </section>;
}

function Classrooms({ dark }) {
  const [data, setData] = useState(null);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState('');
  const [message, setMessage] = useState('');
  const field = `mt-1 block w-full rounded-xl border p-2.5 text-sm ${dark ? 'bg-slate-950 border-slate-700' : 'bg-white border-slate-300'}`;

  useEffect(() => {
    const controller = new AbortController();
    api.get('/classrooms/', { signal: controller.signal }).then(res => {
      if (!controller.signal.aborted) setData(res.data);
    }).catch(() => {
      if (!controller.signal.aborted) setError('Ayarlar alınamadı. Sayfayı yenileyip tekrar deneyin.');
    });
    return () => controller.abort();
  }, []);

  async function submit(event) {
    event.preventDefault();
    const form = event.currentTarget;
    const fields = Object.fromEntries(new FormData(form));
    setMessage('');
    setError('');
    setSaving(true);
    try {
      const created = await api.post('/classrooms/', { ...fields, name: fields.name.trim() });
      setData(old => [...old, created.data]);
      setMessage('Derslik eklendi.');
      form.reset();
    } catch (err) {
      setError(reasonOf(err, 'Kayıt yapılamadı. Alanları kontrol edin.'));
    } finally {
      setSaving(false);
    }
  }

  return <details className="space-y-4 rounded-2xl border border-slate-500/25 p-4">
      <summary className="cursor-pointer font-semibold">Derslikler</summary>
      {error && <p role="alert" className="text-danger">{error}</p>}
      {message && <p role="status" className="text-emerald-700 in-[.scheme-dark]:text-emerald-300">{message}</p>}
      {!data && !error && <p>Yükleniyor…</p>}
      {data && <>
        <form onSubmit={submit}>
          <fieldset disabled={saving} className="grid items-end gap-3 md:grid-cols-4">
            <label>Derslik adı<input className={field} name="name" maxLength={100} required /><small>Listelerde görünen ad.</small></label>
            <label>Kapasite<input className={field} name="capacity" type="number" min="1" required /><small>En fazla öğrenci sayısı.</small></label>
            <label>Sınıf seviyesi<input className={field} name="grade_level" type="number" min="0" defaultValue="0" required /><small>Karma sınıf için 0 yazın.</small></label>
            <button className={action}>Derslik ekle</button>
          </fieldset>
        </form>
        {!data.length && <p>Henüz derslik yok.</p>}
        <ul>{data.map(r => <li className="flex justify-between border-b border-slate-500/20 py-3" key={r.id}>
          <strong>{r.name}</strong><span>{r.grade_level > 0 ? r.grade_level + '. sınıf · ' : ''}{r.capacity} kişi</span>
        </li>)}</ul>
      </>}
  </details>;
}
