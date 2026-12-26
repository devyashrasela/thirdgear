import { CalendarField } from '../../components/fields/CalendarField.jsx'
import { SearchSelect } from '../../components/fields/SearchSelect.jsx'
import { useEffect, useState } from 'react'
import { Button } from '../../components/Button.jsx'
import { Feedback, PageLoading } from '../../components/Feedback.jsx'
import { Panel } from '../../components/Panel.jsx'
import { SidePanel } from '../../components/SidePanel.jsx'
import { StatusBadge } from '../../components/StatusBadge.jsx'
import { useAction, useApi } from '../../components/useAction.jsx'
import { formatIstDate, formatIstDateTime, istDate } from '../../utils/format.js'
import { SlotPicker } from '../scheduling/SlotPicker.jsx'
import { STAGE } from './LicenceBadge.jsx'

const addDays = (day, days) => {
  const time = Date.parse(day)
  return Number.isNaN(time) ? undefined : new Date(time + days * 86400000).toISOString().slice(0, 10)
}

function Case({ item, unreachedPhone, run, busy }) {
  const [booking, setBooking] = useState(false)
  // The newest course whose test is still open on this licence.
  const enrollmentId = item.test_enrollment_id
  const { stage, eligible_on: eligible, expires_on: expires } = item.data
  const lapsed = expires < istDate()
  const expired = stage !== 'passed' && lapsed
  const early = eligible > istDate()
  const [currentTime, setCurrentTime] = useState(Date.now)
  const resultStatusAllowed = ['scheduled', 'complete'].includes(item.test_status)
  const testEnd = Date.parse(item.test_ends_at)
  const canRecordResult = resultStatusAllowed && testEnd <= currentTime

  useEffect(() => {
    if (!item.attempt_id || !resultStatusAllowed || !Number.isFinite(testEnd) || testEnd <= currentTime) return
    const timer = setTimeout(() => setCurrentTime(Date.now()), Math.min(Math.max(testEnd - Date.now(), 0), 2147483647))
    return () => clearTimeout(timer)
  }, [item.attempt_id, resultStatusAllowed, testEnd, currentTime])

  return (
    <article className="booking">
      <div className="booking-head">
        <div>
          <strong>{item.learner_name}</strong>
          <p>Test allowed from {formatIstDate(eligible)} · Licence expires {formatIstDate(expires)}</p>
          {unreachedPhone && <p>No reminder can reach them. Phone {unreachedPhone}.</p>}
          {item.practice_vehicle && <p>Practised in {item.practice_vehicle}</p>}
          {item.test_at && <p>Test on {formatIstDateTime(item.test_at)}</p>}
          {item.failed_attempts > 0 && <p>{item.failed_attempts} failed attempt(s)</p>}
        </div>
        <StatusBadge tone={expired ? 'warn' : stage === 'passed' ? 'ok' : 'neutral'}>{expired ? 'Expired' : STAGE[stage] ?? stage}</StatusBadge>
      </div>
      <div className="dashboard-actions booking-actions">
        {!lapsed && stage !== 'booked' && enrollmentId && (
          <Button variant="primary" onClick={() => setBooking(!booking)}>{stage === 'passed' ? 'Book test for the other vehicle' : 'Book driving test'}</Button>
        )}
        {!lapsed && ['learner_licence', 'failed'].includes(stage) && !enrollmentId && <p>Enrol the learner in a course before booking a test.</p>}
        {!expired && eligible > expires && <p>Update the licence dates before booking a test.</p>}
        {item.attempt_id && !canRecordResult && (
          <p>{resultStatusAllowed ? `Results can be recorded from ${formatIstDateTime(item.test_ends_at)}.` : 'Resolve the booking status before recording a result.'}</p>
        )}
        {item.attempt_id && canRecordResult && ['passed', 'failed'].map((result) => (
          <Button key={result} disabled={busy} onClick={() => window.confirm(`Mark the test as ${result}?`) && run({ path: `/attempts/${item.attempt_id}?result=${result}`, method: 'PATCH', done: 'Result recorded and the learner told.' })}>
            Mark {result}
          </Button>
        ))}
      </div>
      {booking && enrollmentId && !lapsed && stage !== 'booked' && (
        <>
          {early && <p className="booking-actions">Pick a date on or after {formatIstDate(eligible)}.</p>}
          <SlotPicker
            path={`/licences/${item.id}/slots?enrollment_id=${enrollmentId}`}
            minDate={eligible}
            maxDate={expires}
            busy={busy}
            action="Book test"
            onPick={(slot) => run({ path: `/licences/${item.id}/attempts`, body: { enrollment_id: enrollmentId, slot_id: slot.slot_id }, done: `Test booked for ${formatIstDateTime(slot.starts_at)}.`, then: () => setBooking(false) })}
          />
        </>
      )}
    </article>
  )
}

