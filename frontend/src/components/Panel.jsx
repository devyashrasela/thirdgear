import { useId } from 'react'

export function Panel({ id, title, description, actions, className = '', children }) {
  const heading = useId()
  return (
    <section id={id} className={`dashboard-panel ${className}`.trim()} tabIndex={id ? -1 : undefined} aria-labelledby={heading}>
      <header className="panel-header">
        <div><h2 id={heading}>{title}</h2>{description && <p>{description}</p>}</div>
        {actions}
      </header>
      {children}
    </section>
  )
}
