const tones = {
  accent: 'bg-accent-soft text-accent-text',
  good: 'bg-emerald-100 text-emerald-900 in-[.scheme-dark]:bg-emerald-950 in-[.scheme-dark]:text-emerald-200',
  warn: 'bg-amber-100 text-amber-900 in-[.scheme-dark]:bg-amber-950 in-[.scheme-dark]:text-amber-200',
  bad: 'bg-rose-100 text-rose-900 in-[.scheme-dark]:bg-rose-950 in-[.scheme-dark]:text-rose-200',
  plain: 'bg-canvas text-ink-muted ring-1 ring-inset ring-line',
};

export default function Badge({ tone = 'accent', children }) {
  return <span className={'inline-block rounded-full px-2 py-0.5 text-xs font-semibold ' + tones[tone]}>{children}</span>;
}
