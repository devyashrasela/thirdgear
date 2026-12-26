export function StatusBadge({ tone = 'neutral', children }) {
  return <span className={`status status-${tone}`}><span aria-hidden="true" />{children}</span>
}
