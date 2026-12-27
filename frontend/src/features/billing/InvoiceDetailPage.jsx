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
  // Without a GSTIN the school cannot issue a tax invoice, so no tax is shown.
  const registered = Boolean(tax.gstin)
  const half = typeof tax.rate_percent === 'number' ? ` (${tax.rate_percent / 2}%)` : ''
  const lines = new Map((tax.lines ?? []).map((line) => [line.charge_id, line]))
  // Invoices issued before lines were stored show only what each charge recorded.
  const lineGst = (entry) => lines.get(entry.id)?.gst_paise ?? (entry.data?.gst_paise || null)
  const money = (paise) => (paise == null ? '—' : formatInr(paise))

  return (
    <>
      <div className="page-heading">
        <div>
          <h1>{registered ? 'Invoice' : 'Bill'} #{data.number ?? invoice.id.slice(0, 8).toUpperCase()}</h1>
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

      <Panel className="invoice-panel" title={data.name || 'Learner invoice'} description={`${data.course ? `${data.course} only · ` : ''}Invoice ID: ${invoice.id}`}>
        {!registered && <p className="panel-note">No school GSTIN is configured, so this is not a tax invoice.</p>}
        <dl className="detail-list">
          {registered && (
            <>
              <div><dt>School GSTIN</dt><dd>{tax.gstin}</dd></div>
              <div><dt>School fees, taxable value</dt><dd>{formatInr(tax.taxable_paise)}</dd></div>
              <div><dt>CGST{half}</dt><dd>{formatInr(tax.cgst_paise)}</dd></div>
              <div><dt>SGST{half}</dt><dd>{formatInr(tax.sgst_paise)}</dd></div>
            </>
          )}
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
              {registered && <th scope="col">GST included</th>}
              <th scope="col">Government fee</th>
              <th scope="col">Amount</th>
            </tr>
          </thead>
          <tbody>
            {[...(data.charges ?? []), ...(data.payments ?? [])]
              .sort((a, b) => new Date(a.created_at) - new Date(b.created_at))
              .map((entry) => (
              <tr key={entry.id}>
                <td><time>{formatIstDateTime(entry.created_at)}</time></td>
                <td>{entry.data?.refund ? 'refund' : entry.kind}</td>
                <td>
                  {entry.data?.description || '—'}
                  {entry.kind === 'payment' && entry.data?.method && <small> {entry.data.method.toUpperCase()} {entry.data.reference || ''}</small>}
                </td>
                {registered && <td>{entry.kind === 'charge' ? money(lineGst(entry)) : '—'}</td>}
                <td>{entry.kind === 'charge' ? money(entry.data?.government_paise ?? 0) : '—'}</td>
                <td>{formatInr(entry.data?.amount_paise)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </Panel>
    </>
  )
}
