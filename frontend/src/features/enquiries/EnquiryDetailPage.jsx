import { useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useParams } from 'react-router-dom'
import { apiRequest } from '../../api/client.js'
import { Button } from '../../components/Button.jsx'
import { Feedback, PageLoading } from '../../components/Feedback.jsx'
import { Panel } from '../../components/Panel.jsx'
import { StatusBadge } from '../../components/StatusBadge.jsx'
import { formatIstDate, formatIstDateTime, istDate } from '../../utils/format.js'
import { SlotPicker } from '../scheduling/SlotPicker.jsx'
import { useAuth } from '../auth/authContext.jsx'

export default function EnquiryDetailPage() {
  const { enquiryId } = useParams()
  const { token } = useAuth()
  const queryClient = useQueryClient()
  const [followNotes, setFollowNotes] = useState('')
  const [followDue, setFollowDue] = useState(() => istDate(1))
  const [pickupRequested, setPickupRequested] = useState(false)
  const [actionError, setActionError] = useState('')
  const [actionSuccess, setActionSuccess] = useState('')

  const enquiryQuery = useQuery({
    queryKey: ['enquiries', enquiryId],
    queryFn: () => apiRequest(`/enquiries/${enquiryId}`, { token }),
    enabled: Boolean(token && enquiryId),
  })

  const followMutation = useMutation({
    mutationFn: () =>
      apiRequest(`/enquiries/${enquiryId}/follow-ups`, {
        method: 'POST',
        token,
        body: { notes: followNotes.trim(), due: followDue },
      }),
    onSuccess: () => {
      setFollowNotes('')
      setActionError('')
      setActionSuccess('Follow-up saved.')
      queryClient.invalidateQueries({ queryKey: ['enquiries'] })
    },
    onError: (err) => setActionError(err.message || 'Could not save follow-up.'),
  })

  const trialMutation = useMutation({
    mutationFn: (slotId) =>
      apiRequest(`/enquiries/${enquiryId}/trial`, {
        method: 'POST',
        token,
        headers: { 'Idempotency-Key': crypto.randomUUID() },
        body: { slot_id: slotId, pickup_requested: pickupRequested },
      }),
    onSuccess: (res) => {
      setActionError('')
      setActionSuccess(`Trial booked for ${formatIstDateTime(res.starts_at)}.`)
      queryClient.invalidateQueries({ queryKey: ['enquiries'] })
      queryClient.invalidateQueries({ queryKey: ['schedule'] })
    },
    onError: (err) => setActionError(err.message || 'Could not book trial.'),
  })

  const convertMutation = useMutation({
    mutationFn: () =>
      apiRequest(`/enquiries/${enquiryId}/convert`, {
        method: 'POST',
        token,
      }),
    onSuccess: () => {
      setActionError('')
      setActionSuccess('Enquiry converted to enrollment.')
      queryClient.invalidateQueries({ queryKey: ['enquiries'] })
      queryClient.invalidateQueries({ queryKey: ['enrollments'] })
    },
    onError: (err) => setActionError(err.message || 'Could not convert enquiry.'),
  })

  if (enquiryQuery.isPending) return <PageLoading />
  if (enquiryQuery.isError) {
    return <Feedback title="Couldn’t load enquiry" description={enquiryQuery.error.message} action="Back to enquiries" to="/app/enquiries" />
  }

  const enquiry = enquiryQuery.data

  return (
    <>
      <div className="page-heading">
        <div>
          <h1>{enquiry.name}</h1>
          <p>{enquiry.course} · {enquiry.phone} · Source: {enquiry.source}</p>
        </div>
        <div className="dashboard-actions">
          <StatusBadge tone={enquiry.stage === 'converted' ? 'ok' : 'warn'}>{enquiry.stage}</StatusBadge>
          <Button to="/app/enquiries">All enquiries</Button>
        </div>
      </div>

      {actionError && <p className="form-error" role="alert">{actionError}</p>}
      {actionSuccess && <p className="form-success" role="status">{actionSuccess}</p>}

      <div className="management-grid">
        <Panel title="Summary" description="Current intake status">
          <dl className="detail-list">
            <div><dt>Stage</dt><dd>{enquiry.stage}</dd></div>
            <div><dt>Next follow-up</dt><dd>{formatIstDate(enquiry.follow_up)}</dd></div>
            <div><dt>Notes</dt><dd>{enquiry.notes || '—'}</dd></div>
          </dl>
          {enquiry.stage !== 'converted' && (
            <div className="panel-footer">
              <Button variant="primary" onClick={() => convertMutation.mutate()} disabled={convertMutation.isPending}>
                {convertMutation.isPending ? 'Converting…' : 'Convert to enrollment'}
              </Button>
            </div>
          )}
        </Panel>

        <Panel title="Log follow-up" description="Updates notes and moves new leads to contacted">
          <form
            className="stack-form"
            onSubmit={(e) => {
              e.preventDefault()
              followMutation.mutate()
            }}
          >
            <label className="field">
              <span>Due date</span>
              <input type="date" required value={followDue} onChange={(e) => setFollowDue(e.target.value)} />
            </label>
            <label className="field">
              <span>Notes</span>
              <textarea required rows={3} value={followNotes} onChange={(e) => setFollowNotes(e.target.value)} placeholder="Called learner, prefers 07:00 IST" />
            </label>
            <Button type="submit" variant="secondary" disabled={followMutation.isPending}>
              {followMutation.isPending ? 'Saving…' : 'Save follow-up'}
            </Button>
          </form>
        </Panel>

        {enquiry.stage !== 'converted' && (
          <Panel title="Book trial lesson" description="Pick a free time">
            <div className="stack-form">
              <label className="checkbox-field">
                <input type="checkbox" checked={pickupRequested} onChange={(e) => setPickupRequested(e.target.checked)} />
                <span>Pickup requested</span>
              </label>
            </div>
            <SlotPicker path={`/enquiries/${enquiryId}/slots`} busy={trialMutation.isPending} action="Book trial" onPick={(slot) => trialMutation.mutate(slot.slot_id)} />
          </Panel>
        )}
      </div>
    </>
  )
}