export default function LicencesPage() {
  const licences = useApi(['licences'], '/licences')
  // Loading this also queues any reminders now due.
  const expiring = useApi(['licences', 'expiring'], '/licences/expiring')
  const learners = useApi(['learners'], '/learners')
  const reviews = useApi(['reviews'], '/reviews')
  const action = useAction()
  const [learnerId, setLearnerId] = useState('')
  const [issued, setIssued] = useState(() => istDate())
  const [printed, setPrinted] = useState('')
  const [recordLicenceOpen, setRecordLicenceOpen] = useState(false)

  if (licences.isPending) return <PageLoading />
  if (licences.isError) return <Feedback title="Couldn’t load licences" action="Try again" onAction={() => licences.refetch()}>{licences.error.message}</Feedback>

  const items = [...licences.data.items].sort((a, b) => (a.data.expires_on ?? '').localeCompare(b.data.expires_on ?? ''))
  const unreached = new Map((expiring.data?.items ?? []).filter((e) => e.no_outreach).map((e) => [e.id, e.learner_phone]))
  // Tests open 30 days after issue, so a licence cannot expire before that.
  const earliestExpiry = addDays(issued, 30)
  const onFile = items.find((item) => item.learner_id === learnerId)?.data
  const failed = [learners, expiring, reviews].filter((query) => query.isError)

  function chooseLearner(id) {
    const dates = items.find((item) => item.learner_id === id)?.data
    setLearnerId(id)
    setIssued(dates?.issued_on ?? istDate())
    setPrinted(dates?.expires_on ?? '')
  }

  function changeIssued(value) {
    setIssued(value)
    // The printed date belongs to the old issue date once that changes.
    if (value !== issued) setPrinted('')
  }

  return (
    <>
      <div className="page-heading">
        <div>
          <h1>Licences and tests</h1>
          <p>Tests open 30 days after the learner&apos;s licence is issued. The default expiry is 6 months after issue.</p>
        </div>
        <Button variant="primary" onClick={() => setRecordLicenceOpen(true)}>Record a learner&apos;s licence</Button>
      </div>
      {!recordLicenceOpen && action.notices}
      {failed.length > 0 && (
        <Feedback title="Some details didn’t load" action="Try again" onAction={() => failed.forEach((query) => query.refetch())}>
          Learners, phone warnings or reviews may be missing. {failed[0].error.message}
        </Feedback>
      )}
      <SidePanel
        open={recordLicenceOpen}
        title="Record a learner's licence"
        subtitle="Enter the issue date and any printed expiry date"
        closeLabel="Close licence form"
        onClose={() => setRecordLicenceOpen(false)}
      >
        {action.notices}
        <form
          className="stack-form"
          onSubmit={(e) => {
            e.preventDefault()
            action.run({
              path: '/licences',
              body: { learner_id: learnerId, issued_on: issued, expires_on: printed || null },
              done: 'Licence dates saved.',
              then: () => {
                setLearnerId('')
                setIssued(istDate())
                setPrinted('')
              },
            })
          }}
        >
          <SearchSelect label="Learner" required value={learnerId} onChange={chooseLearner}>
            <option value="">Choose…</option>
            {(learners.data?.items ?? []).map((l) => <option key={l.id} value={l.id}>{l.name} ({l.phone})</option>)}
          </SearchSelect>
          {onFile && <p>Dates already on file: issued {formatIstDate(onFile.issued_on)}, expires {formatIstDate(onFile.expires_on)}. Saving replaces them.</p>}
          <CalendarField label="Issued on" required max={istDate()} value={issued} onChange={changeIssued} />
          <CalendarField label="Printed expiry date (optional)" min={earliestExpiry} value={printed} onChange={setPrinted} />
          <Button type="submit" variant="primary" disabled={action.busy}>Save</Button>
        </form>
      </SidePanel>

      <div className="management-grid">
        <div className="column">

          <Panel title="Learner reviews" description="From learners after their course">
            {(reviews.data?.items ?? []).map((r) => (
              <div className="booking" key={r.id}><strong>{r.learner_name} · {r.data.rating}/5</strong><p>{r.data.comment}</p></div>
            ))}
            {reviews.data?.items.length === 0 && <Feedback title="No reviews yet" />}
          </Panel>
        </div>
        <Panel title="Pipeline" description={`${items.length} licences, soonest expiry first`}>
          {items.length === 0 ? <Feedback title="No licences recorded" /> : items.map((item) => (
            <Case key={item.id} item={item} unreachedPhone={unreached.get(item.id)} run={action.run} busy={action.busy} />
          ))}
        </Panel>
      </div>
    </>
  )
}
