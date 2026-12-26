import { CalendarField } from '../../components/fields/CalendarField.jsx'
import { useState } from 'react'
import { keepPreviousData, useQuery } from '@tanstack/react-query'
import { Download } from 'lucide-react'
import { apiFetch, apiRequest } from '../../api/client.js'
import { Button } from '../../components/Button.jsx'
import { Feedback, PageLoading } from '../../components/Feedback.jsx'
import { Panel } from '../../components/Panel.jsx'
import { formatInr, formatIstDate, istDate } from '../../utils/format.js'
import { MoreReports } from './MoreReports.jsx'
import { useAuth } from '../auth/authContext.jsx'


function formatRatio(numerator, denominator) {
  if (!denominator) return 'Unavailable'
  return `${Math.round((numerator / denominator) * 100)}% (${numerator}/${denominator})`
}

export default function ReportsPage() {
  const { token } = useAuth()
  const today = istDate()
  const monthStart = `${today.slice(0, 7)}-01`
  const ranges = [['Week', istDate(-6)], ['Month', monthStart], ['Year', `${today.slice(0, 4)}-01-01`]]
  const [rate, setRate] = useState('300')
  const [start, setStart] = useState(monthStart)
  const [end, setEnd] = useState(today)
  const [exportError, setExportError] = useState('')
  const [exporting, setExporting] = useState(false)
  // No rate is stored, so the owner enters it and every pay figure uses it.
  const ratePaise = Number(rate) > 0 && Number(rate) <= 5000 ? Math.round(Number(rate) * 100) : null
  const period = `start=${start}&end=${end}&hourly_rate_paise=${ratePaise}`

  const reportQuery = useQuery({
    queryKey: ['reports', 'summary', start, end, ratePaise],
    queryFn: () => apiRequest(`/reports/summary?${period}`, { token }),
    enabled: Boolean(token && start && end && ratePaise),
    // Keeps the page, and the rate field being typed in, on screen while reloading.
    placeholderData: keepPreviousData,
  })

  const payQuery = useQuery({
    queryKey: ['reports', 'instructor-pay', start, end, ratePaise],
    queryFn: () => apiRequest(`/reports/instructor-pay?${period}`, { token }),
    enabled: Boolean(token && start && end && ratePaise),
    placeholderData: keepPreviousData,
  })

  async function handleExport() {
    setExportError('')
    setExporting(true)
    try {
      const response = await apiFetch(`/reports/export?${period}`, { token })
      if (!response.ok) throw new Error('Could not export CSV.')
      const blob = await response.blob()
      const url = URL.createObjectURL(blob)
      const anchor = document.createElement('a')
      anchor.href = url
      anchor.download = `thirdgear-report-${start}-to-${end}.csv`
      anchor.click()
      URL.revokeObjectURL(url)
    } catch (err) {
      setExportError(err.message || 'Export failed.')
    } finally {
      setExporting(false)
    }
  }

  if (reportQuery.isPending) return <PageLoading />
  if (reportQuery.isError) {
    return <Feedback title="Couldn’t load reports" description={reportQuery.error.message} action="Try again" onAction={() => reportQuery.refetch()} />
  }

  const data = reportQuery.data
  const payReport = payQuery.data

  return (
    <>
      <div className="page-heading">
        <div>
          <h1>Reports & reconciliation</h1>
          <p>Cash basis: money counts on the day it is received, including advances for lessons not yet taught.</p>
        </div>
        <div className="dashboard-actions">
          {ranges.map(([label, from]) => (
            <Button key={label} onClick={() => { setStart(from); setEnd(today) }} aria-pressed={start === from && end === today}>{label}</Button>
          ))}
          <CalendarField label="Start date" value={start} onChange={setStart} />
          <CalendarField label="End date" value={end} onChange={setEnd} />
          <Button variant="primary" onClick={handleExport} disabled={exporting || !ratePaise}>
            <Download size={16} aria-hidden="true" /> {exporting ? 'Exporting…' : 'Export CSV'}
          </Button>
        </div>
      </div>

      {exportError && <p className="form-error" role="alert">{exportError}</p>}

      {reportQuery.isPlaceholderData && <p role="status">{ratePaise ? 'Updating figures…' : 'Enter an hourly rate from ₹1 to ₹5,000 to update the figures.'}</p>}

      <section className="stats" aria-label="Financial summary">
        <div className="stat"><h2>Gross collections</h2><strong>{formatInr(data.gross_collections_paise)}</strong><p>All money received</p></div>
        <div className="stat"><h2>Government fees</h2><strong>{formatInr(data.government_paise)}</strong><p>Passed on, not earnings</p></div>
        <div className="stat"><h2>School receipts</h2><strong>{formatInr(data.school_receipts_paise)}</strong><p>Includes GST, no government fees</p></div>
        <div className="stat"><h2>Net earnings</h2><strong>{formatInr(data.net_earnings_paise)}</strong><p>After GST, vehicle costs and pay</p></div>
      </section>
      <section className="stats" aria-label="Tax, balances and ratios">
        <div className="stat"><h2>GST in receipts</h2><strong>{formatInr(data.gst_paise)}</strong><p>Taxable value {formatInr(data.taxable_paise)}</p></div>
        <div className="stat"><h2>Outstanding dues</h2><strong>{formatInr(data.outstanding_paise)}</strong><p>As of {end}</p></div>
        <div className="stat"><h2>Learner credit</h2><strong>{formatInr(data.credit_paise)}</strong><p>Owed back to learners as of {end}</p></div>
        <div className="stat"><h2>Lead conversion</h2><strong>{formatRatio(data.converted, data.enquiries)}</strong><p>First-time pass: {formatRatio(data.first_passes, data.first_attempts)}</p></div>
      </section>

      <Panel title="How net earnings is worked out" description={`${formatIstDate(data.period_start)} to ${formatIstDate(data.period_end)}, both days included`}>
        <table className="lesson-table">
          <tbody>
            <tr><th scope="row">Gross collections</th><td>{formatInr(data.gross_collections_paise)}</td></tr>
            <tr><th scope="row">Less government fees</th><td>{formatInr(-data.government_paise)}</td></tr>
            <tr><th scope="row">Less GST included in school receipts</th><td>{formatInr(-data.gst_paise)}</td></tr>
            <tr><th scope="row">Less vehicle costs</th><td>{formatInr(-data.vehicle_costs_total_paise)}</td></tr>
            <tr><th scope="row">Less instructor pay (estimate at {formatInr(data.hourly_rate_paise)}/hr)</th><td>{formatInr(-data.instructor_pay_paise)}</td></tr>
            <tr><th scope="row">Net earnings</th><td><strong>{formatInr(data.net_earnings_paise)}</strong></td></tr>
          </tbody>
        </table>
        <div className="detail-list">
          <p>Instructor pay is completed lesson time at the hourly rate entered under Instructor pay. It is not a record of money paid out.</p>
          <p>Traffic fines are not deducted, because who pays them is not recorded.</p>
          <p>Learner credit is not deducted. It is a balance to date, held as advances or reversed charges.</p>
        </div>
      </Panel>

      <div className="management-grid">
        <Panel title="Income by course" description="School receipts in INR, GST included">
          {Object.keys(data.income_by_course ?? {}).length === 0 ? (
            <Feedback title="No course receipts in range" />
          ) : (
            <table className="lesson-table">
              <thead><tr><th scope="col">Course</th><th scope="col">Receipts</th></tr></thead>
              <tbody>
                {Object.entries(data.income_by_course).map(([course, paise]) => (
                  <tr key={course}><td>{course}</td><td><strong>{formatInr(paise)}</strong></td></tr>
                ))}
              </tbody>
            </table>
          )}
        </Panel>

        <Panel title="Vehicle costs & instructor hours" description="Operational breakdown for period">
          <table className="lesson-table">
            <thead><tr><th scope="col">Category</th><th scope="col">Item</th><th scope="col">Total</th></tr></thead>
            <tbody>
              {Object.entries(data.vehicle_costs ?? {}).map(([vehicle, paise]) => (
                <tr key={`cost-${vehicle}`}><td>Vehicle cost</td><td>{vehicle}</td><td>{formatInr(paise)}</td></tr>
              ))}
              {Object.entries(data.fines?.by_vehicle ?? {}).map(([vehicle, paise]) => (
                <tr key={`fine-${vehicle}`}><td>Traffic fines</td><td>{vehicle}</td><td>{formatInr(paise)}</td></tr>
              ))}
              {Object.entries(data.instructor_minutes ?? {}).map(([instructor, mins]) => (
                <tr key={`hrs-${instructor}`}><td>Taught time</td><td>{instructor}</td><td>{Math.round(mins / 60 * 10) / 10} hrs ({mins} min)</td></tr>
              ))}
              {Object.keys(data.vehicle_costs ?? {}).length === 0 && Object.keys(data.instructor_minutes ?? {}).length === 0 && !data.fines?.count && (
                <tr><td colSpan={3}>No vehicle costs, fines or completed lessons in this period.</td></tr>
              )}
            </tbody>
          </table>
        </Panel>

        <MoreReports data={data} />

        <Panel
          title="Instructor pay"
          description={payReport ? `Rate: ${formatInr(payReport.hourly_rate_paise)}/hr` : 'Completed lesson earnings'}
          actions={payReport && <span className="chart-total"><strong>{formatInr(payReport.total_earnings_paise)}</strong> total</span>}
        >
          <div className="stack-form">
            <label className="field"><span>Hourly rate (INR)</span><input type="number" min="1" max="5000" value={rate} onChange={(e) => setRate(e.target.value)} /></label>
          </div>
          {!payReport || (payReport.items ?? []).length === 0 ? (
            <Feedback title="No completed lessons in period" />
          ) : (
            <table className="lesson-table">
              <thead>
                <tr>
                  <th scope="col">Instructor</th>
                  <th scope="col">Lessons</th>
                  <th scope="col">Taught time</th>
                  <th scope="col">Earnings</th>
                </tr>
              </thead>
              <tbody>
                {payReport.items.map((row) => (
                  <tr key={row.instructor_id}>
                    <td><strong>{row.instructor_name}</strong></td>
                    <td>{row.lessons_completed}</td>
                    <td>{row.taught_minutes} min</td>
                    <td><strong>{formatInr(row.earnings_paise)}</strong></td>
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
