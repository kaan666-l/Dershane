import { ArrowDown, ArrowUp, Plus, Printer, Trash2 } from 'lucide-react';
import Badge from '../components/Badge';
import Button from '../components/Button';
import Input from '../components/Input';
import { changedRules, fileNames, institutionKinds, readyLists, regulation } from '../services/enrolment';

const today = () => new Date().toLocaleDateString('en-CA', { timeZone: 'Europe/Istanbul' });
const dated = value => new Date(value + 'T12:00').toLocaleDateString('tr-TR', { dateStyle: 'long' });

function Steps({ kind, steps, change }) {
  const edit = (i, values) => change(steps.map((step, n) => n === i ? { ...step, ...values } : step));
  function move(i, to) {
    const next = [...steps];
    next.splice(to, 0, ...next.splice(i, 1));
    change(next);
  }
  return <section aria-labelledby={'steps-' + kind} className="space-y-4">
    <h3 id={'steps-' + kind} className="font-semibold">{kind === 'join' ? 'Öğrenci kaydolurken' : 'Öğrenci ayrılırken'} yapılacaklar</h3>
    {!steps.length && <p>Henüz işlem yazılmadı. Liste boşken {fileNames[kind].toLocaleLowerCase('tr')} dosyası açılmaz.</p>}
    <ol className="space-y-3">{steps.map((step, i) => <li key={i} className="space-y-3 rounded-control border border-line p-4">
      <div className="grid gap-4 sm:grid-cols-[2fr_1fr]">
        <Input label={i + 1 + '. işlem'} name={`${kind}-${i}-title`} required minLength={3} maxLength={200} rows={2} value={step.title}
          onChange={e => edit(i, { title: e.target.value })} />
        <Input label="Dayanağı" name={`${kind}-${i}-source`} maxLength={200} rows={2} value={step.source} placeholder="Yönetmelik maddesi veya kurum kuralı"
          onChange={e => edit(i, { source: e.target.value })} />
      </div>
      <div className="flex flex-wrap items-center justify-between gap-3">
        <label className="flex cursor-pointer items-center gap-2"><input type="checkbox" className="focus-ring size-4 accent-accent" checked={step.official}
          onChange={e => edit(i, { official: e.target.checked })} />Resmî sisteme de girilir</label>
        <span className="flex gap-1">
          <Button variant="quiet" icon={ArrowUp} disabled={!i} aria-label={`${i + 1}. işlemi yukarı taşı`} onClick={() => move(i, i - 1)} />
          <Button variant="quiet" icon={ArrowDown} disabled={i === steps.length - 1} aria-label={`${i + 1}. işlemi aşağı taşı`} onClick={() => move(i, i + 1)} />
          <Button variant="quiet" icon={Trash2} aria-label={`${i + 1}. işlemi listeden çıkar`} onClick={() => change(steps.filter((_, n) => n !== i))} />
        </span>
      </div>
    </li>)}</ol>
    {steps.length < 30 && <Button icon={Plus} onClick={() => change([...steps, { title: '', source: '', official: false }])}>İşlem ekle</Button>}
  </section>;
}

