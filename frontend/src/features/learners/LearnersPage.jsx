import { useState } from 'react'
import { useQuery } from '@tanstack/react-query'
import { Link, useNavigate } from 'react-router-dom'
import { apiRequest } from '../../api/client.js'
import { Button } from '../../components/Button.jsx'
import { Feedback, PageLoading } from '../../components/Feedback.jsx'
import { Panel } from '../../components/Panel.jsx'
import { SidePanel } from '../../components/SidePanel.jsx'
import { StatusBadge } from '../../components/StatusBadge.jsx'
import { useAuth } from '../auth/authContext.jsx'
import { IntakeForm } from '../enquiries/IntakeForm.jsx'
import { InstructorLearners } from './InstructorViews.jsx'

export default function LearnersPage() {
  const { user } = useAuth()
  return user?.role === 'instructor' ? <InstructorLearners /> : <OfficeLearners />
}

function OfficeLearners() {
  const { token } = useAuth()
  const navigate = useNavigate()
  const [search, setSearch] = useState('')
  const [addLearnerOpen, setAddLearnerOpen] = useState(false)

  const coursesQuery = useQuery({
    queryKey: ['courses'],
    queryFn: () => apiRequest('/courses', { token }),
    enabled: Boolean(token),
  })

  const learnersQuery = useQuery({
    queryKey: ['learners'],
    queryFn: () => apiRequest('/learners', { token }),
    enabled: Boolean(token),
  })

  if (learnersQuery.isPending) return <PageLoading />
  if (learnersQuery.isError) {
    return <Feedback title="Couldn’t load learners" description={learnersQuery.error.message} action="Try again" onAction={() => learnersQuery.refetch()} />
  }

  const allLearners = learnersQuery.data?.items ?? []
  const term = search.trim().toLowerCase()
  const visible = term
    ? allLearners.filter(
        (l) => l.name.toLowerCase().includes(term) || l.phone.toLowerCase().includes(term),
      )
    : allLearners

  return (
    <>
      <div className="page-heading">
        <div>
          <h1>Learners</h1>
          <p>Search learner profiles, pickup details, document checklists, and enrollments.</p>
        </div>
        <div className="dashboard-actions">
          <label className="search-field">
            <span className="skip-link">Search learners</span>
            <input
              type="search"
              value={search}
              onChange={(e) => setSearch(e.target.value)}
              placeholder="Filter by name or phone…"
            />
          </label>
          <Button variant="primary" onClick={() => setAddLearnerOpen(true)}>Add learner</Button>
        </div>
      </div>

      <Panel title="Learner directory" description={`${visible.length} learners shown`}>
        {visible.length === 0 ? (
          <Feedback title="No matching learners" description="Try clearing the filter or adding a new learner." />
        ) : (
          <table className="lesson-table">
            <thead>
              <tr>
                <th scope="col">Name</th>
                <th scope="col">Phone</th>
                <th scope="col">Pickup</th>
                <th scope="col">Driving licence</th>
              </tr>
            </thead>
            <tbody>
              {visible.map((item) => (
                <tr key={item.id}>
                  <td><Link className="lesson-link" to={`/app/learners/${item.id}`}>{item.name}</Link></td>
                  <td>{item.phone}</td>
                  <td>{item.pickup || '—'}</td>
                  <td>
                    <StatusBadge tone={item.licence_holder ? 'ok' : 'neutral'}>
                      {item.licence_holder ? 'Yes' : 'No'}
                    </StatusBadge>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </Panel>

      <SidePanel
        open={addLearnerOpen}
        title="Add learner"
        subtitle="Walk-ins and new learners. Saved as an enquiry too"
        closeLabel="Close add learner"
        onClose={() => setAddLearnerOpen(false)}
      >
        <IntakeForm
          courses={coursesQuery.data?.items ?? []}
          submitLabel="Create learner"
          onSaved={(saved) => navigate(`/app/learners/${saved.learner_id}`)}
        />
      </SidePanel>
    </>
  )
}
