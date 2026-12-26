import { useQuery } from '@tanstack/react-query'
import { Printer } from 'lucide-react'
import { useParams } from 'react-router-dom'
import { apiRequest } from '../../api/client.js'
import { Button } from '../../components/Button.jsx'
import { Feedback, PageLoading } from '../../components/Feedback.jsx'
import { Panel } from '../../components/Panel.jsx'
import { formatInr, formatIstDateTime } from '../../utils/format.js'
import { useAuth } from '../auth/authContext.jsx'

export default function InvoiceDetailPage() {
  const { invoiceId } = useParams()
  const { token, user } = useAuth()

  const invoiceQuery = useQuery({
    queryKey: ['invoices', invoiceId],
    queryFn: () => apiRequest(`/invoices/${invoiceId}`, { token }),
    enabled: Boolean(token && invoiceId),
  })

  const schoolQuery = useQuery({
    queryKey: ['school'],
    queryFn: () => apiRequest('/school', { token }),
    enabled: Boolean(token),
  })

  if (invoiceQuery.isPending) return <PageLoading />
  if (invoiceQuery.isError) {
    return (
      <Feedback
        title="Couldn’t load invoice"
        description={invoiceQuery.error.message}
        action="Back"
        to={user?.role === 'learner' ? '/me/billing' : '/app/billing'}
      />
    )
  }

  const invoice = invoiceQuery.data
  const data = invoice.data ?? {}
  const tax = data.tax ?? {}

  return (
    <>
      <div className="page-heading">
        <div>
          <h1>Invoice #{data.number ?? invoice.id.slice(0, 8).toUpperCase()}</h1>
          <p>{[schoolQuery.data?.name, schoolQuery.data?.city].filter(Boolean).join(' · ')} · Issued {formatIstDateTime(invoice.created_at)}</p>
        </div>
        <div className="dashboard-actions">
          <Button variant="secondary" to={user?.role === 'learner' ? '/me/billing' : '/app/billing'}>
            Back to billing
          </Button>
          <Button variant="primary" onClick={() => window.print()}>
            <Printer size={16} aria-hidden="true" /> Print
          </Button>
        </div>
      </div>

      <Panel title={data.name || 'Learner invoice'} description={`Invoice ID: ${invoice.id}`}>
        <dl className="detail-list">
          <div><dt>School GSTIN</dt><dd>{tax.gstin || 'Not set'}</dd></div>
          <div><dt>School fees, taxable value</dt><dd>{formatInr(tax.taxable_paise)}</dd></div>
          <div><dt>CGST ({tax.rate_percent / 2}%)</dt><dd>{formatInr(tax.cgst_paise)}</dd></div>
          <div><dt>SGST ({tax.rate_percent / 2}%)</dt><dd>{formatInr(tax.sgst_paise)}</dd></div>
          <div><dt>Government licence fees (no GST)</dt><dd>{formatInr(tax.government_paise)}</dd></div>
          <div><dt>Total charged, GST included</dt><dd><strong>{formatInr(data.charged_paise)}</strong></dd></div>
          <div><dt>Total paid</dt><dd><strong>{formatInr(data.paid_paise)}</strong></dd></div>
          <div><dt>Balance due</dt><dd><strong>{formatInr(data.due_paise)}</strong></dd></div>
        </dl>

        <table className="lesson-table">
          <thead>
            <tr>
              <th scope="col">Date</th>
              <th scope="col">Type</th>
              <th scope="col">Description</th>
              <th scope="col">Amount</th>
            </tr>
          </thead>
          <tbody>
            {[...(data.charges ?? []), ...(data.payments ?? [])]
              .sort((a, b) => new Date(a.created_at) - new Date(b.created_at))
              .map((entry) => (
              <tr key={entry.id}>
                <td><time>{formatIstDateTime(entry.created_at)}</time></td>
                <td>{entry.kind}</td>
                <td>
                  {entry.data?.description || '—'}
                  {entry.kind === 'payment' && entry.data?.method && <small> {entry.data.method.toUpperCase()} {entry.data.reference || ''}</small>}
                </td>
                <td>{formatInr(entry.data?.amount_paise)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </Panel>
    </>
  )
}
