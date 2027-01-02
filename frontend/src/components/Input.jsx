import { useId } from 'react';

// Seçenek (children) verilirse aynı etiket ve hata düzeniyle seçim kutusu, rows verilirse çok satırlı metin alanı olur.
export default function Input({ label, help, error, icon: Icon, className = '', children, ...props }) {
  const id = useId();
  const Field = children ? 'select' : props.rows ? 'textarea' : 'input';
  const notes = [help && id + 'help', error && id + 'error'].filter(Boolean).join(' ');
  return <div className={'min-w-0 print:hidden ' + className}>
    <label htmlFor={id} className="mb-1 block text-sm font-medium text-ink">
      {label}{props.required && <span aria-hidden="true" className="text-danger"> *</span>}
    </label>
    <div className="relative">
      {Icon && <Icon size={16} aria-hidden="true" className="pointer-events-none absolute left-3 top-1/2 -translate-y-1/2 text-ink-muted" />}
      <Field {...props} id={id} aria-invalid={error ? true : undefined} aria-describedby={notes || undefined}
        className={'focus-ring block min-h-10 w-full rounded-control border bg-surface px-3 py-2 text-base text-ink placeholder:text-ink-muted sm:text-sm ' +
          (error ? 'border-danger' : 'border-line-strong') + (Icon ? ' pl-9' : '')}>{children}</Field>
    </div>
    {help && <p id={id + 'help'} className="mt-1 text-sm text-ink-muted">{help}</p>}
    {error && <p id={id + 'error'} className="mt-1 text-sm font-medium text-danger">{error}</p>}
  </div>;
}
