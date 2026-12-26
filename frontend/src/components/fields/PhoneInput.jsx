import { useEffect, useId, useRef, useState } from 'react'
import './fields.css'

const PAUSE_MS = 2000

// Turns typed or pasted text into the digits after +91, or explains why it cannot be used.
function readMobile(text) {
  const compact = text.replace(/[\s().-]/g, '')
  if (!/^\+?\d*$/.test(compact)) return { refused: 'Use digits only.' }
  let digits = compact
  if (compact.startsWith('+')) {
    if (!compact.startsWith('+91')) return { refused: 'Only Indian (+91) numbers can be used.' }
    digits = compact.slice(3)
  } else if (compact.length === 12 && compact.startsWith('91')) {
    digits = compact.slice(2)
  } else if (compact.length === 11 && compact.startsWith('0')) {
    digits = compact.slice(1)
  }
  if (digits.length > 10) return { refused: 'A mobile number has only 10 digits.' }
  return { digits }
}

function problemWith(digits, required) {
  if (!digits) return required ? 'Enter a 10-digit mobile number.' : ''
  if (!/^[6-9]/.test(digits)) return 'Mobile numbers start with 6, 7, 8 or 9.'
  if (digits.length < 10) return `Enter all 10 digits (${digits.length} so far).`
  return ''
}

// `value` is the 10 digits without +91. The field blocks form submission until they are valid.
export function PhoneInput({ label = 'Mobile number', value, onChange, required }) {
  const id = useId()
  const input = useRef(null)
  const [checked, setChecked] = useState(null)
  const [notice, setNotice] = useState('')
  const problem = problemWith(value, required)
  // Shown after a pause, on leaving the field or on submit, and hidden as soon as the number changes.
  const error = checked === value ? problem : ''

  useEffect(() => {
    input.current.setCustomValidity(problem)
  }, [problem])

  // Depends on the number alone, so a refused paste never cancels a pending check.
  useEffect(() => {
    if (!value) return undefined
    const timer = setTimeout(() => setChecked(value), PAUSE_MS)
    return () => clearTimeout(timer)
  }, [value])

  function accept(text) {
    const { digits, refused } = readMobile(text)
    setNotice(refused ?? '')
    if (!refused) onChange(digits)
  }

  function paste(event) {
    event.preventDefault()
    const { selectionStart, selectionEnd } = event.currentTarget
    accept(value.slice(0, selectionStart) + event.clipboardData.getData('text').trim() + value.slice(selectionEnd))
  }

  function invalid(event) {
    event.preventDefault()
    setChecked(value)
    // Take focus only when nothing earlier in the form also needs attention.
    if (event.target.form?.querySelector('input:invalid, textarea:invalid') === event.target) event.target.focus()
  }

  const described = [`${id}-prefix`, error && `${id}-error`, notice && `${id}-notice`].filter(Boolean).join(' ')

  return (
    <div className="field phone-input">
      <label htmlFor={id}>{label}</label>
      <div className="phone-input-group" data-invalid={Boolean(error)}>
        <span id={`${id}-prefix`} className="phone-prefix">+91</span>
        <input
          ref={input}
          id={id}
          type="tel"
          inputMode="numeric"
          autoComplete="tel-national"
          aria-required={required}
          aria-invalid={Boolean(error)}
          aria-describedby={described}
          value={value}
          onChange={(e) => accept(e.target.value)}
          onPaste={paste}
          onBlur={() => value && setChecked(value)}
          onInvalid={invalid}
          placeholder="9820055443"
        />
      </div>
      {error && <p id={`${id}-error`} className="phone-error" role="alert">{error}</p>}
      {notice && <p id={`${id}-notice`} className="phone-notice" role="status">{notice}</p>}
    </div>
  )
}
