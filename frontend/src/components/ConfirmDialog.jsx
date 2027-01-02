import { useEffect, useId, useRef, useState } from 'react';
import { flushSync } from 'react-dom';
import Button from './Button';
import Modal from './Modal';

/*
 * onConfirm hata metni döndürürse pencere açık kalır ve hatayı gösterir. Boş dönerse pencere kapanır, sonra onDone çalışır.
 * onConfirm hata fırlatırsa sonuç belirsizdir. Pencere uyarır, kapatılabilir ama işlemi yeniden göndermez.
 * retry kapalıysa hiçbir hatadan sonra aynı işlem yeniden gönderilemez.
 */
export default function ConfirmDialog({ title, children, confirmLabel, retry = true, onConfirm, onDone, onClose }) {
  const id = useId();
  const running = useRef(false);
  const problem = useRef(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const [canRetry, setCanRetry] = useState(retry);

  useEffect(() => { if (error) problem.current.focus(); }, [error]);

  async function confirm() {
    if (running.current) return;
    running.current = true;
    setBusy(true);
    setError('');
    let failure;
    try {
      failure = await onConfirm?.();
    } catch {
      setCanRetry(false);
      failure = 'İşlemin sonucu doğrulanamadı. Tekrar denemeden önce sayfayı yenileyip listeyi kontrol edin.';
    }
    if (failure) {
      running.current = false;
      setBusy(false);
      setError(failure);
      return;
    }
    // Önce pencere kapanır ve odak geri döner. onDone odağı başka yere taşıyabilir.
    flushSync(onClose);
    onDone?.();
  }

  return <Modal title={title} describedBy={typeof children === 'string' ? id : undefined} locked={busy} closable={false} onClose={onClose}>
    <fieldset disabled={busy} id={id} className="min-w-0 wrap-anywhere text-sm leading-6">{children}</fieldset>
    {error && <p ref={problem} tabIndex={-1} role="alert" className="focus-ring mt-4 text-sm font-medium text-danger">{error}</p>}
    <div className="mt-6 flex flex-wrap justify-end gap-2">
      <Button aria-disabled={busy} onClick={() => { if (!busy) onClose(); }}>{error && !canRetry ? 'Kapat' : 'Vazgeç'}</Button>
      {(!error || canRetry) && <Button variant="primary" aria-disabled={busy} onClick={confirm}>{busy ? 'İşlem sürüyor…' : confirmLabel}</Button>}
    </div>
  </Modal>;
}
