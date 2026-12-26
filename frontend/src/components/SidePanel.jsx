import { useEffect, useId, useRef } from 'react'
import { X } from 'lucide-react'

export function SidePanel({ open, title, subtitle, closeLabel = "Close panel", onClose, children }) {
  const dialog = useRef(null)
  const heading = useId()

  useEffect(() => {
    const panel = dialog.current
    if (open && !panel.open) panel.showModal()
    if (!open && panel.open) panel.close()
  }, [open])

  return (
    <dialog className="side-panel" ref={dialog} onClose={onClose} aria-labelledby={heading}>
      <div className="drawer-header">
        <div>{subtitle && <p className="detail-label">{subtitle}</p>}<h2 id={heading}>{title}</h2></div>
        <form method="dialog"><button className="icon-button" type="submit" aria-label={closeLabel}><X size={21} aria-hidden="true" /></button></form>
      </div>
      {children}
    </dialog>
  )
}
