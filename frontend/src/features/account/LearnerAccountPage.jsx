import { useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { apiRequest } from '../../api/client.js'
import { Button } from '../../components/Button.jsx'
import { Feedback, PageLoading } from '../../components/Feedback.jsx'
import { Panel } from '../../components/Panel.jsx'
import { StatusBadge } from '../../components/StatusBadge.jsx'
import { formatIstDateTime } from '../../utils/format.js'
import { useAuth } from '../auth/authContext.jsx'

const DOCUMENT_KINDS = ['identity', 'address', 'photo']

export default function LearnerAccountPage() {
  const { token } = useAuth()
  const queryClient = useQueryClient()
  const [generatedCode, setGeneratedCode] = useState(null)
  const [errorMessage, setErrorMessage] = useState('')

  const profileQuery = useQuery({
    queryKey: ['me', 'profile'],
    queryFn: () => apiRequest('/me/profile', { token }),
    enabled: Boolean(token),
  })

  const enrollmentsQuery = useQuery({
    queryKey: ['me', 'enrollments'],
    queryFn: () => apiRequest('/me/enrollments', { token }),
    enabled: Boolean(token),
  })

  const channelsQuery = useQuery({
    queryKey: ['me', 'channels'],
    queryFn: () => apiRequest('/me/channels', { token }),
    enabled: Boolean(token),
  })

  const codeMutation = useMutation({
    mutationFn: (channel) =>
      apiRequest('/me/link-codes', { method: 'POST', token, body: { channel } }),
    onSuccess: (res, channel) => {
      setErrorMessage('')
      setGeneratedCode({ channel, code: res.code, expiresIn: res.expires_in })
    },
    onError: (err) => setErrorMessage(err.message || 'Could not generate link code.'),
  })

  const unlinkMutation = useMutation({
    mutationFn: (channel) =>
      apiRequest(`/me/channels/${channel}`, { method: 'DELETE', token }),
    onSuccess: () => {
      setErrorMessage('')
      queryClient.invalidateQueries({ queryKey: ['me', 'channels'] })
    },
    onError: (err) => setErrorMessage(err.message || 'Could not unlink channel.'),
  })

  const acknowledgeMutation = useMutation({
    mutationFn: (enrollmentId) =>
      apiRequest(`/enrollments/${enrollmentId}/acknowledge`, { method: 'POST', token }),
    onSuccess: () => {
      setErrorMessage('')
      queryClient.invalidateQueries({ queryKey: ['me', 'enrollments'] })
    },
    onError: (err) => setErrorMessage(err.message || 'Could not acknowledge terms.'),
  })

  if (profileQuery.isPending) return <PageLoading />
  if (profileQuery.isError) {
    return <Feedback title="Couldn’t load your profile" description={profileQuery.error.message} action="Retry" onAction={() => profileQuery.refetch()} />
  }

  const profile = profileQuery.data
  const enrollments = enrollmentsQuery.data?.items ?? []
  const channels = channelsQuery.data?.items ?? []

  return (
    <>
      <div className="page-heading">
        <div>
          <h1>{profile.name}</h1>
          <p>{profile.phone} · Pickup: {profile.pickup || 'Not set'}</p>
        </div>
        <Button variant="secondary" to="/me/billing">View billing</Button>
      </div>

      {errorMessage && <p className="form-error" role="alert">{errorMessage}</p>}
      {generatedCode && (
        <p className="form-success" role="status">
          One-time {generatedCode.channel} code: <strong>{generatedCode.code}</strong> (expires in {Math.round(generatedCode.expiresIn / 60)} min).
        </p>
      )}

      <div className="management-grid">
        <Panel title="Account linking" description="Connect Telegram or telephone verification">
          <div className="stack-form">
            <div className="dashboard-actions">
              <Button variant="primary" onClick={() => codeMutation.mutate('telegram')} disabled={codeMutation.isPending}>
                Generate Telegram code
              </Button>
              <Button variant="secondary" onClick={() => codeMutation.mutate('voice')} disabled={codeMutation.isPending}>
                Generate Voice DTMF code
              </Button>
            </div>
            {channels.length === 0 ? (
              <p className="attention-action">No linked channels yet.</p>
            ) : (
              channels.map((link) => (
                <div className="attention-row" key={link.id}>
                  <div>
                    <strong style={{ textTransform: 'capitalize' }}>{link.channel}</strong>
                    <p>Linked {formatIstDateTime(link.created_at)}</p>
                  </div>
                  <Button variant="secondary" onClick={() => unlinkMutation.mutate(link.channel)} disabled={unlinkMutation.isPending}>
                    Unlink
                  </Button>
                </div>
              ))
            )}
          </div>
        </Panel>

        <Panel title="Document checklist" description="Verified by school reception">
          <div className="checklist">
            {DOCUMENT_KINDS.map((kind) => {
              const checkedAt = profile.documents?.[kind]
              return (
                <div className="attention-row" key={kind}>
                  <div>
                    <strong style={{ textTransform: 'capitalize' }}>{kind}</strong>
                    <p>{checkedAt ? `Verified ${formatIstDateTime(checkedAt)}` : 'Bring original to reception'}</p>
                  </div>
                  <StatusBadge tone={checkedAt ? 'ok' : 'warn'}>
                    {checkedAt ? 'Verified' : 'Pending'}
                  </StatusBadge>
                </div>
              )
            })}
          </div>
        </Panel>

        <Panel title="My enrollments" description={`${enrollments.length} enrollments`}>
          {enrollments.length === 0 ? (
            <Feedback title="No enrollments yet" />
          ) : (
            <table className="lesson-table">
              <thead>
                <tr>
                  <th scope="col">Course</th>
                  <th scope="col">Remaining credits</th>
                  <th scope="col">Terms</th>
                </tr>
              </thead>
              <tbody>
                {enrollments.map((en) => (
                  <tr key={en.id}>
                    <td><strong>{en.course}</strong></td>
                    <td>{en.credit_summary?.remaining_unreserved ?? en.remaining} / {en.credits}</td>
                    <td>
                      {en.signed_at ? (
                        <StatusBadge tone="ok">Acknowledged</StatusBadge>
                      ) : (
                        <Button variant="primary" onClick={() => acknowledgeMutation.mutate(en.id)} disabled={acknowledgeMutation.isPending}>
                          Acknowledge terms
                        </Button>
                      )}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
        </Panel>
      </div>
    </>
  )
}
