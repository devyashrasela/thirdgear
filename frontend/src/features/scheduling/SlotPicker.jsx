import { CalendarField } from '../../components/fields/CalendarField.jsx'
import { SearchSelect } from '../../components/fields/SearchSelect.jsx'
import { useState } from 'react'
import { useApi } from '../../components/useAction.jsx'
import { formatIstTime, istDate } from '../../utils/format.js'
import { clock, minutesOf } from './calendar.js'

// Free times for one day. `path` is any availability endpoint; the date is appended.
// `start` opens it at a day, time and instructor; `instructors` lets the desk choose one.
<<<<<<< Updated upstream
// `minDate` and `maxDate` narrow the calendar, as for a driving test within a licence.
export function SlotPicker({ path, onPick, busy = false, action = 'Book', start = {}, instructors, minDate, maxDate }) {
  const [chosen, setDay] = useState(() => (start.day && start.day >= istDate() ? start.day : istDate(1)))
=======
export function SlotPicker({ path, onPick, busy = false, action = 'Book', start = {}, instructors, minDate, maxDate }) {
  const today = istDate()
  const firstDay = minDate && minDate > today ? minDate : today
  const defaultDay = minDate || maxDate ? firstDay : istDate(1)
  const [selectedDay, setDay] = useState(start.day)
  const day = selectedDay && selectedDay >= firstDay && (!maxDate || selectedDay <= maxDate) ? selectedDay : defaultDay
  const hasDates = !maxDate || firstDay <= maxDate
>>>>>>> Stashed changes
  const [from, setFrom] = useState(start.time ?? '')
  const [instructorId, setInstructorId] = useState(start.instructorId ?? '')
  // Untouched, the server applies the learner's saved choice and says which it used.
  const [womanChoice, setWomanChoice] = useState(null)
  const first = minDate && minDate > istDate() ? minDate : istDate()
  const closed = Boolean(maxDate && maxDate < first)
  // The limits can arrive after the picker opens, so the day is held inside them here.
  const day = chosen && chosen < first ? first : maxDate && chosen > maxDate ? maxDate : chosen
  const query = new URLSearchParams({ date: day })
  if (womanChoice !== null) query.set('preference', womanChoice ? 'female' : 'any')
  if (instructorId) query.set('instructor_id', instructorId)
  const url = `${path}${path.includes('?') ? '&' : '?'}${query}`
<<<<<<< Updated upstream
  const slots = useApi(['slots', url], url, Boolean(day) && !closed)
=======
  const slots = useApi(['slots', url], url, hasDates)
>>>>>>> Stashed changes
  const womanOnly = womanChoice ?? slots.data?.woman_only ?? false
  const free = (slots.data?.slots ?? []).filter((slot) => !from || clock(minutesOf(slot.starts_at)) >= from)

  if (!hasDates) return <p>No test dates are available within this licence’s dates.</p>

  return (
    <div className="stack-form">
<<<<<<< Updated upstream
      {closed && <p className="form-error" role="alert">No dates are left in the allowed window.</p>}
      <CalendarField label="Date" min={first} max={maxDate} value={day} onChange={setDay} />
=======
      <CalendarField label="Date" min={firstDay} max={maxDate} value={day} onChange={setDay} />
>>>>>>> Stashed changes
      {instructors && (
        <SearchSelect label="Instructor" placeholder="Anyone free" value={instructorId} onChange={setInstructorId}>
          <option value="">Anyone free</option>
          {instructors.map((i) => <option key={i.id} value={i.id}>{i.name}</option>)}
        </SearchSelect>
      )}
      <label className="checkbox-field">
        <input type="checkbox" checked={womanOnly} onChange={(e) => setWomanChoice(e.target.checked)} />
        <span>Woman instructor only</span>
      </label>
      {from && <button type="button" className="lesson-link" onClick={() => setFrom('')}>Showing times from {from}. Show the whole day</button>}
      {slots.data?.practice_vehicle && <p>Practice car: {slots.data.practice_vehicle}</p>}
      {slots.isFetching && <p role="status">Looking for free times…</p>}
      {slots.isError && <p className="form-error" role="alert">{slots.error.message}</p>}
      {slots.data && free.length === 0 && <p>Nothing free {from ? `from ${from}` : 'on this day'}. Try another date{instructors ? ' or instructor' : ''}.{slots.data.practice_vehicle && ` Only times when ${slots.data.practice_vehicle} is free are shown.`}</p>}
      <div className="slot-grid">
        {free.map((slot) => (
          <button key={slot.slot_id} type="button" className="slot" disabled={busy} onClick={() => onPick(slot)}>
            <strong>{formatIstTime(slot.starts_at)}</strong>
            <small>{slot.instructor_name} · {slot.vehicle_label}</small>
            {slot.usual_instructor && <small>Usual instructor</small>}
            <span>{action}</span>
          </button>
        ))}
      </div>
    </div>
  )
}
