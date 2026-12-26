import { Link } from 'react-router-dom'

export function Button({ to, variant = 'secondary', className = '', children, ...props }) {
  const classes = `button button-${variant} ${className}`.trim()
  if (to) return <Link to={to} className={classes} {...props}>{children}</Link>
  return <button type="button" className={classes} {...props}>{children}</button>
}
