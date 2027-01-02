import { useLayoutEffect, useRef } from 'react';
import { CircleCheck, TriangleAlert, X } from 'lucide-react';
import Button from './Button';

// toast: { text, error? }. Başarı kendiliğinden kapanır, hata kullanıcı kapatana kadar kalır.
export default function Toast({ toast, setToast }) {
  const ref = useRef(null);

  useLayoutEffect(() => {
    const box = ref.current;
    // Açık bir pencere varsa bildirim onun üstüne taşınır.
    if (toast && box.matches(':popover-open') && document.querySelector('dialog[open]')) box.hidePopover();
    if (!box.matches(':popover-open')) box.showPopover();
    if (!toast || toast.error) return;
    const timer = setTimeout(() => setToast(null), 6000);
    return () => clearTimeout(timer);
  }, [toast, setToast]);

  const Icon = toast?.error ? TriangleAlert : CircleCheck;
  return <div ref={ref} popover="manual" aria-live="polite"
    className="fixed inset-x-4 top-auto bottom-4 m-0 h-auto w-auto overflow-visible border-0 bg-transparent p-0 text-ink sm:left-auto sm:w-96">
    {toast && <div className={'flex items-start gap-3 rounded-panel border bg-surface p-3 text-sm shadow-sm ' + (toast.error ? 'border-danger' : 'border-line-strong')}>
      <Icon size={18} aria-hidden="true" className={'mt-2 shrink-0 ' + (toast.error ? 'text-danger' : 'text-emerald-700 in-[.scheme-dark]:text-emerald-300')} />
      <p role={toast.error ? 'alert' : undefined} className="min-w-0 flex-1 wrap-anywhere py-2 font-medium">{toast.text}</p>
      <Button variant="quiet" icon={X} aria-label="Bildirimi kapat" onClick={() => setToast(null)} />
    </div>}
  </div>;
}
