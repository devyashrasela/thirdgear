import { useQuery } from '@tanstack/react-query'
import { Navigate, useNavigate, useParams } from 'react-router-dom'
import { apiRequest } from '../../api/client.js'
import { Feedback, PageLoading } from '../../components/Feedback.jsx'
import { Panel } from '../../components/Panel.jsx'
import { StatusBadge } from '../../components/StatusBadge.jsx'
import { formatIstDateTime } from '../../utils/format.js'
import { SearchSelect } from '../../components/fields/SearchSelect.jsx'
import { useAuth } from '../auth/authContext.jsx'

export default function FamilyProgressPage() {
  const { learnerId } = useParams()
  const { token, user } = useAuth()
  const navigate = useNavigate()
  const isParent = user?.role === 'parent'

  const childrenQuery = useQuery({
    queryKey: ['family', 'children'],
    queryFn: () => apiRequest('/me/children', { token }),
    enabled: Boolean(token) && isParent,
  })

  if (isParent) {
    if (childrenQuery.isPending) return <PageLoading />
    if (childrenQuery.isError) {
      return <Feedback title="Couldn’t load your children" description={childrenQuery.error.message} action="Retry" onAction={() => childrenQuery.refetch()} />
    }
    const children = childrenQuery.data.items
    if (!children.length) return <Feedback title="No learner linked" description="Ask reception to link your child to this account." />
    // Covers a child unlinked since sign-in, and an account that had none.
    if (!children.some((child) => child.id === learnerId)) return <Navigate to={`/family/${children[0].id}`} replace />
  }

  const children = childrenQuery.data?.items ?? []

  return (
    <>
      <div className="page-heading">
        <div>
          <h1>{children.find((child) => child.id === learnerId)?.name ?? 'Learner'} progress</h1>
          <p>Completed lessons, instructor skill ratings, and road-signs practice scores.</p>
        </div>
        {children.length > 1 && (
          <SearchSelect label="Child" value={learnerId} onChange={(id) => navigate(`/family/${id}`)}>
            {children.map((child) => <option key={child.id} value={child.id}>{child.name}</option>)}
          </SearchSelect>
        )}
      </div>
      <ProgressPanels learnerId={learnerId} />
    </>
  )
}

export function ProgressPanels({ learnerId }) {
  const { token } = useAuth()

  const progressQuery = useQuery({
    queryKey: ['family', 'progress', learnerId],
    queryFn: () => apiRequest(`/learners/${learnerId}/progress`, { token }),
    enabled: Boolean(token && learnerId),
  })

  if (progressQuery.isPending) return <PageLoading />
  if (progressQuery.isError) {
    return (
      <Feedback
        title="Access denied or unavailable"
        description={progressQuery.error.message}
        action="Retry"
        onAction={() => progressQuery.refetch()}
      />
    )
  }

  const lessons = progressQuery.data?.items ?? []
  const practice = progressQuery.data?.practice ?? []

  return (
    <div className="management-grid">
      <Panel title="Road-signs practice" description={`${practice.length} quiz attempts`}>
        {practice.length === 0 ? (
          <Feedback title="No practice quizzes yet" />
        ) : (
          <table className="lesson-table">
            <thead><tr><th scope="col">Date</th><th scope="col">Score</th><th scope="col">Readiness</th></tr></thead>
            <tbody>
              {practice.map((attempt) => (
                <tr key={attempt.id}>
                  <td><time>{formatIstDateTime(attempt.created_at)}</time></td>
                  <td>{attempt.data?.score} / {attempt.data?.total}</td>
                  <td>
                    <StatusBadge tone={attempt.data?.ready ? 'ok' : 'warn'}>
                      {attempt.data?.ready ? 'Ready' : 'Needs practice'}
                    </StatusBadge>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </Panel>

      <Panel title="Completed lessons" description={`${lessons.length} lessons`}>
        {lessons.length === 0 ? (
          <Feedback title="No completed lessons yet" />
        ) : (
          <table className="lesson-table">
            <thead><tr><th scope="col">Date</th><th scope="col">Skill</th><th scope="col">Rating</th><th scope="col">Notes</th></tr></thead>
            <tbody>
              {lessons.map((lesson) => (
                <tr key={lesson.id}>
                  <td><time>{formatIstDateTime(lesson.starts_at)}</time></td>
                  <td>{lesson.feedback?.skill || 'Driving lesson'}</td>
                  <td>{lesson.feedback?.level ? `${lesson.feedback.level}/5` : '—'}</td>
                  <td>{lesson.feedback?.notes || '—'}</td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </Panel>
    </div>
  )
}
