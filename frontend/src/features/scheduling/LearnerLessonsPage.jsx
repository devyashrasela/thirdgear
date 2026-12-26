import { useState } from 'react'
import { Feedback, PageLoading } from '../../components/Feedback.jsx'
import { Panel } from '../../components/Panel.jsx'
import { useAction, useApi } from '../../components/useAction.jsx'
import { formatInr, formatIstDateTime } from '../../utils/format.js'
import { BookingCard, isActive } from './BookingCard.jsx'
import { SlotPicker } from './SlotPicker.jsx'

export default function LearnerLessonsPage() {
  const enrollments = useApi(['me', 'enrollments'], '/me/enrollments')
  const schedule = useApi(['schedule'], '/schedule')
  const notices = useApi(['notifications'], '/notifications')
  const action = useAction()
  const [chosen, setChosen] = useState('')
  const [pickup, setPickup] = useState(false)

  if (schedule.isPending || enrollments.isPending) return <PageLoading />
  if (schedule.isError) return <Feedback title="Couldn’t load your lessons" action="Try again" onAction={() => schedule.refetch()}>{schedule.error.message}</Feedback>

  const courses = enrollments.data?.items ?? []
  const current = courses.find((c) => c.id === chosen) ?? courses.find((c) => c.remaining > 0) ?? courses.at(-1)
  const upcoming = schedule.data.items.filter(isActive)
  const past = schedule.data.items.filter((b) => !isActive(b)).reverse()
  const messages = [...(notices.data?.items ?? [])].reverse().slice(0, 5)
  const card = (booking) => <BookingCard key={booking.id} booking={booking} role="learner" run={action.run} busy={action.busy} />

  return (
    <>
      <div className="page-heading">
        <div>
          <h1>My lessons</h1>
          <p>Book, move or cancel. Changes are free until 3 hours before.</p>
        </div>
      </div>
      {action.notices}

      <section className="stats" aria-label="Course countdown">
        {courses.map((c) => (
          <div className="stat" key={c.id}>
            <h2>{c.course}</h2>
            <strong>{c.credit_summary.total - c.credit_summary.consumed} to go</strong>
            <p>{c.credit_summary.consumed} of {c.credits} done · {c.credit_summary.reserved} booked</p>
          </div>
        ))}
      </section>

      {messages.length > 0 && (
        <Panel title="Messages" description="Reminders and changes">
          {messages.map((n) => <div className="booking" key={n.id}><p>{n.message}</p><small>{formatIstDateTime(n.created_at)}</small></div>)}
        </Panel>
      )}

      <div className="management-grid">
        <Panel title="Book a lesson" description="Only free times are shown">
          {!current ? (
            <Feedback title="No course yet">Ask reception to enrol you.</Feedback>
          ) : current.remaining <= 0 ? (
            <Feedback title="All lessons booked">Reception can add an extra lesson for {formatInr(current.extra_lesson_paise)}.</Feedback>
          ) : (
            <>
              <div className="stack-form">
                <label className="field">
                  <span>Course</span>
                  <select value={current.id} onChange={(e) => setChosen(e.target.value)}>
                    {courses.map((c) => <option key={c.id} value={c.id}>{c.course} ({c.remaining} left)</option>)}
                  </select>
                </label>
                <label className="checkbox-field">
                  <input type="checkbox" checked={pickup} onChange={(e) => setPickup(e.target.checked)} />
                  <span>Pick me up</span>
                </label>
              </div>
              <SlotPicker
                path={`/availability?enrollment_id=${current.id}`}
                busy={action.busy}
                onPick={(slot) => action.run({
                  path: '/bookings',
                  body: { enrollment_id: current.id, slot_id: slot.slot_id, pickup_requested: pickup },
                  done: `Booked ${formatIstDateTime(slot.starts_at)}.`,
                })}
              />
            </>
          )}
        </Panel>
        <div className="column">
          <Panel title="Upcoming" description={`${upcoming.length} booked`}>
            {upcoming.length ? upcoming.map(card) : <Feedback title="Nothing booked yet" />}
          </Panel>
          <Panel title="Past lessons and notes" description={`${past.length} records`}>
            {past.length ? past.slice(0, 30).map(card) : <Feedback title="No past lessons" />}
          </Panel>
        </div>
      </div>
    </>
  )
}
