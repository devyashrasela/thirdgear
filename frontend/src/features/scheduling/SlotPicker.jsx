import { CalendarField } from '../../components/fields/CalendarField.jsx'
import { useState } from 'react'
import { useApi } from '../../components/useAction.jsx'
import { formatIstTime, istDate } from '../../utils/format.js'

// Free times for one day. `path` is any availability endpoint; the date is appended.
export function SlotPicker({ path, onPick, busy = false, action = 'Book' }) {
  const [day, setDay] = useState(() => istDate(1))
  // Untouched, the server applies the learner's saved choice and says which it used.
  const [womanChoice, setWomanChoice] = useState(null)
  const preference = womanChoice === null ? '' : `&preference=${womanChoice ? 'female' : 'any'}`
  const url = `${path}${path.includes('?') ? '&' : '?'}date=${day}${preference}`
  const slots = useApi(['slots', url], url, Boolean(day))
  const womanOnly = womanChoice ?? slots.data?.woman_only ?? false

  return (
    <div className="stack-form">
      <CalendarField label="Date" min={istDate()} value={day} onChange={setDay} />
      <label className="checkbox-field">
        <input type="checkbox" checked={womanOnly} onChange={(e) => setWomanChoice(e.target.checked)} />
        <span>Woman instructor only</span>
      </label>
      {slots.data?.practice_vehicle && <p>Practice car: {slots.data.practice_vehicle}</p>}
      {slots.isFetching && <p role="status">Looking for free times…</p>}
      {slots.isError && <p className="form-error" role="alert">{slots.error.message}</p>}
      {slots.data && slots.data.slots.length === 0 && <p>Nothing free on this day. Try another date.</p>}
      <div className="slot-grid">
        {(slots.data?.slots ?? []).map((slot) => (
          <button key={slot.slot_id} type="button" className="slot" disabled={busy} onClick={() => onPick(slot)}>
            <strong>{formatIstTime(slot.starts_at)}</strong>
            <small>{slot.instructor_name} · {slot.vehicle_label}</small>
            {slot.usual_instructor && <small>Your usual instructor</small>}
            <span>{action}</span>
          </button>
        ))}
      </div>
    </div>
  )
}
