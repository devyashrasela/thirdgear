import { CalendarField } from '../../components/fields/CalendarField.jsx'
import { useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useParams } from 'react-router-dom'
import { apiRequest } from '../../api/client.js'
import { Button } from '../../components/Button.jsx'
import { Feedback, PageLoading } from '../../components/Feedback.jsx'
import { Panel } from '../../components/Panel.jsx'
import { StatusBadge } from '../../components/StatusBadge.jsx'
import { useIntentKey } from '../../components/useIntentKey.js'
import { formatIstDate, formatIstDateTime, istDate } from '../../utils/format.js'
import { ScheduleOutcome } from '../scheduling/ScheduleOutcome.jsx'
import { SlotPicker } from '../scheduling/SlotPicker.jsx'
import { useAuth } from '../auth/authContext.jsx'
import { Toast } from '../../components/Toast.jsx'

export default function EnquiryDetailPage() {
  const { enquiryId } = useParams()
  const { token } = useAuth()
  const queryClient = useQueryClient()
  const [followNotes, setFollowNotes] = useState('')
  const [followDue, setFollowDue] = useState(() => istDate(1))
  const [pickupRequested, setPickupRequested] = useState(false)
  const [actionError, setActionError] = useState('')
  const [actionSuccess, setActionSuccess] = useState('')
  const intent = useIntentKey()

  function clearBanners() {
    setActionError('')
    setActionSuccess('')
  }

  const enquiryQuery = useQuery({
    queryKey: ['enquiries', enquiryId],
    queryFn: () => apiRequest(`/enquiries/${enquiryId}`, { token }),
    enabled: Boolean(token && enquiryId),
  })

  const followMutation = useMutation({
    onMutate: clearBanners,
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
    onMutate: clearBanners,
    mutationFn: (slotId) =>
      apiRequest(`/enquiries/${enquiryId}/trial`, {
        method: 'POST',
        token,
        headers: { 'Idempotency-Key': intent.keyFor([enquiryId, slotId, pickupRequested]) },
        body: { slot_id: slotId, pickup_requested: pickupRequested },
      }),
    onSuccess: (res) => {
      intent.done()
      queryClient.invalidateQueries({ queryKey: ['dashboard'] })
      setActionError('')
      setActionSuccess(`Trial booked for ${formatIstDateTime(res.starts_at)}.`)
      queryClient.invalidateQueries({ queryKey: ['enquiries'] })
      queryClient.invalidateQueries({ queryKey: ['schedule'] })
    },
    onError: (err) => setActionError(err.message || 'Could not book trial.'),
  })

  const convertMutation = useMutation({
    onMutate: clearBanners,
    mutationFn: () =>
      apiRequest(`/enquiries/${enquiryId}/convert`, {
        method: 'POST',
        token,
      }),
    onSuccess: () => {
      setActionError('')
      setActionSuccess('Enquiry converted to enrollment.')
      queryClient.invalidateQueries({ queryKey: ['schedule'] })
      queryClient.invalidateQueries({ queryKey: ['enquiries'] })
      queryClient.invalidateQueries({ queryKey: ['enrollments'] })
      queryClient.invalidateQueries({ queryKey: ['dashboard'] })
      queryClient.invalidateQueries({ queryKey: ['learners'] })
    },
    onError: (err) => setActionError(err.message || 'Could not convert enquiry.'),
  })

  const stageMutation = useMutation({
    onMutate: clearBanners,
    mutationFn: (stage) => apiRequest(`/enquiries/${enquiryId}`, { method: 'PATCH', token, body: { stage } }),
    onSuccess: (res) => {
      setActionError('')
      setActionSuccess(res.stage === 'lost' ? 'Marked as lost.' : 'Enquiry reopened.')
      queryClient.invalidateQueries({ queryKey: ['enquiries'] })
    },
    onError: (err) => setActionError(err.message || 'Could not update the enquiry.'),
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
      <Toast message={actionSuccess} onClose={() => setActionSuccess('')} />

      <div className="management-grid">
        <Panel title="Summary" description="Current intake status">
          <dl className="detail-list">
            <div><dt>Stage</dt><dd>{enquiry.stage}</dd></div>
            <div><dt>Pickup area</dt><dd>{enquiry.pickup || '—'}</dd></div>
            <div><dt>Next follow-up</dt><dd>{formatIstDate(enquiry.follow_up)}</dd></div>
            <div><dt>Notes</dt><dd className="notes-lines">{enquiry.notes || '—'}</dd></div>
          </dl>
          {enquiry.stage === 'converted' && (
            <div className="stack-form">
              <ScheduleOutcome schedule={convertMutation.data?.schedule} />
              <p>Next, get the form signed, save lesson times and create a sign-in. The learner’s page lists what is left.</p>
              <Button variant="primary" to={`/app/learners/${enquiry.learner_id}`}>Continue on the learner’s page</Button>
            </div>
          )}
          {enquiry.stage === 'lost' && (
            <div className="panel-footer">
              <Button variant="secondary" onClick={() => stageMutation.mutate('contacted')} disabled={stageMutation.isPending}>
                Reopen enquiry
              </Button>
            </div>
          )}
          {enquiry.stage !== 'converted' && enquiry.stage !== 'lost' && (
            <div className="panel-footer">
              <Button variant="primary" onClick={() => convertMutation.mutate()} disabled={convertMutation.isPending}>
                {convertMutation.isPending ? 'Converting…' : 'Convert to enrollment'}
              </Button>
              <Button variant="secondary" onClick={() => stageMutation.mutate('lost')} disabled={stageMutation.isPending}>
                Mark as lost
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
            <CalendarField label="Due date" required value={followDue} onChange={setFollowDue} min={istDate()} />
            <label className="field">
              <span>Notes</span>
              <textarea required rows={3} value={followNotes} onChange={(e) => setFollowNotes(e.target.value)} placeholder="Called learner, prefers 07:00 IST" />
            </label>
            <Button type="submit" variant="secondary" disabled={followMutation.isPending}>
              {followMutation.isPending ? 'Saving…' : 'Save follow-up'}
            </Button>
          </form>
        </Panel>

        {enquiry.stage !== 'converted' && enquiry.stage !== 'lost' && (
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
