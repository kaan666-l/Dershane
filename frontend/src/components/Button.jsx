const variants = {
  primary: 'border-accent bg-accent text-white enabled:hover:border-accent-hover enabled:hover:bg-accent-hover',
  secondary: 'border-line-strong bg-surface text-ink enabled:hover:bg-accent-soft',
  quiet: 'border-transparent text-accent-text enabled:hover:bg-accent-soft',
};

export default function Button({ variant = 'secondary', icon: Icon, children, ...props }) {
  return <button type="button" {...props}
    className={'focus-ring inline-flex min-h-9 items-center justify-center gap-2 rounded-control border px-3 py-1.5 text-sm font-medium disabled:opacity-50 ' + variants[variant]}>
    {Icon && <Icon size={16} className="shrink-0" />}{children}
  </button>;
}
