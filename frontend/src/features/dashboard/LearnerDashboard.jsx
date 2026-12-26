import { Button } from '../../components/Button.jsx'
import { Feedback, PageLoading } from '../../components/Feedback.jsx'
import { Panel } from '../../components/Panel.jsx'
import { useAction, useApi } from '../../components/useAction.jsx'
import { formatInr, formatIstDate, formatIstDateTime } from '../../utils/format.js'
import { LicenceAlert } from '../licences/LicenceAlert.jsx'
import { LicenceBadge, STAGE } from '../licences/LicenceBadge.jsx'
import { BookingCard, isActive } from '../scheduling/BookingCard.jsx'
import '../enrollment/enrollment.css'

export default function LearnerDashboard() {
  const enrollments = useApi(['me', 'enrollments'], '/me/enrollments')
  const schedule = useApi(['schedule'], '/schedule')
  const billing = useApi(['me', 'billing'], '/me/billing')
  const attempts = useApi(['me', 'quiz-attempts'], '/me/quiz-attempts')
  const licence = useApi(['me', 'licence'], '/me/licence')
  const action = useAction()
  const queries = [enrollments, schedule, billing, attempts, licence]

  if (queries.some((q) => q.isPending)) return <PageLoading />
  const failed = queries.find((q) => q.isError)
  if (failed) return <Feedback title="Couldn’t load your dashboard" action="Try again" onAction={() => queries.forEach((q) => q.refetch())}>{failed.error.message}</Feedback>

  const upcoming = schedule.data.items.filter(isActive).sort((a, b) => a.starts_at.localeCompare(b.starts_at))
  const left = enrollments.data.items.reduce((sum, c) => sum + c.credit_summary.total - c.credit_summary.consumed, 0)
  const due = billing.data.due_paise
  const lastScore = attempts.data.items[0]?.data
  const card = licence.data.items[0]?.data
  const unsigned = enrollments.data.items.find((c) => !c.signed_at)

  return (
    <>
      <div className="page-heading">
        <div>
          <h1>Dashboard</h1>
          <p>Your lessons, balance and test at a glance.</p>
        </div>
        <Button variant="primary" to="/me/lessons?book=1">Book a lesson</Button>
      </div>

      {action.notices}
      <LicenceAlert licence={licence.data.items[0]} />
      {unsigned && (
        <Panel className="sign-reminder" title="Sign your enrolment form" description={`${unsigned.course} course`} actions={<Button variant="primary" to={`/me/forms/${unsigned.id}`}>Sign now</Button>} />
      )}

      <section className="stats" aria-label="Your summary">
        <div className="stat"><h2>Lessons to go</h2><strong>{left}</strong><p>{enrollments.data.items.map((c) => c.course).join(', ') || 'No course yet'}</p></div>
        <div className="stat"><h2>Upcoming</h2><strong>{upcoming.length}</strong><p>{upcoming[0] ? `Next: ${formatIstDateTime(upcoming[0].starts_at)}` : 'Nothing booked'}</p></div>
        <div className="stat"><h2>Balance due</h2><strong>{formatInr(Math.max(due, 0))}</strong><p>{due < 0 ? `${formatInr(-due)} credit` : due === 0 ? 'Settled' : 'Outstanding'}</p></div>
        <div className="stat"><h2>Last practice test</h2><strong>{lastScore ? `${lastScore.score}/${lastScore.total}` : '—'}</strong><p>{lastScore ? (lastScore.ready ? 'Ready' : 'Needs practice') : 'Not attempted'}</p></div>
      </section>

      <Panel title="Upcoming lessons" actions={<Button variant="secondary" to="/me/lessons">All lessons</Button>}>
        {upcoming.length === 0 ? (
          <Feedback title="Nothing booked">Pick a free time under My lessons.</Feedback>
        ) : (
          upcoming.slice(0, 3).map((b) => (
            <BookingCard key={b.id} booking={b} role="learner" run={action.run} busy={action.busy} />
          ))
        )}
      </Panel>

      <Panel title="My licence" actions={<Button variant="secondary" to="/me/practice">Practice and test</Button>}>
        {card ? (
          <div className="booking">
            <p>Test allowed from <strong>{formatIstDate(card.eligible_on)}</strong> · Licence expires <strong>{formatIstDate(card.expires_on)}</strong></p>
            <p>Stage: {STAGE[card.stage] ?? card.stage} <LicenceBadge licence={licence.data.items[0]} /></p>
          </div>
        ) : (
          <Feedback title="No learner's licence on file yet" />
        )}
      </Panel>
    </>
  )
}
