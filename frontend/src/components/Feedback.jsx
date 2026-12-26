import { Button } from './Button.jsx'

export function Feedback({ title, description, children = description, action, to, onAction, busy = false }) {
  return (
    <section className="feedback" aria-busy={busy}>
      <div role={busy ? 'status' : undefined}>
        <h2>{title}</h2>
        {children && <p>{children}</p>}
      </div>
      {action && (to || onAction) && <Button to={to} onClick={onAction}>{action}</Button>}
    </section>
  )
}

export function PageLoading() {
  return <Feedback title="Loading…" busy />
}
