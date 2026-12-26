import { useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { apiRequest } from '../../api/client.js'
import { Button } from '../../components/Button.jsx'
import { Feedback, PageLoading } from '../../components/Feedback.jsx'
import { Panel } from '../../components/Panel.jsx'
import { StatusBadge } from '../../components/StatusBadge.jsx'
import { formatInr, formatIstDateTime, formatPhone } from '../../utils/format.js'
import { useAuth } from '../auth/authContext.jsx'
import { DocumentFiles } from '../documents/DocumentFiles.jsx'
import { LessonPreferences } from '../scheduling/LessonPreferences.jsx'

const DOCUMENT_KINDS = ['identity', 'address', 'photo']
const TELEGRAM_BOT_URL = `https://t.me/${import.meta.env.VITE_TELEGRAM_BOT_USERNAME || 'thirdgear_bot'}`

const VOICE_VALIDITY_OPTIONS = [
  ['1h', '1 hour'],
  ['1d', '1 day'],
  ['7d', '7 days'],
  ['30d', '30 days'],
  ['90d', '90 days'],
  ['1y', '1 year'],
  ['never', 'Never expires'],
]

const describeExpiry = (expiresAt) => (expiresAt ? `Valid until ${formatIstDateTime(expiresAt)}` : 'Never expires')

export default function LearnerAccountPage() {
  const { token } = useAuth()
  const queryClient = useQueryClient()
  const [generatedCode, setGeneratedCode] = useState(null)
  const [errorMessage, setErrorMessage] = useState('')
  const [telegramLink, setTelegramLink] = useState('')
  const [validity, setValidity] = useState('30d')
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
    mutationFn: (chosen) =>
      apiRequest('/me/link-codes', { method: 'POST', token, body: { channel: 'voice', validity: chosen } }),
    onSuccess: (res) => {
      setErrorMessage('')
      setGeneratedCode({ code: res.code, expiresAt: res.expires_at })
      queryClient.invalidateQueries({ queryKey: ['me', 'channels'] })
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
    onSuccess: (_res, channel) => {
      setErrorMessage('')
      if (channel === 'voice') setGeneratedCode(null)
      else setTelegramLink('')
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

  function generateVoiceCode() {
    if (channelsQuery.data?.voice_code && !window.confirm('Replace your phone code? The old code will stop working.')) return
    setGeneratedCode(null)
    codeMutation.mutate(validity)
  }

  function revokeVoiceCode() {
    if (window.confirm('Revoke phone access? Your code will stop working on calls.')) unlinkMutation.mutate('voice')
  }

  if (profileQuery.isPending) return <PageLoading />
  if (profileQuery.isError) {
    return <Feedback title="Couldn’t load your profile" description={profileQuery.error.message} action="Retry" onAction={() => profileQuery.refetch()} />
  }

  const profile = profileQuery.data
  const enrollments = enrollmentsQuery.data?.items ?? []
  const channels = channelsQuery.data?.items ?? []
  const telegramLinked = channels.some((link) => link.channel === 'telegram')
  const voiceCode = channelsQuery.data?.voice_code
  // Phone access has its own row below, covering both the code and any verified call.
  const messagingLinks = channels.filter((link) => link.channel !== 'voice')
  const hasVoiceAccess = Boolean(voiceCode) || messagingLinks.length !== channels.length

  return (
    <>
      <div className="page-heading">
        <div>
          <h1>{profile.name}</h1>
          <p>{formatPhone(profile.phone)} · Pickup: {profile.pickup || 'Not set'}</p>
        </div>
      </div>

      {errorMessage && <p className="form-error" role="alert">{errorMessage}</p>}
      {generatedCode && (
        <p className="form-success" role="status">
          Your phone code: <strong>{generatedCode.code}</strong>. {describeExpiry(generatedCode.expiresAt)}. Save it now, it won&apos;t be shown again. Anyone with this code can access your account by phone.
        </p>
      )}

      <div className="management-grid">
        <LessonPreferences base="/me" />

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
            </div>
            <label className="field">
              <span>Phone code valid for</span>
              <select value={validity} onChange={(e) => setValidity(e.target.value)}>
                {VOICE_VALIDITY_OPTIONS.map(([value, label]) => (
                  <option key={value} value={value}>{label}</option>
                ))}
              </select>
            </label>
            <div className="dashboard-actions">
              <Button variant="secondary" onClick={generateVoiceCode} disabled={codeMutation.isPending || channelsQuery.isPending}>
                {voiceCode ? 'Replace phone code' : 'Generate phone code'}
              </Button>
            </div>
            {telegramLink && !telegramLinked && (
              <p className="form-success" role="status">
                Tap Start in Telegram to finish. Didn&apos;t open?{' '}
                <a href={telegramLink} target="_blank" rel="noreferrer">Open Telegram</a> (valid for 5 minutes).
              </p>
            )}
            {channelsQuery.isError && (
              <p className="form-error" role="alert">Couldn&apos;t load linked channels.</p>
            )}
            {hasVoiceAccess && (
              <div className="attention-row">
                <div>
                  <strong>Phone</strong>
                  <p>{voiceCode ? `Code active. ${describeExpiry(voiceCode.expires_at)}` : 'Verified on a call. No active code.'}</p>
                </div>
                <Button variant="secondary" onClick={revokeVoiceCode} disabled={unlinkMutation.isPending}>
                  Revoke
                </Button>
              </div>
            )}
            {channelsQuery.isSuccess && messagingLinks.length === 0 && !hasVoiceAccess ? (
              <p className="attention-action">No linked channels yet.</p>
            ) : (
              messagingLinks.map((link) => (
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

        <DocumentFiles base="/me" />

        <Panel title="My enrollments" description={`${enrollments.length} enrollments`}>
          {enrollments.some((en) => !en.signed_at) && (
            <div className="stack-form">
              <p>Enrolment form: I, {profile.name} ({formatPhone(profile.phone)}), join the course listed below. Lessons cancelled less than 3 hours ahead still count. Extra lessons are charged per lesson ({enrollments.filter((en) => !en.signed_at).map((en) => `${en.course} ${formatInr(en.extra_lesson_paise)}`).join(', ')}). My documents are true.</p>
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
