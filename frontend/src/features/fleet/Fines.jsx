import { useState } from 'react'
import { Button } from '../../components/Button.jsx'
import { Feedback } from '../../components/Feedback.jsx'
import { Panel } from '../../components/Panel.jsx'
import { StatusBadge } from '../../components/StatusBadge.jsx'
import { CalendarField } from '../../components/fields/CalendarField.jsx'
import { SearchSelect } from '../../components/fields/SearchSelect.jsx'
import { useApi } from '../../components/useAction.jsx'
import { formatInr, formatIstDateTime, istClock, istDate } from '../../utils/format.js'

const STATUS = { unassigned: 'Unassigned', confirmed: 'Confirmed', disputed: 'Disputed', resolved: 'Resolved' }

// Driver values are "learner:<id>" or "instructor:<id>".
function FineReview({ fine, learners, instructors, run, busy, onSaved }) {
  const lesson = fine.booking
  const current = fine.learner_id
    ? `learner:${fine.learner_id}`
    : fine.instructor_id ? `instructor:${fine.instructor_id}` : ''
  // Never pre-filled from the lesson: a booked learner is not assumed to have driven.
  const [driver, setDriver] = useState(current)
  const [note, setNote] = useState(fine.data.review_note ?? '')

  function save(status) {
    const [kind, id] = driver.split(':')
    const onLesson = lesson && lesson[`${kind}_id`] === id
    run({
      path: `/fines/${fine.id}`,
      method: 'PATCH',
      body: {
        status,
        note: note.trim() || null,
        ...(status !== 'unassigned' && (id
          ? { [`confirmed_${kind}_id`]: id, confirmed_booking_id: onLesson ? lesson.id : null }
          : { confirmed_learner_id: null, confirmed_instructor_id: null })),
      },
      done: `Fine marked ${STATUS[status].toLowerCase()}.`,
      then: onSaved,
    })
  }

  return (
    <div className="stack-form">
      <SearchSelect label="Driver" value={driver} onChange={setDriver}>
        <option value="">Not chosen</option>
        {learners.map((l) => <option key={l.id} value={`learner:${l.id}`}>{`${l.name} (learner)`}</option>)}
        {instructors.map((i) => <option key={i.id} value={`instructor:${i.id}`}>{`${i.name} (instructor)`}</option>)}
      </SearchSelect>
      <label className="field"><span>Reviewer note</span><input maxLength={250} value={note} onChange={(e) => setNote(e.target.value)} /></label>
      <div className="dashboard-actions">
        <Button variant="primary" onClick={() => save('confirmed')} disabled={busy || !driver}>Confirm driver</Button>
        <Button onClick={() => save('disputed')} disabled={busy}>Mark disputed</Button>
        <Button onClick={() => save('resolved')} disabled={busy}>Mark resolved</Button>
        {fine.data.status !== 'unassigned' && <Button onClick={() => save('unassigned')} disabled={busy}>Unassign</Button>}
      </div>
    </div>
  )
}

export function Fines({ id, run, busy }) {
  const fines = useApi(['fines', id], `/vehicles/${id}/fines`)
  const [note, setNote] = useState('')
  const [amount, setAmount] = useState('')
  const [offenceDate, setOffenceDate] = useState('')
  const [offenceTime, setOffenceTime] = useState('')
  const [reviewing, setReviewing] = useState('')
  const learners = useApi(['learners'], '/learners', Boolean(reviewing))
  const instructors = useApi(['instructors'], '/instructors', Boolean(reviewing))
  const people = [learners, instructors]

  return (
    <Panel title="Traffic fines" description="Matched to the lesson at that time, confirmed by a person">
      <form
        className="stack-form"
        onSubmit={(e) => {
          e.preventDefault()
          run({
            path: `/vehicles/${id}/fines`,
            body: { note, amount_paise: Math.round(Number(amount) * 100), occurred_at: `${offenceDate}T${offenceTime}:00+05:30` },
            done: 'Fine recorded.',
            then: () => { setNote(''); setAmount(''); setOffenceDate(''); setOffenceTime('') },
          })
        }}
      >
        <label className="field"><span>Offence</span><input required maxLength={250} pattern=".*\S.*" value={note} onChange={(e) => setNote(e.target.value)} /></label>
        <label className="field"><span>Amount (INR)</span><input required type="number" min="0.01" max="1000000" step="0.01" value={amount} onChange={(e) => setAmount(e.target.value)} /></label>
        <CalendarField label="Date of offence" required max={istDate()} value={offenceDate} onChange={setOffenceDate} />
        <label className="field"><span>Time of offence (IST)</span><input required type="time" max={offenceDate === istDate() ? istClock() : undefined} value={offenceTime} onChange={(e) => setOffenceTime(e.target.value)} /></label>
        <Button type="submit" variant="primary" disabled={busy}>Trace fine</Button>
      </form>
      {fines.isPending && <Feedback title="Loading fines…" busy />}
      {fines.isError && <Feedback title="Couldn’t load fines" action="Try again" onAction={() => fines.refetch()}>{fines.error.message}</Feedback>}
      {fines.data?.items.length === 0 && <p className="attention-action">No fines recorded.</p>}
      {(fines.data?.items ?? []).map((f) => (
        <div className="booking" key={f.id}>
          <p>{f.data.note} · <strong>{formatInr(f.data.amount_paise)}</strong>{f.data.occurred_at && ` · ${formatIstDateTime(f.data.occurred_at)}`}</p>
          <p><StatusBadge tone={['confirmed', 'resolved'].includes(f.data.status) ? 'ok' : 'warn'}>{STATUS[f.data.status] ?? f.data.status}</StatusBadge></p>
          {f.driver_name ? (
            <p>Driver: {f.driver_name}</p>
          ) : f.booking ? (
            <p>Likely driver: {f.booking.learner_name} with {f.booking.instructor_name}</p>
          ) : (
            <p>No lesson was in this car at that time. Choose the driver yourself.</p>
          )}
          {f.data.review_note && <p>Note: {f.data.review_note}</p>}
          {reviewing !== f.id ? (
            <Button onClick={() => setReviewing(f.id)}>Review</Button>
          ) : people.some((q) => q.isError) ? (
            <Feedback title="Couldn’t load drivers" action="Try again" onAction={() => people.forEach((q) => q.refetch())} />
          ) : people.some((q) => q.isPending) ? (
            <Feedback title="Loading drivers…" busy />
          ) : (
            <FineReview fine={f} learners={learners.data.items} instructors={instructors.data.items} run={run} busy={busy} onSaved={() => setReviewing('')} />
          )}
        </div>
      ))}
    </Panel>
  )
}
