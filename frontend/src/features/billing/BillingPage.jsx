import { useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useNavigate, useSearchParams } from 'react-router-dom'
import { apiRequest } from '../../api/client.js'
import { Button } from '../../components/Button.jsx'
import { Feedback, PageLoading } from '../../components/Feedback.jsx'
import { Panel } from '../../components/Panel.jsx'
import { StatusBadge } from '../../components/StatusBadge.jsx'
import { formatInr, formatIstDateTime } from '../../utils/format.js'
import { useAuth } from '../auth/authContext.jsx'

export default function BillingPage() {
  const { token } = useAuth()
  const navigate = useNavigate()
  const queryClient = useQueryClient()
  const [searchParams, setSearchParams] = useSearchParams()
  const [amountRupees, setAmountRupees] = useState('')
  const [description, setDescription] = useState('Installment payment')
  const [method, setMethod] = useState('upi')
  const [reference, setReference] = useState('')
  const [chargeRupees, setChargeRupees] = useState('')
  const [govRupees, setGovRupees] = useState('0')
  const [chargeDesc, setChargeDesc] = useState('Extra lesson / fee')
  const [formError, setFormError] = useState('')
  const [statusMessage, setStatusMessage] = useState('')

  const learnersQuery = useQuery({
    queryKey: ['learners'],
    queryFn: () => apiRequest('/learners', { token }),
    enabled: Boolean(token),
  })

  const learners = learnersQuery.data?.items ?? []
  const selectedLearnerId = searchParams.get('learnerId') || learners[0]?.id || ''

  const billingQuery = useQuery({
    queryKey: ['billing', selectedLearnerId],
    queryFn: () => apiRequest(`/learners/${selectedLearnerId}/billing`, { token }),
    enabled: Boolean(token && selectedLearnerId),
  })

  const paymentMutation = useMutation({
    mutationFn: (payload) =>
      apiRequest('/payments', {
        method: 'POST',
        token,
        headers: { 'Idempotency-Key': crypto.randomUUID() },
        body: payload,
      }),
    onSuccess: () => {
      setAmountRupees('')
      setReference('')
      setFormError('')
      setStatusMessage('Payment recorded.')
      queryClient.invalidateQueries({ queryKey: ['billing', selectedLearnerId] })
    },
    onError: (err) => setFormError(err.message || 'Could not record payment.'),
  })

  const chargeMutation = useMutation({
    mutationFn: (payload) =>
      apiRequest('/charges', {
        method: 'POST',
        token,
        headers: { 'Idempotency-Key': crypto.randomUUID() },
        body: payload,
      }),
    onSuccess: () => {
      setChargeRupees('')
      setGovRupees('0')
      setFormError('')
      setStatusMessage('Charge added.')
      queryClient.invalidateQueries({ queryKey: ['billing', selectedLearnerId] })
    },
    onError: (err) => setFormError(err.message || 'Could not record charge.'),
  })

  const invoiceMutation = useMutation({
    mutationFn: () =>
      apiRequest(`/learners/${selectedLearnerId}/invoices`, {
        method: 'POST',
        token,
        headers: { 'Idempotency-Key': crypto.randomUUID() },
      }),
    onSuccess: (inv) => navigate(`/app/invoices/${inv.id}`),
    onError: (err) => setFormError(err.message || 'Could not issue invoice.'),
  })

  if (learnersQuery.isPending) return <PageLoading />
  if (learnersQuery.isError) {
    return <Feedback title="Couldn’t load learners" description={learnersQuery.error.message} action="Try again" onAction={() => learnersQuery.refetch()} />
  }

  const billing = billingQuery.data

  return (
    <>
      <div className="page-heading">
        <div>
          <h1>Billing & payments</h1>
          <p>Record manual cash, card, or UPI payments and issue printable invoices in INR.</p>
        </div>
        <div className="dashboard-actions">
          <label className="field">
            <span className="skip-link">Select learner</span>
            <select
              value={selectedLearnerId}
              onChange={(e) => setSearchParams({ learnerId: e.target.value })}
            >
              {learners.map((l) => (
                <option key={l.id} value={l.id}>{l.name} ({l.phone})</option>
              ))}
            </select>
          </label>
          {selectedLearnerId && (
            <Button variant="primary" onClick={() => invoiceMutation.mutate()} disabled={invoiceMutation.isPending}>
              {invoiceMutation.isPending ? 'Issuing…' : 'Issue invoice'}
            </Button>
          )}
        </div>
      </div>

      {formError && <p className="form-error" role="alert">{formError}</p>}
      {statusMessage && <p className="form-success" role="status">{statusMessage}</p>}

      {billingQuery.isPending ? (
        <PageLoading />
      ) : billingQuery.isError ? (
        <Feedback title="Couldn’t load billing" description={billingQuery.error.message} action="Retry" onAction={() => billingQuery.refetch()} />
      ) : (
        <>
          <section className="stats" aria-label="Account balance summary">
            <div className="stat"><h2>Total charged</h2><strong>{formatInr(billing.charged_paise)}</strong><p>Course & fees</p></div>
            <div className="stat"><h2>Total paid</h2><strong>{formatInr(billing.paid_paise)}</strong><p>Recorded receipts</p></div>
            <div className="stat"><h2>Balance due</h2><strong>{formatInr(billing.due_paise)}</strong><p>{billing.due_paise === 0 ? 'Settled' : 'Outstanding'}</p></div>
            <div className="stat"><h2>Transactions</h2><strong>{billing.charges.length + billing.payments.length}</strong><p>Charges & payments</p></div>
          </section>

          <div className="management-grid">
            <Panel title="Record payment" description="Rejects overpayments automatically">
              <form
                className="stack-form"
                onSubmit={(e) => {
                  e.preventDefault()
                  paymentMutation.mutate({
                    learner_id: selectedLearnerId,
                    amount_paise: Math.round(Number(amountRupees) * 100),
                    description: description.trim(),
                    method,
                    reference: reference.trim() || null,
                  })
                }}
              >
                <label className="field">
                  <span>Amount (INR)</span>
                  <input required type="number" min="1" value={amountRupees} onChange={(e) => setAmountRupees(e.target.value)} placeholder="3500" />
                </label>
                <label className="field">
                  <span>Method</span>
                  <select value={method} onChange={(e) => setMethod(e.target.value)}>
                    <option value="upi">UPI</option>
                    <option value="cash">Cash</option>
                    <option value="card">Card</option>
                  </select>
                </label>
                <label className="field">
                  <span>Reference (optional)</span>
                  <input value={reference} onChange={(e) => setReference(e.target.value)} placeholder="UPI-REF-123" />
                </label>
                <label className="field">
                  <span>Description</span>
                  <input required value={description} onChange={(e) => setDescription(e.target.value)} />
                </label>
                <Button type="submit" variant="primary" disabled={paymentMutation.isPending || billing.due_paise === 0}>
                  {paymentMutation.isPending ? 'Recording…' : 'Record payment'}
                </Button>
              </form>

              <form
                className="stack-form"
                onSubmit={(e) => {
                  e.preventDefault()
                  chargeMutation.mutate({
                    learner_id: selectedLearnerId,
                    amount_paise: Math.round(Number(chargeRupees) * 100),
                    government_paise: Math.round(Number(govRupees || 0) * 100),
                    gst_paise: 0,
                    description: chargeDesc.trim(),
                  })
                }}
              >
                <h2>Add charge</h2>
                <label className="field">
                  <span>Charge total (INR)</span>
                  <input required type="number" min="1" value={chargeRupees} onChange={(e) => setChargeRupees(e.target.value)} placeholder="450" />
                </label>
                <label className="field">
                  <span>Government fee included (INR)</span>
                  <input type="number" min="0" value={govRupees} onChange={(e) => setGovRupees(e.target.value)} />
                </label>
                <label className="field">
                  <span>Description</span>
                  <input required value={chargeDesc} onChange={(e) => setChargeDesc(e.target.value)} />
                </label>
                <Button type="submit" variant="secondary" disabled={chargeMutation.isPending}>
                  {chargeMutation.isPending ? 'Adding…' : 'Add charge'}
                </Button>
              </form>
            </Panel>

            <Panel title="Ledger history" description="Charges and payments in IST">
              {billing.charges.length === 0 && billing.payments.length === 0 ? (
                <Feedback title="No ledger entries" description="Convert an enquiry or add a charge to begin billing." />
              ) : (
                <table className="lesson-table">
                  <thead>
                    <tr>
                      <th scope="col">Date</th>
                      <th scope="col">Description</th>
                      <th scope="col">Type</th>
                      <th scope="col">Amount</th>
                    </tr>
                  </thead>
                  <tbody>
                    {[...billing.charges, ...billing.payments]
                      .sort((a, b) => new Date(b.created_at) - new Date(a.created_at))
                      .map((entry) => (
                        <tr key={entry.id}>
                          <td><time>{formatIstDateTime(entry.created_at)}</time></td>
                          <td>
                            <strong>{entry.data?.description || '—'}</strong>
                            {entry.data?.method && <small>{entry.data.method.toUpperCase()} {entry.data.reference || ''}</small>}
                          </td>
                          <td>
                            <StatusBadge tone={entry.kind === 'payment' ? 'ok' : 'neutral'}>
                              {entry.kind}
                            </StatusBadge>
                          </td>
                          <td><strong>{formatInr(entry.data?.amount_paise)}</strong></td>
                        </tr>
                      ))}
                  </tbody>
                </table>
              )}
            </Panel>
          </div>
        </>
      )}
    </>
  )
}
