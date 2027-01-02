import { useEffect, useRef, useState } from 'react';
import { Download, FileUp, TriangleAlert } from 'lucide-react';
import Badge from '../components/Badge';
import Button from '../components/Button';
import Segments from '../components/Segments';
import api from '../services/api';
import { reasonOf } from '../services/schoolLanguage';

const states = {
  new: ['good', 'Eklenecek'], similar: ['warn', 'Aynı adda öğrenci var'], number: ['good', 'Numarası eklenecek'],
  known: ['plain', 'Zaten kayıtlı'], conflict: ['bad', 'Kayıtla çelişiyor'], invalid: ['bad', 'Hatalı satır'],
};
const attention = ['similar', 'conflict', 'invalid'];
const choice = 'flex min-w-0 cursor-pointer items-start gap-3 rounded-control border border-line p-3 text-sm';
const tick = 'focus-ring mt-0.5 size-4 shrink-0 accent-accent';
const people = count => count + ' öğrenci';

export default function StudentTransfer({ onImport }) {
  const [file, setFile] = useState(null);
  const [preview, setPreview] = useState(null);
  const [include, setInclude] = useState([]); // Başka bir öğrenci olduğu onaylanan benzer adlı satırlar.
  const [parents, setParents] = useState(false);
  const [payers, setPayers] = useState(false);
  const [filter, setFilter] = useState('all');
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState('');
  const [error, setError] = useState('');
  const picker = useRef(null);
  const heading = useRef(null);

  useEffect(() => { if (preview) heading.current.focus(); }, [preview]);

  async function download(extension, template = false) {
    setError('');
    setMessage('');
    try {
      const { data } = await api.get('/users/students/export', { params: { extension, template }, responseType: 'blob' });
      const link = document.createElement('a');
      link.href = URL.createObjectURL(data);
      link.download = (template ? 'ornek-ogrenci-listesi.' : 'ogrenciler.') + extension;
      link.click();
      setTimeout(() => URL.revokeObjectURL(link.href), 1000);
    } catch {
      setError('Dosya indirilemedi.');
    }
  }

  async function read(event) {
    const input = event.currentTarget;
    const chosen = input.files[0];
    if (!chosen) return;
    setBusy(true);
    setError('');
    setMessage('');
    try {
      const { data } = await api.postForm('/users/students/import/preview', { file: chosen });
      setFile(chosen);
      setPreview(data);
      setInclude([]);
      setParents(false);
      setPayers(false);
      setFilter(data.rows.some(row => attention.includes(row.status)) ? 'attention' : 'all');
    } catch (failure) {
      setError(reasonOf(failure, 'Dosya okunamadı. Bağlantınızı ve dosyayı kontrol edin.'));
    } finally {
      // Aynı dosya düzeltilip yeniden seçilebilsin.
      input.value = '';
      setBusy(false);
    }
  }

  function close(text = '') {
    setPreview(null);
    setFile(null);
    setError('');
    setMessage(text);
    setTimeout(() => picker.current?.focus());
  }

  const rows = preview?.rows || [];
  const count = (...statuses) => rows.filter(row => statuses.includes(row.status)).length;
  const added = rows.filter(row => row.status === 'new' || include.includes(row.line));
  const numbered = count('number');
  const withParent = added.filter(row => row.parent_email).length;
  const skipped = rows.length - added.length - numbered;

  async function save(event) {
    event.preventDefault();
    if (busy) return;
    if (!added.length && !numbered) return setError('Eklenecek yeni öğrenci yok. Dosyayı düzeltip yeniden seçin.');
    setBusy(true);
    setError('');
    try {
      const payload = { digest: preview.digest, include, parents: parents && withParent > 0, payers: parents && payers };
      await api.postForm('/users/students/import', { file, payload: JSON.stringify(payload) }, { timeout: 60000 });
      close([added.length && people(added.length) + ' eklendi.', numbered && numbered + ' öğrenci numarası kaydedildi.',
        skipped && skipped + ' satır alınmadı.'].filter(Boolean).join(' '));
      onImport();
    } catch (failure) {
      setError(reasonOf(failure, failure.response ? 'Öğrenciler eklenemedi. Dosyayı yeniden seçin.'
        : 'Kaydın sonucu doğrulanamadı. Dosyayı yeniden seçin, eklenmiş olanlar “Zaten kayıtlı” görünür.'));
    } finally {
      setBusy(false);
    }
  }

  const problem = error && <p role="alert" className="flex items-start gap-2 font-medium text-danger">
    <TriangleAlert size={16} className="mt-0.5 shrink-0" />{error}</p>;
  const shown = filter === 'attention' ? rows.filter(row => attention.includes(row.status)) : rows;

  return <details className="rounded-panel border border-line bg-surface p-4 text-sm sm:px-6 print:hidden">
    <summary className="focus-ring cursor-pointer font-semibold">Toplu öğrenci aktarımı · Excel ve CSV</summary>
    {!preview ? <div className="mt-4 space-y-4">
      <p className="max-w-3xl text-ink-muted">Önce her satırın sonucunu görürsünüz, onaylayana kadar hiçbir şey kaydedilmez. Ad, Soyad ve E-posta zorunludur.
        Sınıf, Öğrenci No ve veli bilgileri boş kalabilir. Bir dosyada en çok 500 öğrenci olabilir (en çok 1 MB).
        Kayıtlı bir öğrencinin velisi dosyadan eklenmez, listeden öğrencinin bilgilerini açıp bağlayın.</p>
      <div className="flex flex-wrap items-center gap-2">
        <label className={'relative inline-flex min-h-9 cursor-pointer items-center gap-2 rounded-control bg-accent px-3 py-1.5 font-medium text-white hover:bg-accent-hover has-focus-visible:outline-2 has-focus-visible:outline-offset-2 has-focus-visible:outline-accent-text ' + (busy ? 'opacity-60' : '')}>
          <FileUp size={16} />{busy ? 'Dosya okunuyor…' : 'Öğrenci dosyası seç'}
          <input ref={picker} type="file" accept=".xlsx,.csv" disabled={busy} onChange={read} className="sr-only" />
        </label>
        <Button icon={Download} onClick={() => download('xlsx', true)}>Örnek Excel</Button>
        <Button icon={Download} onClick={() => download('csv', true)}>Örnek CSV</Button>
      </div>
      {problem}
      <p role="status" className="font-medium text-emerald-700 in-[.scheme-dark]:text-emerald-300">{message}</p>
      <div className="flex flex-wrap items-center gap-2 border-t border-line pt-4">
        <strong className="mr-2">Aktif öğrencileri indir</strong>
        <Button onClick={() => download('xlsx')}>Excel indir</Button>
        <Button onClick={() => download('csv')}>CSV indir</Button>
      </div>
    </div> : <form onSubmit={save} noValidate aria-label="Öğrenci aktarımı ön izleme" className="mt-4 space-y-4">
      <div>
        <h2 ref={heading} tabIndex={-1} className="focus-ring text-base font-semibold">Ön izleme · henüz kaydedilmedi</h2>
        <p className="text-ink-muted wrap-anywhere">{file.name}</p>
      </div>
      <p role="status" className="tabular-nums">{rows.length} satır okundu, <strong>{people(added.length)} eklenecek</strong>.
        {numbered > 0 && ` ${numbered} kayıtlı öğrencinin numarası eklenecek.`} {skipped > 0 && `${skipped} satır alınmayacak.`}</p>
      {preview.new_grades.length > 0 && <p className="flex items-start gap-2"><TriangleAlert size={16} className="mt-0.5 shrink-0 text-amber-700 in-[.scheme-dark]:text-amber-300" />
        <span>Kurumda ilk kez kullanılacak sınıf: <strong className="wrap-anywhere">{preview.new_grades.join(', ')}</strong>. Yazım hatasıysa dosyayı düzeltip yeniden seçin.</span></p>}
      <Segments label="Satır filtresi" value={filter} onChange={setFilter}
        options={[['attention', `Kontrol gerekenler (${count(...attention)})`], ['all', `Tümü (${rows.length})`]]} />
      {!shown.length && <p>Kontrol gereken satır yok.</p>}
      <ul className="max-h-[32rem] divide-y divide-line overflow-y-auto rounded-control border border-line" tabIndex={0} aria-label="Dosyadaki satırlar">{shown.map(row => {
        const [tone, text] = states[row.status];
        return <li key={row.line} className="grid gap-2 p-3 sm:grid-cols-[minmax(0,1fr)_minmax(0,1fr)]">
          <div className="min-w-0 space-y-1">
            <p className="font-medium wrap-anywhere">{row.name || 'Adı yazılmamış'}{row.grade && ' · ' + row.grade}{row.number && ' · No ' + row.number}</p>
            <p className="text-ink-muted wrap-anywhere tabular-nums">{row.line}. satır{row.email && ' · ' + row.email}</p>
            {row.parent && <p className="text-ink-muted wrap-anywhere">Veli: {row.parent} · {row.parent_email}{row.parent_known && ' (kayıtlı)'}</p>}
          </div>
          <div className="min-w-0 space-y-2">
            <Badge tone={tone}>{text}</Badge>
            {row.reason && <p className="wrap-anywhere">{row.reason}</p>}
            {row.status === 'similar' && <label className="flex cursor-pointer items-start gap-2"><input type="checkbox" className={tick} checked={include.includes(row.line)}
              onChange={e => { setInclude(prev => e.target.checked ? [...prev, row.line] : prev.filter(line => line !== row.line)); setError(''); }} />
              <span>Başka bir öğrenci, ekle<span className="sr-only"> · {row.name}, {row.line}. satır</span></span></label>}
          </div>
        </li>;
      })}</ul>
      {withParent > 0 && <div className="grid gap-2 sm:grid-cols-2">
        <label className={choice}><input type="checkbox" className={tick} checked={parents} onChange={e => setParents(e.target.checked)} />
          <span><strong className="block">{withParent} öğrencinin velisini de ekle</strong>Velilerin kimliğini ve öğrencileriyle bağını kontrol ettim.
            Kontrol eden olarak adım ve tarih kaydedilsin.</span></label>
        <label className={choice + (parents ? '' : ' opacity-60')}><input type="checkbox" className={tick} disabled={!parents} checked={parents && payers} onChange={e => setPayers(e.target.checked)} />
          <span><strong className="block">Ödeme sorumlusu olsunlar</strong>Sözleşme ve taksitleri görürler, taksit hatırlatması alırlar.</span></label>
      </div>}
      <p className="text-ink-muted">Eklenen kişiler ilk şifrelerini giriş sayfasındaki “Şifremi unuttum” ile belirler. E-posta gitmiyorsa kişiye listeden giriş kodu verin.</p>
      {problem}
      <div className="flex flex-wrap justify-end gap-2">
        <Button aria-disabled={busy} onClick={() => { if (!busy) close(); }}>Vazgeç</Button>
        <Button type="submit" variant="primary" aria-disabled={busy}>{busy ? 'Kaydediliyor…' : added.length || !numbered ? `Kontrol ettim, ${people(added.length)} ekle` : 'Kontrol ettim, numaraları kaydet'}</Button>
      </div>
    </form>}
  </details>;
}
