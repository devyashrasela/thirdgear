import { useQuery } from '@tanstack/react-query'
import { apiRequest } from '../../api/client.js'
import { Button } from '../../components/Button.jsx'
import { Feedback, PageLoading } from '../../components/Feedback.jsx'
import { Panel } from '../../components/Panel.jsx'
import { StatusBadge } from '../../components/StatusBadge.jsx'
import { formatInr, formatIstDateTime } from '../../utils/format.js'
import { useAuth } from '../auth/authContext.jsx'

export default function LearnerBillingPage() {
  const { token } = useAuth()

  const billingQuery = useQuery({
    queryKey: ['me', 'billing'],
    queryFn: () => apiRequest('/me/billing', { token }),
    enabled: Boolean(token),
  })

  const invoicesQuery = useQuery({
    queryKey: ['me', 'invoices'],
    queryFn: () => apiRequest('/me/invoices', { token }),
    enabled: Boolean(token),
  })

  if (billingQuery.isPending) return <PageLoading />
  if (billingQuery.isError) {
    return <Feedback title="Couldn’t load billing" description={billingQuery.error.message} action="Retry" onAction={() => billingQuery.refetch()} />
  }

  const billing = billingQuery.data

  return (
    <>
      <div className="page-heading">
        <div>
          <h1>My billing</h1>
          <p>Course charges, recorded payments, and remaining due balance in INR.</p>
        </div>
      </div>

      <section className="stats" aria-label="My balance summary">
        <div className="stat"><h2>Total charged</h2><strong>{formatInr(billing.charged_paise)}</strong><p>Course & fees</p></div>
        <div className="stat"><h2>Total paid</h2><strong>{formatInr(billing.paid_paise)}</strong><p>Recorded receipts</p></div>
        <div className="stat"><h2>Balance due</h2><strong>{formatInr(billing.due_paise)}</strong><p>{billing.due_paise < 0 ? 'Credit in your favour' : billing.due_paise === 0 ? 'Settled' : 'Due'}</p></div>
        <div className="stat"><h2>Transactions</h2><strong>{billing.charges.length + billing.payments.length}</strong><p>Charges & payments</p></div>
      </section>

      <Panel title="Invoices" description="Bills issued by reception, with GST">
        {invoicesQuery.isPending ? (
          <Feedback title="Loading invoices…" busy />
        ) : invoicesQuery.isError ? (
          <Feedback title="Couldn’t load invoices" action="Retry" onAction={() => invoicesQuery.refetch()}>{invoicesQuery.error.message}</Feedback>
        ) : invoicesQuery.data.items.length === 0 ? (
          <Feedback title="No invoices yet">Ask reception to issue one.</Feedback>
        ) : (
          invoicesQuery.data.items.map((invoice) => (
            <div className="attention-row" key={invoice.id}>
              <div>
                <strong>Invoice #{invoice.number ?? invoice.id.slice(0, 8).toUpperCase()}</strong>
                <p>{invoice.course ? `${invoice.course} · ` : ''}{formatIstDateTime(invoice.created_at)} · {formatInr(invoice.charged_paise)}</p>
                <p>{invoice.due_paise > 0 ? `${formatInr(invoice.due_paise)} due when issued` : invoice.due_paise < 0 ? `${formatInr(-invoice.due_paise)} credit when issued` : 'Paid when issued'}</p>
              </div>
              <Button variant="secondary" to={`/me/invoices/${invoice.id}`}>View</Button>
            </div>
          ))
        )}
      </Panel>

      <Panel title="Ledger history" description="All amounts in INR">
        {billing.charges.length === 0 && billing.payments.length === 0 ? (
          <Feedback title="No billing records yet" />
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
                      {entry.data?.description || '—'}
                      {entry.kind === 'payment' && entry.data?.method && <small> {entry.data.method.toUpperCase()} {entry.data.reference || ''}</small>}
                    </td>
                    <td><StatusBadge tone={entry.kind === 'payment' ? 'ok' : 'neutral'}>{entry.data?.refund ? 'refund' : entry.kind}</StatusBadge></td>
                    <td><strong>{formatInr(entry.data?.amount_paise)}</strong></td>
                  </tr>
                ))}
            </tbody>
          </table>
        )}
      </Panel>
    </>
  )
}
