import { useState } from 'react'
import { Feedback, PageLoading } from '../../components/Feedback.jsx'
import { Panel } from '../../components/Panel.jsx'
import { useAction, useApi } from '../../components/useAction.jsx'
import { Button } from '../../components/Button.jsx'
import { formatInr, formatIstDateTime, istDate } from '../../utils/format.js'
import { useAuth } from '../auth/authContext.jsx'
import { BookingCard } from './BookingCard.jsx'
import { SlotPicker } from './SlotPicker.jsx'

const dayOf = (iso) => new Date(iso).toLocaleDateString('en-CA', { timeZone: 'Asia/Kolkata' })

function History({ learnerId }) {
  const progress = useApi(['progress', learnerId], `/learners/${learnerId}/progress`)
  const notes = (progress.data?.items ?? []).slice(0, 3)
  if (!notes.length) return <p>No earlier lesson notes.</p>
  return notes.map((lesson) => (
    <p key={lesson.id}>
      {formatIstDateTime(lesson.starts_at)} · {lesson.instructor_name}: {lesson.feedback?.skill} {lesson.feedback?.level}/5 — {lesson.feedback?.notes}
    </p>
  ))
}

function PreviousNotes({ learnerId }) {
  const [open, setOpen] = useState(false)
  return (
    <>
      <button type="button" className="lesson-link" onClick={() => setOpen(!open)}>{open ? 'Hide earlier notes' : 'Earlier notes'}</button>
      {open && <History learnerId={learnerId} />}
    </>
  )
}

function NewBooking({ run, busy }) {
  const enrollments = useApi(['enrollments'], '/enrollments')
  const [enrollmentId, setEnrollmentId] = useState('')
  const [pickup, setPickup] = useState(false)
  const chosen = enrollments.data?.items.find((e) => e.id === enrollmentId)
  const extra = chosen && chosen.remaining <= 0
  const price = chosen?.extra_lesson_paise

  return (
    <Panel title="Book a lesson" description="Pick the learner, then a free time">
      <div className="stack-form">
        <label className="field">
          <span>Learner and course</span>
          <select value={enrollmentId} onChange={(e) => setEnrollmentId(e.target.value)}>
            <option value="">Choose…</option>
            {(enrollments.data?.items ?? []).map((e) => (
              <option key={e.id} value={e.id}>{e.name} · {e.course} ({e.remaining} left)</option>
            ))}
          </select>
        </label>
        <label className="checkbox-field">
          <input type="checkbox" checked={pickup} onChange={(e) => setPickup(e.target.checked)} />
          <span>Pick the learner up</span>
        </label>
        {extra && <p className="form-error">All course lessons are used. This booking adds {formatInr(price)} to the bill.</p>}
      </div>
      {enrollmentId && (
        <SlotPicker
          path={`/availability?enrollment_id=${enrollmentId}`}
          busy={busy}
          action={extra ? `Book for ${formatInr(price)}` : 'Book'}
          onPick={(slot) => {
            if (extra && !window.confirm(`Add ${formatInr(price)} to the bill for this extra lesson?`)) return
            run({
              path: '/bookings',
              body: { enrollment_id: enrollmentId, slot_id: slot.slot_id, pickup_requested: pickup, accept_extra_paise: extra ? price : 0 },
              done: `Booked ${formatIstDateTime(slot.starts_at)}.`,
            })
          }}
        />
      )}
    </Panel>
  )
}

function Absence({ run, busy }) {
  const instructors = useApi(['instructors'], '/instructors')
  const [id, setId] = useState('')
  const [day, setDay] = useState(() => istDate())
  return (
    <Panel title="Instructor absent" description="Flags their lessons for reassignment">
      <form
        className="stack-form"
        onSubmit={(e) => {
          e.preventDefault()
          run({ path: `/instructors/${id}/absences?date=${day}`, done: 'Absence recorded and learners notified.' })
        }}
      >
        <label className="field">
          <span>Instructor</span>
          <select required value={id} onChange={(e) => setId(e.target.value)}>
            <option value="">Choose…</option>
            {(instructors.data?.items ?? []).map((i) => <option key={i.id} value={i.id}>{i.name}</option>)}
          </select>
        </label>
        <label className="field">
          <span>Date</span>
          <input type="date" required value={day} onChange={(e) => setDay(e.target.value)} />
        </label>
        <Button type="submit" disabled={busy}>Record absence</Button>
      </form>
    </Panel>
  )
}

export default function SchedulePage() {
  const { user } = useAuth()
  const office = ['owner', 'receptionist'].includes(user.role)
  const [day, setDay] = useState(() => istDate())
  const schedule = useApi(['schedule'], '/schedule')
  const incidents = useApi(['incidents'], '/incidents')
  const action = useAction()

  if (schedule.isPending) return <PageLoading />
  if (schedule.isError) return <Feedback title="Couldn’t load the schedule" action="Try again" onAction={() => schedule.refetch()}>{schedule.error.message}</Feedback>

  const all = schedule.data.items
  const stranded = all.filter((b) => b.status === 'needs_reassignment')
  const shown = all.filter((b) => dayOf(b.starts_at) === day && b.status !== 'needs_reassignment')
  const changes = (incidents.data?.items ?? []).flatMap((i) => i.data.changes ?? [])
  const changeFor = (booking) => changes.find((c) => c.booking_id === booking.id && c.to_vehicle)

  const card = (booking) => (
    <BookingCard key={booking.id} booking={booking} role={user.role} run={action.run} busy={action.busy}>
      {changeFor(booking) && <p>Car changed from {changeFor(booking).from_vehicle} after a breakdown.</p>}
      <PreviousNotes learnerId={booking.learner_id} />
    </BookingCard>
  )

  return (
    <>
      <div className="page-heading">
        <div>
          <h1>{office ? 'Schedule' : 'My lessons'}</h1>
          <p>Lessons, trials and tests in India Standard Time.</p>
        </div>
        <label className="field">
          <span>Day</span>
          <input type="date" value={day} onChange={(e) => setDay(e.target.value)} />
        </label>
      </div>
      {action.notices}
      {stranded.length > 0 && (
        <Panel title="Needs reassignment" description={`${stranded.length} lessons have no car or instructor`}>
          {stranded.map(card)}
        </Panel>
      )}
      <div className={office ? 'management-grid' : ''}>
        {office && (
          <div className="column">
            <NewBooking run={action.run} busy={action.busy} />
            <Absence run={action.run} busy={action.busy} />
          </div>
        )}
        <Panel title="Day sheet" description={`${shown.length} bookings`}>
          {shown.length ? shown.map(card) : <Feedback title="Nothing booked on this day" />}
        </Panel>
      </div>
    </>
  )
}
