import { useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useParams, useSearchParams } from 'react-router-dom'
import { apiRequest } from '../../api/client.js'
import { Button } from '../../components/Button.jsx'
import { Feedback, PageLoading } from '../../components/Feedback.jsx'
import { SearchSelect } from '../../components/fields/SearchSelect.jsx'
import { Panel } from '../../components/Panel.jsx'
import { StatusBadge } from '../../components/StatusBadge.jsx'
import { NextSteps } from '../../components/NextSteps.jsx'
import { useApi } from '../../components/useAction.jsx'
import { formatIstDate, formatIstDateTime, formatPhone } from '../../utils/format.js'
import { useAuth } from '../auth/authContext.jsx'
import { DocumentFiles } from '../documents/DocumentFiles.jsx'
import { officeSteps } from '../enrollment/enrolmentSteps.js'
import { SigningLink } from '../enrollment/SigningLink.jsx'
import { LicenceBadge, STAGE } from '../licences/LicenceBadge.jsx'
import { LessonPreferences } from '../scheduling/LessonPreferences.jsx'
import { EnrolPanel, SignInPanel } from './EnrolAndLogin.jsx'
import { InstructorLearnerProfile } from './InstructorViews.jsx'
import { Toast } from '../../components/Toast.jsx'
import './profile.css'

