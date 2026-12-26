import { useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Link, useParams } from 'react-router-dom'
import { apiRequest } from '../../api/client.js'
import { Button } from '../../components/Button.jsx'
import { Feedback, PageLoading } from '../../components/Feedback.jsx'
import { SearchSelect } from '../../components/fields/SearchSelect.jsx'
import { Panel } from '../../components/Panel.jsx'
import { StatusBadge } from '../../components/StatusBadge.jsx'
import { formatIstDate, formatIstDateTime } from '../../utils/format.js'
import { useAuth } from '../auth/authContext.jsx'
import { DocumentFiles } from '../documents/DocumentFiles.jsx'
import { SigningLink } from '../enrollment/SigningLink.jsx'
import { LicenceBadge, STAGE } from '../licences/LicenceBadge.jsx'
import { LessonPreferences } from '../scheduling/LessonPreferences.jsx'
import { EnrolAndLogin } from './EnrolAndLogin.jsx'
import { InstructorLearnerProfile } from './InstructorViews.jsx'
import { Toast } from '../../components/Toast.jsx'

const DOCUMENT_KINDS = ['identity', 'address', 'photo']

export default function LearnerDetailPage() {
  const { learnerId } = useParams()
  const { user } = useAuth()
  return user?.role === 'instructor'
    ? <InstructorLearnerProfile learnerId={learnerId} />
    : <OfficeLearnerProfile key={learnerId} />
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

  const licencesQuery = useQuery({
    queryKey: ['licences'],
    queryFn: () => apiRequest('/licences', { token }),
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
      queryClient.invalidateQueries({ queryKey: ['learners', learnerId, 'parents'] })
    },
    onError: (err) => setErrorMessage(err.message || 'Could not grant parent access.'),
  })

  const parentsQuery = useQuery({
    queryKey: ['learners', learnerId, 'parents'],
    queryFn: () => apiRequest(`/learners/${learnerId}/parents`, { token }),
    enabled: Boolean(token && learnerId),
  })

  const linkMutation = useMutation({
    mutationFn: ({ userId, method }) =>
      apiRequest(`/learners/${learnerId}/parents/${userId}`, { method, token }),
    onSuccess: (_, { method }) => {
      setErrorMessage('')
      setStatusMessage(method === 'PUT' ? 'Child linked to the parent account.' : 'Parent unlinked from this learner.')
      queryClient.invalidateQueries({ queryKey: ['learners', learnerId, 'parents'] })
    },
    onError: (err) => setErrorMessage(err.message || 'Could not change parent access.'),
  })

  if (learnerQuery.isPending) return <PageLoading />
  if (learnerQuery.isError) {
    return <Feedback title="Couldn’t load learner" description={learnerQuery.error.message} action="Back to learners" to="/app/learners" />
  }

  const learner = learnerQuery.data
  const learnerEnrollments = (enrollmentsQuery.data?.items ?? []).filter(
    (e) => e.learner_id === learnerId,
  )

  const licence = licencesQuery.data?.items.find((item) => item.learner_id === learnerId)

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
      <Toast message={statusMessage} onClose={() => setStatusMessage('')} />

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

        <LessonPreferences
          key={learnerId}
          base={`/learners/${learnerId}`}
          actions={<Button variant="secondary" to={`/app/schedule?learner=${learnerId}&view=week`}>See schedule</Button>}
        />

        <Panel title="Learner’s licence" actions={<Button variant="secondary" to="/app/licences">Licences and tests</Button>}>
          {licencesQuery.isPending ? (
            <Feedback title="Loading licence…" busy />
          ) : licencesQuery.isError ? (
            <Feedback title="Couldn’t load the licence" action="Retry" onAction={() => licencesQuery.refetch()} />
          ) : !licence ? (
            <Feedback title="No learner's licence on file" />
          ) : (
            <div className="booking">
              <p>Issued {formatIstDate(licence.data.issued_on)} · Expires <strong>{formatIstDate(licence.data.expires_on)}</strong></p>
              <p>Test allowed from {formatIstDate(licence.data.eligible_on)}</p>
              <p>Stage: {STAGE[licence.data.stage] ?? licence.data.stage} <LicenceBadge licence={licence} /></p>
            </div>
          )}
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
                        <small>{en.signed_at ? `Signed ${formatIstDateTime(en.signed_at)}` : 'Awaiting signature'}</small>
                        {en.signed_at
                          ? <small><Link to={`/app/forms/${en.id}`}>View signed form</Link></small>
                          : <SigningLink enrollment={en} />}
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
          {parentsQuery.isPending ? (
            <Feedback title="Loading parents…" busy />
          ) : parentsQuery.isError ? (
            <Feedback title="Couldn’t load parents" action="Retry" onAction={() => parentsQuery.refetch()} />
          ) : (
            <>
              {parentsQuery.data.items.length === 0 && <p className="attention-action">No parent linked yet.</p>}
              {parentsQuery.data.items.map((parent) => (
                <div className="attention-row" key={parent.id}>
                  <div><strong>{parent.name}</strong><p>{parent.email}</p></div>
                  <Button
                    variant="secondary"
                    disabled={linkMutation.isPending}
                    onClick={() => window.confirm(`Stop ${parent.name} seeing ${learner.name}’s progress?`) && linkMutation.mutate({ userId: parent.id, method: 'DELETE' })}
                  >
                    Unlink
                  </Button>
                </div>
              ))}
              {parentsQuery.data.available.length > 0 && (
                <SearchSelect label="Link an existing parent account" value="" onChange={(userId) => userId && linkMutation.mutate({ userId, method: 'PUT' })}>
                  <option value="">Choose a parent</option>
                  {parentsQuery.data.available.map((parent) => <option key={parent.id} value={parent.id}>{parent.name} ({parent.email})</option>)}
                </SearchSelect>
              )}
            </>
          )}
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
