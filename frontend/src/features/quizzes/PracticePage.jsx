import { SearchSelect } from '../../components/fields/SearchSelect.jsx'
import { LicenceAlert } from '../licences/LicenceAlert.jsx'
import { LicenceBadge, STAGE } from '../licences/LicenceBadge.jsx'
import { useState } from 'react'
import { Button } from '../../components/Button.jsx'
import { Feedback, PageLoading } from '../../components/Feedback.jsx'
import { Panel } from '../../components/Panel.jsx'
import { StatusBadge } from '../../components/StatusBadge.jsx'
import { useAction, useApi } from '../../components/useAction.jsx'
import { formatIstDate, formatIstDateTime } from '../../utils/format.js'
import { TimedTest } from './TimedTest.jsx'

export default function PracticePage() {
  const quiz = useApi(['quiz'], '/quizzes/current')
  const attempts = useApi(['me', 'quiz-attempts'], '/me/quiz-attempts')
  const licence = useApi(['me', 'licence'], '/me/licence')
  const courses = useApi(['courses'], '/courses')
  const action = useAction()
  const [testing, setTesting] = useState(false)
  const [result, setResult] = useState(null)
  const [rating, setRating] = useState('5')
  const [comment, setComment] = useState('')

  if (quiz.isPending) return <PageLoading />
  if (quiz.isError) return <Feedback title="Couldn’t load the practice test" action="Try again" onAction={() => quiz.refetch()}>{quiz.error.message}</Feedback>

  const questions = quiz.data.questions
  const card = licence.data?.items[0]?.data

  return (
    <>
      <div className="page-heading">
        <div>
          <h1>Practice and test</h1>
          <p>Road signs practice, your licence dates and your test.</p>
        </div>
        {!testing && (
          <Button variant="primary" onClick={() => { setResult(null); setTesting(true) }}>Attempt test</Button>
        )}
      </div>
      {action.notices}
      <LicenceAlert licence={licence.data?.items?.[0]} />
      {result && !testing && (
        <p className="form-success" role="status">You scored {result.score} of {result.total}. {result.ready ? 'Ready.' : 'Practise a bit more.'}</p>
      )}

      <Panel title="My licence">
        {licence.isError ? (
          <Feedback title="Couldn’t load your licence" action="Try again" onAction={() => licence.refetch()}>{licence.error.message}</Feedback>
        ) : licence.isPending ? (
          <p role="status">Loading your licence…</p>
        ) : card ? (
          <div className="booking">
            <p>Test allowed from <strong>{formatIstDate(card.eligible_on)}</strong> · Licence expires <strong>{formatIstDate(card.expires_on)}</strong></p>
            <p>Stage: {STAGE[card.stage] ?? card.stage} <LicenceBadge licence={licence.data.items[0]} /></p>
          </div>
        ) : (
          <Feedback title="No learner's licence on file yet" />
        )}
      </Panel>

      {card?.stage === 'passed' && (
        <Panel title="You passed. How was it?" description="Leave a review and see what to learn next">
          <form
            className="stack-form"
            onSubmit={(e) => {
              e.preventDefault()
              action.run({ path: '/me/reviews', body: { rating: Number(rating), comment }, done: 'Thank you for the review.', then: () => setComment('') })
            }}
          >
            <SearchSelect label="Rating" value={rating} onChange={setRating}>{[5, 4, 3, 2, 1].map((n) => <option key={n}>{n}</option>)}</SearchSelect>
            <label className="field"><span>Comment</span><textarea rows={2} maxLength={1000} value={comment} onChange={(e) => setComment(e.target.value)} /></label>
            <Button type="submit" variant="primary" disabled={action.busy}>Send review</Button>
            <p>Next courses: {(courses.data?.items ?? []).map((c) => c.name).join(', ')}. Ask reception to enrol you.</p>
          </form>
        </Panel>
      )}

      {testing ? (
        <TimedTest
          questions={questions}
          busy={action.busy}
          onCancel={() => setTesting(false)}
          onSubmit={(answers) =>
            action.run({ path: '/quizzes/road-signs/attempts', body: answers, then: (row) => { setResult(row.data); setTesting(false) } })
          }
        />
      ) : (
        <Panel title="History" description="Your earlier scores">
          {attempts.isError ? (
            <Feedback title="Couldn’t load your history" action="Try again" onAction={() => attempts.refetch()}>{attempts.error.message}</Feedback>
          ) : attempts.data?.items.length === 0 ? (
            <Feedback title="No attempts yet">Press Attempt test to try the road signs test.</Feedback>
          ) : (
            <table className="lesson-table">
              <thead>
                <tr><th scope="col">Date</th><th scope="col">Score</th><th scope="col">Result</th></tr>
              </thead>
              <tbody>
                {(attempts.data?.items ?? []).map((a) => (
                  <tr key={a.id}>
                    <td>{formatIstDateTime(a.created_at)}</td>
                    <td>{a.data.score} of {a.data.total}</td>
                    <td><StatusBadge tone={a.data.ready ? 'ok' : 'warn'}>{a.data.ready ? 'Ready' : 'Needs practice'}</StatusBadge></td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
        </Panel>
      )}
    </>
  )
}