const DOCUMENT_KINDS = ['identity', 'address', 'photo']
const TABS = [['overview', 'Overview'], ['lessons', 'Lesson times'], ['documents', 'Documents'], ['access', 'Access']]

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
  const [params, setParams] = useSearchParams()
  const tab = TABS.some(([key]) => key === params.get('tab')) ? params.get('tab') : 'overview'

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

  const wishes = useApi(['preferences', `/learners/${learnerId}/preferences`], `/learners/${learnerId}/preferences`)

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
  const verified = DOCUMENT_KINDS.filter((kind) => learner.documents?.[kind]).length
  const lessonsLeft = learnerEnrollments.reduce((sum, en) => sum + (en.credit_summary?.remaining_unreserved ?? en.remaining ?? 0), 0)
  const unsigned = learnerEnrollments.filter((en) => !en.signed_at).length
  const initials = learner.name.split(/\s+/).filter(Boolean).slice(0, 2).map((word) => word[0].toUpperCase()).join('')

  // Sections stay mounted so a half-filled form survives a change of tab.
  const section = (key) => ({ role: 'tabpanel', id: `profile-${key}`, 'aria-labelledby': `tab-${key}`, hidden: tab !== key })

  return (
    <>
      <div className="page-heading profile-heading">
        <div className="profile-identity">
          <span className="avatar profile-avatar" aria-hidden="true">{initials}</span>
          <div>
            <h1>{learner.name}</h1>
            <p>{formatPhone(learner.phone)} · Pickup: {learner.pickup || 'Not set'}{learner.licence_holder ? ' · Holds a driving licence' : ''}</p>
          </div>
        </div>
        <div className="dashboard-actions">
          <Button variant="primary" to={`/app/billing?learnerId=${learner.id}`}>
            Billing & invoices
          </Button>
          <Button to={`/family/${learner.id}`}>Lesson notes</Button>
          <Button to="/app/learners">All learners</Button>
        </div>
      </div>

      {errorMessage && <p className="form-error" role="alert">{errorMessage}</p>}
      <Toast message={statusMessage} onClose={() => setStatusMessage('')} />

      {enrollmentsQuery.data && wishes.data && (
        <NextSteps steps={officeSteps({ learner, enrollments: learnerEnrollments, preferences: wishes.data.preferences })} />
      )}

      <section className="stats" aria-label="Learner summary">
        <div className="stat">
          <h2>Lessons left</h2>
          <strong>{enrollmentsQuery.data ? lessonsLeft : '—'}</strong>
          <p>{learnerEnrollments.map((en) => en.course).join(', ') || 'No course yet'}</p>
        </div>
        <div className="stat">
          <h2>Learner’s licence</h2>
          <strong className="stat-text">{licence ? STAGE[licence.data.stage] ?? licence.data.stage : '—'}</strong>
          <p>{licence ? `Expires ${formatIstDate(licence.data.expires_on)}` : licencesQuery.isPending ? 'Loading…' : licencesQuery.isError ? 'Couldn’t load' : 'None on file'}</p>
        </div>
        <div className="stat">
          <h2>Documents verified</h2>
          <strong>{verified}/{DOCUMENT_KINDS.length}</strong>
          <p>{verified === DOCUMENT_KINDS.length ? 'All checked' : 'Identity, address and photo'}</p>
        </div>
        <div className="stat">
          <h2>Enrolment form</h2>
          <strong className="stat-text">{learnerEnrollments.length === 0 ? '—' : unsigned ? 'Awaiting' : 'Signed'}</strong>
          <p>{unsigned ? `${unsigned} to sign` : learnerEnrollments.length ? 'Nothing to sign' : 'No course yet'}</p>
        </div>
      </section>

      <div className="profile-tabs" role="tablist" aria-label="Profile sections">
        {TABS.map(([key, label]) => (
          <button type="button" role="tab" key={key} id={`tab-${key}`} aria-selected={tab === key} aria-controls={`profile-${key}`} onClick={() => setParams({ tab: key }, { replace: true })}>{label}</button>
        ))}
      </div>

      <div {...section('overview')}>
        <div className="profile-columns">
            <Panel title="Enrollments & credits" description={`${learnerEnrollments.length} active or past enrollments`}>
              {learnerEnrollments.length === 0 ? (
                <Feedback title="No enrollments yet" description="Enrol them below, or convert an enquiry." />
              ) : (
                learnerEnrollments.map((en) => {
                  const summary = en.credit_summary ?? {
                    total: en.credits,
                    reserved: 0,
                    consumed: 0,
                    remaining_unreserved: en.remaining,
                  }
                  return (
                    <div className="enrollment" key={en.id}>
                      <div className="enrollment-head">
                        <div>
                          <strong>{en.course}</strong>
                          <small>{en.signed_at ? `Signed ${formatIstDateTime(en.signed_at)}` : 'Enrolment form not signed'}</small>
                        </div>
                        <StatusBadge tone={en.signed_at ? 'ok' : 'warn'}>{en.signed_at ? 'Signed' : 'Awaiting signature'}</StatusBadge>
                      </div>
                      <dl className="credit-grid">
                        <div><dt>Total</dt><dd>{summary.total}</dd></div>
                        <div><dt>Reserved</dt><dd>{summary.reserved}</dd></div>
                        <div><dt>Consumed</dt><dd>{summary.consumed}</dd></div>
                        <div><dt>Remaining</dt><dd>{summary.remaining_unreserved}</dd></div>
                      </dl>
                      {en.signed_at
                        ? <Button to={`/app/forms/${en.id}`}>View signed form</Button>
                        : <SigningLink enrollment={en} />}
                    </div>
                  )
                })
              )}
            </Panel>
          <div className="profile-stack">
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
            <EnrolPanel learnerId={learnerId} />
          </div>
        </div>
      </div>

      <div {...section('lessons')}>
        <div className="profile-narrow">
          <LessonPreferences
            key={learnerId}
            base={`/learners/${learnerId}`}
            actions={<Button variant="secondary" to={`/app/schedule?learner=${learnerId}&view=week`}>See schedule</Button>}
          />
        </div>
      </div>

      <div {...section('documents')}>
        <div className="profile-columns">
          <DocumentFiles base={`/learners/${learnerId}`} />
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
        </div>
      </div>

      <div {...section('access')}>
        <div className="profile-columns">
          <SignInPanel learnerId={learnerId} />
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
      </div>
    </>
  )
}
