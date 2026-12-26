import { useEffect, useId, useRef, useState } from 'react'
import './fields.css'

export function FieldPopover({ label, hideLabel, valueLabel, icon: Icon, panelClass = '', required, invalidMessage, onOpen, initialFocus, children }) {
  const id = useId()
  const trigger = useRef(null)
  const panel = useRef(null)
  const [open, setOpen] = useState(false)
  const [invalid, setInvalid] = useState(false)

  function positionPanel() {
    const anchor = trigger.current.getBoundingClientRect()
    const popup = panel.current
    const width = Math.min(Math.max(anchor.width, 272), window.innerWidth - 20)
    popup.style.width = `${width}px`
    const below = window.innerHeight - anchor.bottom - 12
    const above = anchor.top - 12
    const placeAbove = below < popup.scrollHeight && above > below
    popup.style.maxHeight = `${Math.max(80, placeAbove ? above : below)}px`
    popup.style.left = `${Math.max(10, Math.min(anchor.left, window.innerWidth - width - 10))}px`
    popup.style.top = `${placeAbove ? anchor.top - popup.offsetHeight - 6 : anchor.bottom + 6}px`
  }

  function show() {
    onOpen?.()
    panel.current.showPopover()
    positionPanel()
    initialFocus?.current?.focus({ preventScroll: true })
  }

  function close() {
    panel.current.hidePopover()
    setInvalid(false)
    trigger.current.focus({ preventScroll: true })
  }

  useEffect(() => {
    if (!open) return
    window.addEventListener('resize', positionPanel)
    window.addEventListener('scroll', positionPanel, true)
    return () => {
      window.removeEventListener('resize', positionPanel)
      window.removeEventListener('scroll', positionPanel, true)
    }
  }, [open])

  return (
    <div className="picker-field">
      <span className={hideLabel ? 'sr-only' : 'picker-label'} id={`${id}-label`}>{label}</span>
      <button
        ref={trigger}
        type="button"
        className="picker-trigger"
        aria-labelledby={`${id}-label ${id}-value`}
        aria-haspopup="dialog"
        aria-expanded={open}
        aria-controls={`${id}-picker`}
        aria-invalid={invalid && Boolean(invalidMessage)}
        popoverTarget={`${id}-picker`}
        onClick={(event) => {
          event.preventDefault()
          if (panel.current.matches(':popover-open')) close()
          else show()
        }}
      >
        <span id={`${id}-value`}>{valueLabel}</span><Icon size={16} aria-hidden="true" />
      </button>
      {required && <input
        className="sr-only"
        aria-hidden="true"
        tabIndex={-1}
        required
        value={invalidMessage ? '' : 'selected'}
        onChange={() => {}}
        onInvalid={(event) => {
          event.preventDefault()
          setInvalid(true)
          if (!panel.current.matches(':popover-open')) show()
        }}
      />}
      {invalid && invalidMessage && <p className="picker-error" role="alert">{invalidMessage}</p>}
      <div
        ref={panel}
        popover="auto"
        role="dialog"
        id={`${id}-picker`}
        aria-labelledby={`${id}-label`}
        className={`picker-panel ${panelClass}`}
        onToggle={(event) => setOpen(event.newState === 'open')}
        onKeyDown={(event) => {
          if (event.key === 'Escape') {
            event.preventDefault()
            close()
          }
        }}
      >
        {children({ id, close })}
      </div>
    </div>
  )
}
