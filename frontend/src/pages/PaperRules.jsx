import { Plus, Trash2 } from 'lucide-react';
import Button from '../components/Button';
import Input from '../components/Input';

// Müdür: öğrencilerden istenen belgeler. Adı değişen belgenin teslimleri korunur.
export default function PaperRules({ d, change }) {
  const edit = (i, values) => change({ kinds: d.kinds.map((kind, n) => n === i ? { ...kind, ...values } : kind) });
  const yearly = d.kinds.some(kind => kind.yearly);
  return <div className="space-y-6">
    <p className="max-w-3xl leading-6">Her öğrenciden istediğiniz belgeleri yazın. Teslim edilmeyenler Öğrenciler sayfasında listelenir. Yalnız gerçekten gereken
      belgeyi isteyin. Kimlik fotokopisi veya sağlık raporu gibi belgeleri sisteme yüklemeniz gerekmez, teslim alındığını işaretlemek yeter.</p>
    <Input label="Dönem" name="term" maxLength={20} required={yearly} placeholder="Örn. 2026-2027" value={d.term} onChange={e => change({ term: e.target.value })}
      className="sm:max-w-xs" help="Dönem adı değişince “Her dönem istenir” işaretli belgeler yeniden eksik görünür. Önceki dönemin belgeleri silinmez." />
    <section aria-labelledby="paper-kinds" className="space-y-4">
      <h3 id="paper-kinds" className="font-semibold">İstenen belgeler</h3>
      {!d.kinds.length && <p>Henüz belge yazılmadı.</p>}
      <ol className="space-y-3">{d.kinds.map((kind, i) => <li key={kind.key || i} className="flex flex-wrap items-end gap-x-4 gap-y-3 rounded-control border border-line p-4">
        <Input label={i + 1 + '. belge'} name={`kind-${i}`} required minLength={3} maxLength={100} placeholder="Örn. Öğrenim belgesi" value={kind.title}
          onChange={e => edit(i, { title: e.target.value })} className="flex-1 basis-60" />
        <label className="flex min-h-10 cursor-pointer items-center gap-2"><input type="checkbox" className="focus-ring size-4 accent-accent" checked={kind.yearly}
          onChange={e => edit(i, { yearly: e.target.checked })} />Her dönem istenir<span className="sr-only"> · {i + 1}. belge</span></label>
        <Button variant="quiet" icon={Trash2} aria-label={`${i + 1}. belgeyi listeden çıkar`} onClick={() => change({ kinds: d.kinds.filter((_, n) => n !== i) })} />
      </li>)}</ol>
      {d.kinds.length < 30 && <Button icon={Plus} onClick={() => change({ kinds: [...d.kinds, { title: '', yearly: false }] })}>Belge ekle</Button>}
    </section>
  </div>;
}
