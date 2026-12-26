import { useEffect, useRef } from 'react'
import { X } from 'lucide-react'

const SHOWN_FOR_MS = 6000

// A success message at the top of the screen. It closes itself, or on the cross.
export function Toast({ message, onClose }) {
  const close = useRef(onClose)
  useEffect(() => {
    close.current = onClose
  })
  useEffect(() => {
    if (!message) return undefined
    const timer = setTimeout(() => close.current(), SHOWN_FOR_MS)
    return () => clearTimeout(timer)
  }, [message])

  if (!message) return null
  return (
    <div className="toast" role="status">
      <span>{message}</span>
      <button type="button" aria-label="Dismiss message" onClick={onClose}><X size={16} aria-hidden="true" /></button>
    </div>
  )
}
