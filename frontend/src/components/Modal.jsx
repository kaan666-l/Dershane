import { useId, useLayoutEffect, useRef } from 'react';
import { X } from 'lucide-react';
import Button from './Button';

const focusable = 'button:enabled, input:enabled, select:enabled, textarea:enabled, a[href], summary';

/*
 * Tarayıcının kendi dialog öğesini kullanır. Arkadaki sayfa etkileşime kapanır, odak kapanışta açan düğmeye döner.
 * locked işlem sürerken kapatmayı engeller. closable sağ üstteki kapatma düğmesini gösterir.
 */
export default function Modal({ title, describedBy, wide = false, locked = false, closable = true, onClose, children }) {
  const id = useId();
  const ref = useRef(null);

  useLayoutEffect(() => {
    const dialog = ref.current;
    const trigger = document.activeElement;
    dialog.showModal();
    dialog.querySelector('input:checked')?.focus();
    return () => {
      dialog.close();
      // Açan düğme gizlendiyse (mobil menü gibi) odak en yakın görünür düğmeye geçer.
      const lost = () => document.activeElement === document.body || dialog.contains(document.activeElement);
      for (let area = trigger?.parentElement; area && lost(); area = area.parentElement) {
        for (const button of area.querySelectorAll('button:enabled')) {
          button.focus();
          if (!lost()) break;
        }
      }
    };
  }, []);

  function handleKey(event) {
    if (event.key === 'Escape') {
      event.preventDefault();
      if (!locked) onClose();
    }
    if (event.key !== 'Tab') return;
    const items = [...ref.current.querySelectorAll(focusable)].filter(item => item.type !== 'radio' || item.checked);
    const [from, to] = event.shiftKey ? [items[0], items.at(-1)] : [items.at(-1), items[0]];
    if (from && document.activeElement === from) {
      event.preventDefault();
      to.focus();
    }
  }

  // Tarayıcı pencereyi kendisi kapatırsa ekran durumu da güncellenir. Süren işlemde pencere geri açılır.
  function handleClose(event) {
    if (event.currentTarget.open) return;
    if (locked) event.currentTarget.showModal();
    else onClose();
  }

  return <dialog ref={ref} aria-labelledby={id} aria-describedby={describedBy} onKeyDown={handleKey} onClose={handleClose}
    onCancel={event => { event.preventDefault(); if (!locked) onClose(); }}
    className={'m-auto max-h-[calc(100dvh-2rem)] w-[calc(100%-2rem)] overflow-y-auto overscroll-contain rounded-panel border border-line bg-surface p-4 text-ink backdrop:bg-black/60 sm:p-6 ' +
      (wide === 'full' ? 'max-w-7xl' : wide ? 'max-w-3xl' : 'max-w-lg')}>
    <div className="mb-4 flex items-start justify-between gap-3">
      <h2 id={id} className="min-w-0 wrap-anywhere text-lg font-semibold">{title}</h2>
      {closable && <Button variant="quiet" icon={X} aria-label="Kapat" onClick={onClose} />}
    </div>
    {children}
  </dialog>;
}
