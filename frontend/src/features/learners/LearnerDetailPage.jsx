import { useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useParams } from 'react-router-dom'
import { apiRequest } from '../../api/client.js'
import { Button } from '../../components/Button.jsx'
import { Feedback, PageLoading } from '../../components/Feedback.jsx'
import { Panel } from '../../components/Panel.jsx'
import { StatusBadge } from '../../components/StatusBadge.jsx'
import { formatIstDateTime } from '../../utils/format.js'
import { useAuth } from '../auth/authContext.jsx'
import { DocumentFiles } from '../documents/DocumentFiles.jsx'
import { EnrolAndLogin } from './EnrolAndLogin.jsx'
import { InstructorLearnerProfile } from './InstructorViews.jsx'

const DOCUMENT_KINDS = ['identity', 'address', 'photo']

export default function LearnerDetailPage() {
  const { learnerId } = useParams()
  const { user } = useAuth()
  return user?.role === 'instructor'
    ? <InstructorLearnerProfile learnerId={learnerId} />
    : <OfficeLearnerProfile />
}

function OfficeLearnerProfile() {
  const { learnerId } = useParams()
  const { token } = useAuth()
  const queryClient = useQueryClient()
  const [pickup, setPickup] = useState(null)
  const [parentName, setParentName] = useState('')
  const [parentEmail, setParentEmail] = useState('')
  const [parentPassword, setParentPassword] = useState('')
  const [statusMessage, setStatusMessage] = useState('')
  const [errorMessage, setErrorMessage] = useState('')

  const learnerQuery = useQuery({
    queryKey: ['learners', learnerId],
    queryFn: () => apiRequest(`/learners/${learnerId}`, { token }),
    enabled: Boolean(token && learnerId),
  })

  const enrollmentsQuery = useQuery({
    queryKey: ['enrollments'],
    queryFn: () => apiRequest('/enrollments', { token }),
    enabled: Boolean(token),
  })

  const updateMutation = useMutation({
    mutationFn: (payload) =>
      apiRequest(`/learners/${learnerId}`, { method: 'PATCH', token, body: payload }),
    onSuccess: () => {
      setErrorMessage('')
      setStatusMessage('Learner profile updated.')
      queryClient.invalidateQueries({ queryKey: ['learners'] })
    },
    onError: (err) => setErrorMessage(err.message || 'Update failed.'),
  })

  const docMutation = useMutation({
    mutationFn: (kind) =>
      apiRequest(`/learners/${learnerId}/documents/${kind}`, { method: 'PUT', token }),
    onSuccess: () => {
      setErrorMessage('')
      setStatusMessage('Document checklist updated.')
      queryClient.invalidateQueries({ queryKey: ['learners'] })
    },
    onError: (err) => setErrorMessage(err.message || 'Document update failed.'),
  })

  const parentMutation = useMutation({
    mutationFn: (payload) =>
      apiRequest(`/learners/${learnerId}/parents`, { method: 'POST', token, body: payload }),
    onSuccess: () => {
      setParentName('')
      setParentEmail('')
      setParentPassword('')
      setErrorMessage('')
      setStatusMessage('Parent progress access granted.')
    },
    onError: (err) => setErrorMessage(err.message || 'Could not grant parent access.'),
  })

  if (learnerQuery.isPending) return <PageLoading />
  if (learnerQuery.isError) {
    return <Feedback title="Couldn’t load learner" description={learnerQuery.error.message} action="Back to learners" to="/app/learners" />
  }

  const learner = learnerQuery.data
  const learnerEnrollments = (enrollmentsQuery.data?.items ?? []).filter(
    (e) => e.learner_id === learnerId,
  )

  return (
    <>
      <div className="page-heading">
        <div>
          <h1>{learner.name}</h1>
          <p>{learner.phone} · Pickup: {learner.pickup || 'Not set'}</p>
        </div>
        <div className="dashboard-actions">
          <Button variant="secondary" to={`/app/billing?learnerId=${learner.id}`}>
            Billing & invoices
          </Button>
          <Button to={`/family/${learner.id}`}>Lesson notes</Button>
          <Button to="/app/learners">All learners</Button>
        </div>
      </div>

      {errorMessage && <p className="form-error" role="alert">{errorMessage}</p>}
      {statusMessage && <p className="form-success" role="status">{statusMessage}</p>}

      <div className="management-grid">
        <Panel title="Profile & pickup" description="Update pickup area or licence status">
          <form
            className="stack-form"
            onSubmit={(e) => {
              e.preventDefault()
              updateMutation.mutate({ pickup: (pickup ?? learner.pickup).trim() })
            }}
          >
            <label className="field">
              <span>Pickup area</span>
              <input
                value={pickup ?? learner.pickup}
                onChange={(e) => setPickup(e.target.value)}
                placeholder="Kothrud, Pune"
              />
            </label>
            <div className="dashboard-actions">
              <Button type="submit" variant="primary" disabled={updateMutation.isPending}>
                Save pickup
              </Button>
              <Button
                variant="secondary"
                onClick={() => updateMutation.mutate({ licence_holder: !learner.licence_holder })}
                disabled={updateMutation.isPending}
              >
                {learner.licence_holder ? 'Remove driving licence' : 'Mark as driving licence holder'}
              </Button>
            </div>
          </form>
        </Panel>

        <Panel title="Document checklist" description="Record verified physical/digital documents">
          <div className="checklist">
            {DOCUMENT_KINDS.map((kind) => {
              const checkedAt = learner.documents?.[kind]
              return (
                <div className="attention-row" key={kind}>
                  <div>
                    <strong style={{ textTransform: 'capitalize' }}>{kind}</strong>
                    <p>{checkedAt ? `Verified ${formatIstDateTime(checkedAt)}` : 'Pending verification'}</p>
                  </div>
                  <Button
                    variant={checkedAt ? 'secondary' : 'primary'}
                    onClick={() => docMutation.mutate(kind)}
                    disabled={docMutation.isPending}
                  >
                    {checkedAt ? 'Re-verify' : 'Verify'}
                  </Button>
                </div>
              )
            })}
          </div>
        </Panel>

        <Panel title="Enrollments & credits" description={`${learnerEnrollments.length} active or past enrollments`}>
          {learnerEnrollments.length === 0 ? (
            <Feedback title="No enrollments yet" description="Convert an enquiry to create an enrollment." />
          ) : (
            <table className="lesson-table">
              <thead>
                <tr>
                  <th scope="col">Course</th>
                  <th scope="col">Total</th>
                  <th scope="col">Reserved</th>
                  <th scope="col">Consumed</th>
                  <th scope="col">Remaining</th>
                </tr>
              </thead>
              <tbody>
                {learnerEnrollments.map((en) => {
                  const summary = en.credit_summary ?? {
                    total: en.credits,
                    reserved: 0,
                    consumed: 0,
                    remaining_unreserved: en.remaining,
                  }
                  return (
                    <tr key={en.id}>
                      <td>
                        <strong>{en.course}</strong>
                        <small>{en.signed_at ? `Acknowledged ${formatIstDateTime(en.signed_at)}` : 'Awaiting acknowledgement'}</small>
                      </td>
                      <td>{summary.total}</td>
                      <td>{summary.reserved}</td>
                      <td>{summary.consumed}</td>
                      <td><StatusBadge tone="ok">{summary.remaining_unreserved}</StatusBadge></td>
                    </tr>
                  )
                })}
              </tbody>
            </table>
          )}
        </Panel>

        <DocumentFiles base={`/learners/${learnerId}`} />

        <EnrolAndLogin learnerId={learnerId} />

        <Panel title="Parent progress access" description="Grant read-only progress access to a parent">
          <form
            className="stack-form"
            onSubmit={(e) => {
              e.preventDefault()
              parentMutation.mutate({
                name: parentName.trim(),
                email: parentEmail.trim(),
                password: parentPassword,
              })
            }}
          >
            <label className="field">
              <span>Parent name</span>
              <input required value={parentName} onChange={(e) => setParentName(e.target.value)} placeholder="Meera Kulkarni" />
            </label>
            <label className="field">
              <span>Parent email</span>
              <input required type="email" value={parentEmail} onChange={(e) => setParentEmail(e.target.value)} placeholder="parent@firstgear.in" />
            </label>
            <label className="field">
              <span>Temporary password</span>
              <input required type="password" minLength={10} value={parentPassword} onChange={(e) => setParentPassword(e.target.value)} />
            </label>
            <Button type="submit" variant="secondary" disabled={parentMutation.isPending}>
              {parentMutation.isPending ? 'Granting…' : 'Grant parent access'}
            </Button>
          </form>
        </Panel>
      </div>
    </>
  )
}
