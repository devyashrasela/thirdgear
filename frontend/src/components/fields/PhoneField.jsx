import { useEffect, useRef, useState } from 'react'

const TYPING_PAUSE_MS = 2000

// Ten digits of an Indian mobile. A pasted +91 or leading 0 is dropped, extra digits are refused.
function tenDigits(raw) {
  let digits = raw.replace(/\D/g, '')
  if (digits.length === 12 && digits.startsWith('91')) digits = digits.slice(2)
  if (digits.length === 11 && digits.startsWith('0')) digits = digits.slice(1)
  return digits.slice(0, 10)
}

function problemWith(digits) {
  if (!digits) return ''
  if (!/^[6-9]/.test(digits)) return 'Mobile numbers start with 6, 7, 8 or 9.'
  if (digits.length < 10) return `Enter all 10 digits (${digits.length} so far).`
  return ''
}

export function PhoneField({ label = 'Mobile number (10 digits)', value, onChange, required }) {
  const input = useRef(null)
  const [shownFor, setShownFor] = useState(null)
  const problem = problemWith(value)
  // Shown once typing pauses, or on leaving the field; hidden again as soon as the number changes.
  const error = shownFor === value ? problem : ''

  useEffect(() => {
    input.current.setCustomValidity(problem)
    const timer = setTimeout(() => setShownFor(value), TYPING_PAUSE_MS)
    return () => clearTimeout(timer)
  }, [value, problem])

  return (
    <label className="field">
      <span>{label}</span>
      <input
        ref={input}
        type="tel"
        inputMode="numeric"
        autoComplete="tel-national"
        required={required}
        value={value}
        onChange={(e) => onChange(tenDigits(e.target.value))}
        onBlur={() => setShownFor(value)}
        aria-invalid={Boolean(error)}
        placeholder="9820055443"
      />
      {error && <small className="form-error" role="alert">{error}</small>}
    </label>
  )
}
