export default function EmptyState({ icon: Icon, title, children, action, role }) {
  return <div role={role} className="flex flex-col items-center gap-2 rounded-panel border border-line bg-surface px-6 py-12 text-center">
    <Icon size={24} className={role === 'alert' ? 'text-danger' : 'text-ink-muted'} />
    <h2 className="font-semibold">{title}</h2>
    <p className="mb-2 max-w-sm text-sm text-ink-muted">{children}</p>
    {action}
  </div>;
}
