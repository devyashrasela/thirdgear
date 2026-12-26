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
const TELEGRAM_BOT_URL = `https://t.me/${import.meta.env.VITE_TELEGRAM_BOT_USERNAME || 'thirdgear_bot'}`

export default function LearnerAccountPage() {
  const { token } = useAuth()
  const queryClient = useQueryClient()
  const [generatedCode, setGeneratedCode] = useState(null)
  const [errorMessage, setErrorMessage] = useState('')
  const [telegramLink, setTelegramLink] = useState('')
  const [signature, setSignature] = useState('')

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

  const connectMutation = useMutation({
    mutationFn: () =>
      apiRequest('/me/link-codes', { method: 'POST', token, body: { channel: 'telegram' } }),
    onSuccess: (res, tab) => {
      const url = `${TELEGRAM_BOT_URL}?start=${encodeURIComponent(res.code)}`
      setErrorMessage('')
      setTelegramLink(url)
      if (tab) tab.location.replace(url)
    },
    onError: (err, tab) => {
      tab?.close()
      setErrorMessage(err.message || 'Could not connect Telegram.')
    },
  })

  function connectTelegram() {
    // Open the tab during the click, otherwise the browser blocks it as a popup.
    const tab = window.open('', '_blank')
    if (tab) tab.opener = null
    connectMutation.mutate(tab)
  }

  const unlinkMutation = useMutation({
    mutationFn: (channel) =>
      apiRequest(`/me/channels/${channel}`, { method: 'DELETE', token }),
    onSuccess: () => {
      setErrorMessage('')
      setTelegramLink('')
      queryClient.invalidateQueries({ queryKey: ['me', 'channels'] })
    },
    onError: (err) => setErrorMessage(err.message || 'Could not unlink channel.'),
  })

  const acknowledgeMutation = useMutation({
    mutationFn: (enrollmentId) =>
      apiRequest(`/enrollments/${enrollmentId}/acknowledge`, { method: 'POST', token, body: { name: signature.trim() } }),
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
  const telegramLinked = channels.some((link) => link.channel === 'telegram')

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
              {telegramLinked ? (
                <a className="button button-primary" href={TELEGRAM_BOT_URL} target="_blank" rel="noreferrer">
                  Open Telegram
                </a>
              ) : (
                <Button variant="primary" onClick={connectTelegram} disabled={connectMutation.isPending || channelsQuery.isPending}>
                  Connect Telegram
                </Button>
              )}
              <Button variant="secondary" onClick={() => codeMutation.mutate('voice')} disabled={codeMutation.isPending}>
                Generate Voice DTMF code
              </Button>
            </div>
            {telegramLink && !telegramLinked && (
              <p className="form-success" role="status">
                Tap Start in Telegram to finish. Didn&apos;t open?{' '}
                <a href={telegramLink} target="_blank" rel="noreferrer">Open Telegram</a> (valid for 5 minutes).
              </p>
            )}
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
          {enrollments.some((en) => !en.signed_at) && (
            <div className="stack-form">
              <p>Enrolment form: I, {profile.name} ({profile.phone}), join the course listed below. Lessons cancelled less than 3 hours ahead still count. Extra lessons cost ₹450 each. My documents are true.</p>
              <label className="field">
                <span>Type your full name to sign</span>
                <input value={signature} onChange={(e) => setSignature(e.target.value)} autoComplete="name" />
              </label>
            </div>
          )}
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
                        <Button variant="primary" onClick={() => acknowledgeMutation.mutate(en.id)} disabled={acknowledgeMutation.isPending || !signature.trim()}>
                          Sign form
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
