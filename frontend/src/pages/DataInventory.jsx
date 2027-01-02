import { useEffect, useState } from 'react';
import Badge from '../components/Badge';
import Input from '../components/Input';
import Skeleton from '../components/Skeleton';
import api from '../services/api';

const bases = { contract: 'Sözleşmenin yürütülmesi için gerekli', law: 'Yasal yükümlülük', interest: 'Kurumun meşru menfaati',
  claim: 'Bir hakkın korunması', consent: 'Açık rıza' };
const undecided = 'Henüz değerlendirilmedi';
const abroad = [
  ['push', 'Mobil bildirim (Google)', 'Bildirimin başlığı, metni ve cihaz adresi Google üzerinden iletilir. “Açık” seçilene kadar gönderilmez.',
    { unused: 'Kapalı, kullanmıyoruz', contract: 'Açık, standart sözleşme imzalandı ve Kurul’a bildirildi' }],
  ['mail', 'E-posta hizmeti', 'Alıcının adresi ve iletinin metni, E-posta bölümünde seçtiğiniz hizmetten geçer.',
    { domestic: 'Hizmet Türkiye’de', contract: 'Yurt dışında, standart sözleşme imzalandı ve Kurul’a bildirildi' }],
  ['storage', 'Sunucu ve yedekler', 'Bütün kayıtlar ve yüklenen dosyalar burada durur.',
    { domestic: 'Sunucu ve yedekler Türkiye’de', contract: 'Yurt dışında, standart sözleşme imzalandı ve Kurul’a bildirildi' }],
];

function Choice({ options, value, onChange, ...props }) {
  return <Input {...props} value={value || ''} onChange={e => onChange(e.target.value || null)}>
    <option value="">{undecided}</option>
    {Object.entries(options).map(([key, name]) => <option key={key} value={key}>{name}</option>)}
  </Input>;
}

// Uygulamanın hangi bilgiyi neden tuttuğu sunucudan gelir. Dayanağa ve süreye kurum karar verir.
export default function DataInventory({ d, change }) {
  const [kinds, setKinds] = useState(null);
  useEffect(() => {
    const controller = new AbortController();
    api.get('/tenants/me/data-inventory', { signal: controller.signal }).then(({ data }) => setKinds(data))
      .catch(() => { if (!controller.signal.aborted) setKinds(false); });
    return () => controller.abort();
  }, []);
  const rule = (key, values) => change({ rules: { ...d.rules, [key]: { ...d.rules[key], ...values } } });
  const open = kinds ? kinds.filter(({ key }) => !d.rules[key].basis || d.rules[key].years == null).length : 0;

  return <div className="space-y-8">
    <p className="max-w-3xl leading-6">Uygulamanın tuttuğu kişisel veriler aşağıdadır. Hukuki dayanağı ve saklama süresini kurumunuz belirler.
      Öneriler hukuki görüş yerine geçmez, hukukçunuzla kesinleştirin.</p>
    <Input label="Kişisel verilerden sorumlu kişi" name="officer" maxLength={100} value={d.officer} onChange={e => change({ officer: e.target.value })}
      help="Başvuruları izleyecek ve bu sayfayı güncel tutacak kişinin adı." />

    <section aria-labelledby="kinds-title" className="space-y-4">
      <div className="flex flex-wrap items-center gap-3">
        <h3 id="kinds-title" className="font-semibold">Tutulan veriler</h3>
        {kinds && <Badge tone={open ? 'warn' : 'good'}>{open ? `${open} bölümde karar eksik` : 'Bütün kararlar verildi'}</Badge>}
      </div>
      {kinds === null ? <Skeleton className="h-40" /> : !kinds ? <p role="alert" className="font-medium text-danger">Liste alınamadı. Sayfayı yenileyin.</p>
        : kinds.map(kind => <article key={kind.key} aria-labelledby={'kind-' + kind.key} className="space-y-4 rounded-control border border-line p-4">
          <h4 id={'kind-' + kind.key} className="font-semibold">{kind.title}</h4>
          <dl className="grid gap-x-6 gap-y-3 sm:grid-cols-2">
            {[['Kimin', kind.people], ['Ne için', kind.purpose], ['Hangi bilgiler', kind.data], ['Kim görür', kind.readers]].map(([name, value]) =>
              <div key={name}><dt className="text-ink-muted">{name}</dt><dd className="leading-6">{value}</dd></div>)}
          </dl>
          <div className="grid gap-4 sm:grid-cols-2">
            <Choice label="Hukuki dayanak" name={kind.key + '-basis'} options={bases} value={d.rules[kind.key].basis}
              help={'Öneri: ' + bases[kind.suggestion].toLocaleLowerCase('tr')} onChange={basis => rule(kind.key, { basis })} />
            <Input label="Saklama süresi (yıl)" name={kind.key + '-years'} type="number" min={0} max={100} value={d.rules[kind.key].years ?? ''}
              onChange={e => rule(kind.key, { years: e.target.value === '' ? null : Number(e.target.value) })}
              help={kind.key === 'money' ? 'Ayrılıştan sonra. Ticari defter ve belgeler kanunen 10 yıl saklanır.' : 'Kişi kurumdan ayrıldıktan sonra.'} />
          </div>
        </article>)}
    </section>

    <section aria-labelledby="abroad-title" className="space-y-4">
      <h3 id="abroad-title" className="font-semibold">Yurt dışına aktarım</h3>
      <p className="max-w-3xl leading-6">Sürekli aktarımda kişinin açık rızası tek başına yetmez. Hizmeti verenle standart sözleşme imzalanır ve
        beş iş günü içinde Kurul’a bildirilir. Yurt dışındaki bir hizmeti kullanıyorsanız aydınlatma metninde de belirtin.</p>
      <div className="grid gap-4 sm:grid-cols-2">{abroad.map(([key, label, help, options]) =>
        <Choice key={key} name={key} label={label} help={help} options={options} value={d[key]} onChange={value => change({ [key]: value })} />)}</div>
    </section>

    <section aria-labelledby="register-title" className="space-y-4">
      <h3 id="register-title" className="font-semibold">VERBİS kaydı</h3>
      <p className="max-w-3xl leading-6">Yıllık çalışan sayısı 50’den az ve yıllık bilanço toplamı 100 milyon liradan az olan kurumlar, asıl işi sağlık gibi özel nitelikli
        veri işlemek değilse kayıttan muaftır. Bilanço tutmayan kurumda yalnız çalışan sayısına bakılır. Sınırlar değişebilir, kvkk.gov.tr adresinden doğrulayın.</p>
      <div className="grid gap-4 sm:grid-cols-2">
        <Choice label="Sonuç" name="verbis" options={{ registered: 'Kayıt yapıldı', exempt: 'Kayıttan muaf' }} value={d.verbis} onChange={verbis => change({ verbis })} />
        <Input label="Son değerlendirme tarihi" name="assessed" type="date" value={d.assessed || ''} required={Boolean(d.verbis || d.push || d.mail || d.storage)}
          onChange={e => change({ assessed: e.target.value || null })} />
      </div>
      <Input label="Değerlendirme notu" name="note" rows={3} maxLength={1000} value={d.note} onChange={e => change({ note: e.target.value })}
        help="Dayanak belge, sözleşme tarihi veya görüş veren kişi. Kişisel veri yazmayın." />
    </section>
  </div>;
}
