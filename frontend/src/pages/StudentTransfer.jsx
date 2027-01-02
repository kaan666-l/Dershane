import { useState } from 'react';
import api from '../services/api';
import { reasonOf } from '../services/schoolLanguage';

export default function StudentTransfer({ onImport }) {
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState('');
  const [error, setError] = useState('');

  async function download(extension, template = false) {
    setBusy(true);
    setError('');
    setMessage('');
    try {
      const { data } = await api.get('/users/students/export', { params: { extension, template }, responseType: 'blob' });
      const link = document.createElement('a');
      link.href = URL.createObjectURL(data);
      link.download = (template ? 'sablon.' : 'ogrenciler.') + extension;
      link.click();
      setTimeout(() => URL.revokeObjectURL(link.href), 1000);
    } catch {
      setError('Dosya indirilemedi.');
    } finally {
      setBusy(false);
    }
  }

  async function upload(event) {
    event.preventDefault();
    const form = event.currentTarget;
    setMessage('');
    setError('');
    setBusy(true);
    try {
      const { data } = await api.post('/users/students/import', new FormData(form), {
        headers: { 'Content-Type': 'multipart/form-data' },
      });
      setMessage(data.created + ' öğrenci eklendi.');
      form.reset();
      onImport();
    } catch (err) {
      setError(reasonOf(err, 'Aktarım doğrulanamadı. Listeyi yenileyin.'));
    } finally {
      setBusy(false);
    }
  }

  return <details className="print:hidden rounded-xl border border-slate-500/30 p-4 text-sm">
    <summary className="cursor-pointer font-semibold">Toplu öğrenci aktarımı · Excel ve CSV</summary>
    <fieldset className="mt-4 space-y-4" disabled={busy}>
      <p>Ad, Soyad, E-posta ve Sınıf sütunlarını kullanın. Sınıf boş kalabilir. En fazla 100 satır, 1 MB.
        Mevcut e-postalar varsa dosya kaydedilmez.</p>
      <p>Yeni öğrenciler ilk şifrelerini giriş sayfasındaki “Şifremi unuttum” ile oluşturur. E-posta gitmiyorsa öğrenciye listeden giriş kodu verin.</p>
      <div className="flex flex-wrap gap-3">
        <button onClick={() => download('xlsx', true)}>Excel şablonu</button>
        <button onClick={() => download('csv', true)}>CSV şablonu</button>
      </div>
      <form onSubmit={upload} className="flex flex-wrap items-center gap-3">
        <input className="min-w-0 max-w-full file:rounded-lg file:bg-slate-500/15 file:p-2" type="file"
          name="file" aria-label="Öğrenci dosyası" required accept=".xlsx,.csv" />
        <button className="rounded-lg bg-indigo-600 px-4 py-2 text-white">{busy ? 'İşleniyor…' : 'İçe aktar'}</button>
      </form>
      <div className="flex flex-wrap gap-3 border-t border-slate-500/20 pt-3">
        <strong>Aktif öğrencileri indir</strong>
        <button onClick={() => download('xlsx')}>Excel indir</button>
        <button onClick={() => download('csv')}>CSV indir</button>
      </div>
    </fieldset>
    {error && <p role="alert" className="mt-3">{error}</p>}
    {message && <p role="status" className="mt-3">{message}</p>}
  </details>;
}
