import { useState } from 'react'
import { Button } from '../../components/Button.jsx'
import { Feedback, PageLoading } from '../../components/Feedback.jsx'
import { Panel } from '../../components/Panel.jsx'
import { StatusBadge } from '../../components/StatusBadge.jsx'
import { useAction, useApi } from '../../components/useAction.jsx'
import { formatIstDate, formatIstDateTime, istDate } from '../../utils/format.js'
import { SlotPicker } from '../scheduling/SlotPicker.jsx'

const STAGE = { learner_licence: "Learner's licence", booked: 'Test booked', passed: 'Passed', failed: 'Failed — retest needed' }

function Case({ item, enrollments, run, busy }) {
  const [booking, setBooking] = useState(false)
  const course = enrollments.filter((e) => e.learner_id === item.learner_id).at(-1)
  const { stage, eligible_on: eligible, expires_on: expires } = item.data
  const expired = stage !== 'passed' && expires < istDate()
  const early = eligible > istDate()

  return (
    <article className="booking">
      <div className="booking-head">
        <div>
          <strong>{item.learner_name}</strong>
          <p>Test allowed from {formatIstDate(eligible)} · Licence expires {formatIstDate(expires)}</p>
          {item.practice_vehicle && <p>Practised in {item.practice_vehicle}</p>}
          {item.test_at && <p>Test on {formatIstDateTime(item.test_at)}</p>}
          {item.failed_attempts > 0 && <p>{item.failed_attempts} failed attempt(s)</p>}
        </div>
        <StatusBadge tone={expired ? 'warn' : stage === 'passed' ? 'ok' : 'neutral'}>{expired ? 'Expired' : STAGE[stage] ?? stage}</StatusBadge>
      </div>
      <div className="dashboard-actions booking-actions">
        {!expired && ['learner_licence', 'failed'].includes(stage) && (
          course
            ? <Button variant="primary" onClick={() => setBooking(!booking)}>Book driving test</Button>
            : <p>Enrol the learner in a course before booking a test.</p>
        )}
        {item.attempt_id && ['passed', 'failed'].map((result) => (
          <Button key={result} disabled={busy} onClick={() => window.confirm(`Mark the test as ${result}?`) && run({ path: `/attempts/${item.attempt_id}?result=${result}`, method: 'PATCH', done: 'Result recorded and the learner told.' })}>
            Mark {result}
          </Button>
        ))}
      </div>
      {booking && course && (
        <>
          {early && <p className="booking-actions">Pick a date on or after {formatIstDate(eligible)}.</p>}
          <SlotPicker
            path={`/licences/${item.id}/slots?enrollment_id=${course.id}`}
            busy={busy}
            action="Book test"
            onPick={(slot) => run({ path: `/licences/${item.id}/attempts`, body: { enrollment_id: course.id, slot_id: slot.slot_id }, done: `Test booked for ${formatIstDateTime(slot.starts_at)}.`, then: () => setBooking(false) })}
          />
        </>
      )}
    </article>
  )
}

export default function LicencesPage() {
  const licences = useApi(['licences'], '/licences')
  const learners = useApi(['learners'], '/learners')
  const enrollments = useApi(['enrollments'], '/enrollments')
  const reviews = useApi(['reviews'], '/reviews')
  const action = useAction()
  const [learnerId, setLearnerId] = useState('')
  const [issued, setIssued] = useState(() => istDate())

  if (licences.isPending) return <PageLoading />
  if (licences.isError) return <Feedback title="Couldn’t load licences" action="Try again" onAction={() => licences.refetch()}>{licences.error.message}</Feedback>

  const items = [...licences.data.items].sort((a, b) => a.data.expires_on.localeCompare(b.data.expires_on))

  return (
    <>
      <div className="page-heading">
        <div>
          <h1>Licences and tests</h1>
          <p>Tests open 30 days after the learner&apos;s licence is issued. The licence lasts 6 months.</p>
        </div>
      </div>
      {action.notices}
      <div className="management-grid">
        <div className="column">
          <Panel title="Record a learner's licence">
            <form
              className="stack-form"
              onSubmit={(e) => {
                e.preventDefault()
                action.run({ path: '/licences', body: { learner_id: learnerId, issued_on: issued }, done: 'Licence dates saved.' })
              }}
            >
              <label className="field">
                <span>Learner</span>
                <select required value={learnerId} onChange={(e) => setLearnerId(e.target.value)}>
                  <option value="">Choose…</option>
                  {(learners.data?.items ?? []).map((l) => <option key={l.id} value={l.id}>{l.name} ({l.phone})</option>)}
                </select>
              </label>
              <label className="field"><span>Issued on</span><input type="date" required max={istDate()} value={issued} onChange={(e) => setIssued(e.target.value)} /></label>
              <Button type="submit" variant="primary" disabled={action.busy}>Save</Button>
            </form>
          </Panel>
          <Panel title="Learner reviews" description="From learners after their course">
            {(reviews.data?.items ?? []).map((r) => (
              <div className="booking" key={r.id}><strong>{r.learner_name} · {r.data.rating}/5</strong><p>{r.data.comment}</p></div>
            ))}
            {reviews.data?.items.length === 0 && <Feedback title="No reviews yet" />}
          </Panel>
        </div>
        <Panel title="Pipeline" description={`${items.length} licences, soonest expiry first`}>
          {items.length === 0 ? <Feedback title="No licences recorded" /> : items.map((item) => (
            <Case key={item.id} item={item} enrollments={enrollments.data?.items ?? []} run={action.run} busy={action.busy} />
          ))}
        </Panel>
      </div>
    </>
  )
}
