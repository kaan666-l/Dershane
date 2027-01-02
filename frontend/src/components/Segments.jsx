// Aynı sayfadaki görünümler arasında geçiş. options: [[değer, etiket], ...]
export default function Segments({ label, value, options, onChange, disabled }) {
  return <div role="group" aria-label={label} className="flex flex-wrap print:hidden gap-x-5 border-b border-line text-sm font-medium">
    {options.map(([key, text]) => <button key={key} type="button" aria-pressed={value === key} disabled={disabled && value !== key}
      onClick={() => { if (value !== key) onChange(key); }}
      className="focus-ring -mb-px border-b-2 border-transparent px-1 py-2 text-ink-muted enabled:hover:text-ink disabled:opacity-50 aria-pressed:border-accent-text aria-pressed:text-ink">{text}</button>)}
  </div>;
}
