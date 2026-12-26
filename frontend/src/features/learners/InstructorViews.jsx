// Read-only learner lookup for instructors. The API sends them no contact, document or money fields.
import { useState } from 'react'
import { useQuery } from '@tanstack/react-query'
import { Link } from 'react-router-dom'
import { apiRequest } from '../../api/client.js'
import { Button } from '../../components/Button.jsx'
import { Feedback, PageLoading } from '../../components/Feedback.jsx'
import { Panel } from '../../components/Panel.jsx'
import { useAuth } from '../auth/authContext.jsx'
import { ProgressPanels } from '../family/FamilyProgressPage.jsx'

export function InstructorLearners() {
  const { token } = useAuth()
  const [search, setSearch] = useState('')
  const learnersQuery = useQuery({
    queryKey: ['learners'],
    queryFn: () => apiRequest('/learners', { token }),
    enabled: Boolean(token),
  })

  if (learnersQuery.isPending) return <PageLoading />
  if (learnersQuery.isError) {
    return <Feedback title="Couldn’t load learners" description={learnersQuery.error.message} action="Try again" onAction={() => learnersQuery.refetch()} />
  }

  const term = search.trim().toLowerCase()
  const visible = (learnersQuery.data?.items ?? []).filter((l) => l.name.toLowerCase().includes(term))

  return (
    <>
      <div className="page-heading">
        <div>
          <h1>Learners</h1>
          <p>Look up a learner’s progress before a lesson.</p>
        </div>
        <label className="search-field">
          <span className="skip-link">Search learners</span>
          <input type="search" value={search} onChange={(e) => setSearch(e.target.value)} placeholder="Filter by name…" />
        </label>
      </div>

      <Panel title="Learner directory" description={`${visible.length} learners shown`}>
        {visible.length === 0 ? (
          <Feedback title="No matching learners" />
        ) : (
          <table className="lesson-table">
            <thead><tr><th scope="col">Name</th></tr></thead>
            <tbody>
              {visible.map((item) => (
                <tr key={item.id}>
                  <td><Link className="lesson-link" to={`/app/learners/${item.id}`}>{item.name}</Link></td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </Panel>
    </>
  )
}

export function InstructorLearnerProfile({ learnerId }) {
  const { token } = useAuth()
  const learnerQuery = useQuery({
    queryKey: ['learners', learnerId],
    queryFn: () => apiRequest(`/learners/${learnerId}`, { token }),
    enabled: Boolean(token && learnerId),
  })

  if (learnerQuery.isPending) return <PageLoading />
  if (learnerQuery.isError) {
    return <Feedback title="Couldn’t load learner" description={learnerQuery.error.message} action="Back to learners" to="/app/learners" />
  }

  const { name, courses } = learnerQuery.data

  return (
    <>
      <div className="page-heading">
        <div>
          <h1>{name}</h1>
          {courses.length === 0
            ? <p>Not enrolled in a course yet.</p>
            : courses.map((c) => <p key={c.id}>{c.course}: {c.completed} of {c.lessons} lessons completed</p>)}
        </div>
        <Button to="/app/learners">All learners</Button>
      </div>
      <ProgressPanels learnerId={learnerId} />
    </>
  )
}
