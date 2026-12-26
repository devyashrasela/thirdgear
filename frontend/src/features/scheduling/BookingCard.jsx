import { SearchSelect } from '../../components/fields/SearchSelect.jsx'
import { useState } from 'react'
import { Button } from '../../components/Button.jsx'
import { StatusBadge } from '../../components/StatusBadge.jsx'
import { useApi } from '../../components/useAction.jsx'
import { formatIstDateTime } from '../../utils/format.js'
import { SlotPicker } from './SlotPicker.jsx'
import { dayOf } from './calendar.js'

export const isActive = (booking) => ['scheduled', 'in_progress', 'needs_reassignment'].includes(booking.status)
const KIND = { lesson: 'Lesson', extra: 'Extra lesson', trial: 'Trial lesson', test: 'Driving test' }
const LABEL = { in_progress: 'In progress', needs_reassignment: 'Needs reassignment', late_cancelled: 'Cancelled late (counted)' }

function LessonNotes({ booking, run, busy }) {
  const [skill, setSkill] = useState('Clutch control')
  const [level, setLevel] = useState('3')
  const [notes, setNotes] = useState('')
  return (
    <form
      className="stack-form"
      onSubmit={(e) => {
        e.preventDefault()
        run({ path: `/bookings/${booking.id}/complete`, body: { skill, level: Number(level), notes }, done: 'Lesson notes saved.' })
      }}
    >
      <label className="field">
        <span>Skill practised</span>
        <input required value={skill} onChange={(e) => setSkill(e.target.value)} />
      </label>
      <SearchSelect label="Rating (1 to 5)" value={level} onChange={setLevel}>
        {[1, 2, 3, 4, 5].map((n) => <option key={n}>{n}</option>)}
      </SearchSelect>
      <label className="field">
        <span>Note for the next instructor and family</span>
        <textarea required maxLength={250} rows={2} value={notes} onChange={(e) => setNotes(e.target.value)} />
      </label>
      <Button type="submit" variant="primary" disabled={busy}>Save and complete</Button>
    </form>
  )
}

export function BookingCard({ booking, role, run, busy, instructors, children }) {
  const [open, setOpen] = useState('')
  const office = ['owner', 'receptionist'].includes(role)
  const started = new Date(booking.starts_at) <= new Date()
  // Learners cannot touch a test, or move a lesson inside three hours.
  const canCancel = isActive(booking) && (office || (role === 'learner' && booking.kind !== 'test' && !started))
  const canMove = isActive(booking) && (office || (role === 'learner' && booking.kind !== 'test' && booking.credit_cost === 0))
  const canComplete = booking.status === 'scheduled' && started && booking.kind !== 'test' && role !== 'learner'
  const toggle = (name) => setOpen(open === name ? '' : name)
  // A driving test can only move within the dates on the learner's licence.
  const licences = useApi(['licences'], '/licences', booking.kind === 'test' && open === 'move')
  const testWindow = booking.kind === 'test' ? licences.data?.items.find((item) => item.learner_id === booking.learner_id)?.data : undefined

  function cancel() {
    const warning = booking.credit_cost
      ? 'It is less than 3 hours away, so this lesson still counts against the course. Cancel it?'
      : booking.kind === 'extra'
        ? 'Cancel this extra lesson? The charge stands only if it is less than 3 hours away.'
        : 'Cancel this booking? No lesson is deducted.'
    if (window.confirm(`${formatIstDateTime(booking.starts_at)}\n\n${warning}`)) {
      run({ path: `/bookings/${booking.id}/cancel`, body: { expected_version: booking.version, accepted_credit_cost: booking.credit_cost }, done: 'Booking cancelled. Everyone involved who has a login has been notified.' })
    }
  }

  return (
    <article className="booking">
      <div className="booking-head">
        <div>
          <strong>{formatIstDateTime(booking.starts_at)}</strong>
          <p>
            {role !== 'learner' && `${booking.learner_name} · `}
            {KIND[booking.kind] ?? booking.kind} · {booking.instructor_name} · {booking.vehicle_label}
            {booking.pickup_requested && ' · Pickup'}
          </p>
          {booking.pickup_address !== undefined && (
            <p>
              Pick up at {booking.pickup_address || 'an address not yet recorded'} · <a href={`tel:${booking.learner_phone}`}>{booking.learner_phone}</a>
            </p>
          )}
          {booking.feedback?.notes && <p>{booking.feedback.skill} {booking.feedback.level}/5 — {booking.feedback.notes}</p>}
          {children}
        </div>
        <StatusBadge tone={['scheduled', 'complete'].includes(booking.status) ? 'ok' : 'warn'}>
          {LABEL[booking.status] ?? booking.status}
        </StatusBadge>
      </div>
      {(canMove || canCancel || canComplete) && (
        <div className="dashboard-actions booking-actions">
          {canComplete && <Button variant="primary" onClick={() => toggle('notes')}>Add lesson notes</Button>}
          {canMove && <Button onClick={() => toggle('move')}>{booking.status === 'needs_reassignment' ? 'Reassign' : 'Move'}</Button>}
          {canCancel && <Button onClick={cancel} disabled={busy}>Cancel</Button>}
        </div>
      )}
      {role === 'learner' && isActive(booking) && booking.kind !== 'test' && booking.credit_cost > 0 && (
        <p className="booking-actions">Less than 3 hours to go. Call reception to change the time.</p>
      )}
      {open === 'notes' && canComplete && <LessonNotes booking={booking} run={run} busy={busy} />}
      {open === 'move' && canMove && (
        <SlotPicker
          path={`/bookings/${booking.id}/slots`}
          busy={busy}
          action="Move here"
          start={{ day: dayOf(booking.starts_at) }}
          instructors={instructors}
          minDate={testWindow?.eligible_on}
          maxDate={testWindow?.expires_on}
          onPick={(slot) =>
            run({
              path: `/bookings/${booking.id}/${office && booking.status === 'needs_reassignment' ? 'reassign' : 'reschedule'}`,
              body: { expected_version: booking.version, slot_id: slot.slot_id },
              done: 'Booking moved. Everyone involved who has a login has been notified.',
              then: () => setOpen(''),
            })
          }
        />
      )}
    </article>
  )
}
