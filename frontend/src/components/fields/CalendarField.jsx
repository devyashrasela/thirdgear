import { useRef, useState } from 'react'
import { CalendarDays, ChevronLeft, ChevronRight } from 'lucide-react'
import { formatIstDate, istDate } from '../../utils/format.js'
import { FieldPopover } from './FieldPopover.jsx'

const headingFormat = new Intl.DateTimeFormat('en-IN', { month: 'long', timeZone: 'UTC' })
const weekdays = ['Mo', 'Tu', 'We', 'Th', 'Fr', 'Sa', 'Su']
const asIso = (date) => date.toISOString().slice(0, 10)
const parse = (value) => new Date(`${value}T00:00:00Z`)
const dateAt = (year, month, day = 1) => new Date(Date.UTC(year, month, day))
const monthAt = (date) => dateAt(date.getUTCFullYear(), date.getUTCMonth())

export function CalendarField({ label, value, onChange, required, min, max }) {
  const today = istDate()
  const first = useRef(null)
  const referenceDate = value || (min && today < min ? min : max && today > max ? max : today)
  const [month, setMonth] = useState(() => monthAt(parse(referenceDate)))
  const year = month.getUTCFullYear()
  const monthIndex = month.getUTCMonth()
  const dayOffset = (month.getUTCDay() + 6) % 7
  const days = dateAt(year, monthIndex + 1, 0).getUTCDate()
  const canChoose = (iso) => (!min || iso >= min) && (!max || iso <= max)

  function moveMonth(step) {
    setMonth(dateAt(year, monthIndex + step))
  }

  function moveFocus(event, day) {
    const offsets = { ArrowLeft: -1, ArrowRight: 1, ArrowUp: -7, ArrowDown: 7 }
    if (!(event.key in offsets)) return
    event.preventDefault()
    const date = dateAt(year, monthIndex, day + offsets[event.key])
    if (!canChoose(asIso(date))) return
    setMonth(monthAt(date))
    requestAnimationFrame(() => {
      const panel = first.current?.closest('[popover]')
      panel?.querySelector(`[data-day="${asIso(date)}"]`)?.focus()
    })
  }

  return (
    <FieldPopover
      label={label}
      valueLabel={value ? formatIstDate(value) : 'Choose date'}
      icon={CalendarDays}
      required={required || Boolean(value && !canChoose(value))}
      invalidMessage={!value ? 'Choose a date.' : !canChoose(value) ? 'Choose a date within the allowed range.' : ''}
      onOpen={() => setMonth(monthAt(parse(referenceDate)))}
      initialFocus={first}
      panelClass="calendar-panel"
    >
      {({ close }) => <>
        <div className="calendar-heading">
          <button ref={first} type="button" className="picker-icon" aria-label="Previous month" onClick={() => moveMonth(-1)}><ChevronLeft size={17} /></button>
          <span aria-live="polite">{headingFormat.format(month)}</span>
          <input
            className="calendar-year"
            type="text"
            inputMode="numeric"
            aria-label="Calendar year"
            maxLength={4}
            key={year}
            defaultValue={year}
            onBlur={(event) => {
              const next = Number(event.target.value)
              if (next >= 1900 && next <= 9999) setMonth(dateAt(next, monthIndex))
              else event.target.value = year
            }}
            onKeyDown={(event) => {
              if (event.key === 'Enter') {
                event.preventDefault()
                event.currentTarget.blur()
              }
            }}
          />
          <button type="button" className="picker-icon" aria-label="Next month" onClick={() => moveMonth(1)}><ChevronRight size={17} /></button>
        </div>
        <div className="calendar-grid">
          {weekdays.map((day) => <span key={day} className="calendar-weekday" aria-hidden="true">{day}</span>)}
          {Array.from({ length: dayOffset }, (_, index) => <span key={`empty-${index}`} />)}
          {Array.from({ length: days }, (_, index) => {
            const day = index + 1
            const iso = asIso(dateAt(year, monthIndex, day))
            return <button
              key={iso}
              type="button"
              data-day={iso}
              aria-label={formatIstDate(iso)}
              aria-current={iso === today ? 'date' : undefined}
              aria-pressed={iso === value}
              disabled={!canChoose(iso)}
              onKeyDown={(event) => moveFocus(event, day)}
              onClick={() => { onChange(iso); close() }}
            >{day}</button>
          })}
        </div>
        <div className="calendar-footer">
          {!required && value && <button type="button" onClick={() => { onChange(''); close() }}>Clear</button>}
          <button type="button" disabled={!canChoose(today)} onClick={() => { onChange(today); close() }}>Today</button>
        </div>
      </>}
    </FieldPopover>
  )
}