// Müdür: ruhsattaki türe göre kayıt ve ayrılma işlemlerini yazar. Açılmış dosyalar sonraki değişiklikten etkilenmez.
export default function EnrolmentRules({ d, change }) {
  const lists = values => change(changedRules(d, values));
  const ready = readyLists[d.kind];
  const empty = !d.join.length && !d.leave.length;
  return <div className="space-y-8">
    <section className="space-y-4" aria-label="Kurum türü">
      <Input label="Ruhsattaki kurum türü" name="kind" value={d.kind || ''} onChange={e => lists({ kind: e.target.value || null })}>
        <option value="">Seçilmedi</option>
        {Object.entries(institutionKinds).map(([key, name]) => <option key={key} value={key}>{name}</option>)}
      </Input>
      {ready ? <>
        <p className="max-w-3xl leading-6">Bu tür için hazır liste, <a href={regulation} target="_blank" rel="noreferrer"
          className="focus-ring rounded-control text-accent-text underline underline-offset-4">Özel Öğretim Kurumları Yönetmeliği</a>’nin 5 Eylül 2025
          değişikliği dahil metninden çıkarıldı. Hukuki görüş yerine geçmez. Kurumunuzun sorumlusu güncel metinle karşılaştırıp kesinleştirmeli.</p>
        {empty ? <Button onClick={() => lists(ready)}>Hazır listeyi getir</Button>
          : <p>Hazır listeyi yeniden getirmek için önce iki listedeki işlemleri çıkarın.</p>}
      </> : d.kind && <p className="max-w-3xl leading-6">Bu tür için hazır liste yok. İşlemleri kurumunuzun bağlı olduğu kurallara göre aşağıya yazın.</p>}
    </section>
    {['join', 'leave'].map(kind => <Steps key={kind} kind={kind} steps={d[kind]} change={steps => lists({ [kind]: steps })} />)}
    {!empty && <section aria-labelledby="review-title" className="space-y-4">
      <h3 id="review-title" className="font-semibold">Sorumlunun incelemesi</h3>
      <p className="max-w-3xl leading-6">Listeyi kaydedin, aşağıdaki örnek dosyayı yazdırıp sorumlunuza okutun. İncelemeyi bitirince adını ve günü yazın.
        Liste değişirse bu kayıt silinir, yeniden incelenmesi gerekir.</p>
      <div className="grid gap-4 sm:grid-cols-2">
        <Input label="İnceleyen kişi" name="reviewed_by" maxLength={100} required={Boolean(d.reviewed_on)} value={d.reviewed_by} onChange={e => change({ reviewed_by: e.target.value })} />
        <Input label="İnceleme günü" name="reviewed_on" type="date" max={today()} required={Boolean(d.reviewed_by)} value={d.reviewed_on || ''}
          onChange={e => change({ reviewed_on: e.target.value || null })} />
      </div>
    </section>}
  </div>;
}

// Kaydedilmiş listelerin kâğıt örneği.
export function EnrolmentSample({ rules, institution }) {
  return <div className="space-y-6">
    <div className="flex flex-wrap items-center justify-between gap-3 print:hidden">
      <div className="flex flex-wrap items-center gap-3">
        <h2 className="text-lg font-semibold">Örnek dosya</h2>
        <Badge tone={rules.reviewed_by ? 'good' : 'warn'}>{rules.reviewed_by
          ? `${rules.reviewed_by} inceledi, ${dated(rules.reviewed_on)}` : 'Sorumlu henüz incelemedi'}</Badge>
      </div>
      <Button icon={Printer} onClick={() => window.print()}>Yazdır</Button>
    </div>
    {['join', 'leave'].filter(kind => rules[kind].length).map(kind => <article key={kind} aria-labelledby={'sample-' + kind} className="space-y-3">
      <h3 id={'sample-' + kind} className="font-semibold">{institution} · {fileNames[kind]} dosyası</h3>
      <p>Öğrenci: ………………………………… &nbsp; {fileNames[kind]} günü: …… / …… / …………</p>
      <ol className="divide-y divide-line border-y border-line">{rules[kind].map((step, i) => <li key={i} className="grid gap-x-4 gap-y-1 py-2 sm:grid-cols-[1fr_14rem] print:grid-cols-[1fr_14rem]">
        <span className="min-w-0 wrap-anywhere">☐ {i + 1}. {step.title}{step.source && <span className="block text-ink-muted">{step.source}</span>}
          {step.official && <strong className="block">Resmî sisteme girilir</strong>}</span>
        <span className="text-ink-muted">Yapan: …………… Tarih: …………</span>
      </li>)}</ol>
    </article>)}
    <p>{rules.reviewed_by ? `İnceleyen: ${rules.reviewed_by}, ${dated(rules.reviewed_on)}` : 'İnceleyen: ………………………… Tarih: ………… İmza: …………'}</p>
  </div>;
}
