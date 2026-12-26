import { useState } from 'react'
import { useQuery } from '@tanstack/react-query'
import { Download } from 'lucide-react'
import { apiRequest } from '../../api/client.js'
import { Button } from '../../components/Button.jsx'
import { Feedback, PageLoading } from '../../components/Feedback.jsx'
import { Panel } from '../../components/Panel.jsx'
import { formatInr, istDate } from '../../utils/format.js'
import { MoreReports } from './MoreReports.jsx'
import { useAuth } from '../auth/authContext.jsx'

const baseUrl = (import.meta.env.VITE_API_BASE_URL || 'http://localhost:8000/api/v1').replace(/\/$/, '')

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

  const reportQuery = useQuery({
    queryKey: ['reports', 'summary', start, end],
    queryFn: () => apiRequest(`/reports/summary?start=${start}&end=${end}`, { token }),
    enabled: Boolean(token && start && end),
  })

  const payQuery = useQuery({
    queryKey: ['reports', 'instructor-pay', start, end, rate],
    // The pay report excludes its end date, so ask for the day after.
    queryFn: () => {
      const after = new Date(Date.parse(`${end}T00:00:00Z`) + 86400000).toISOString().slice(0, 10)
      return apiRequest(`/reports/instructor-pay?start=${start}&end=${after}&hourly_rate_paise=${Math.round(Number(rate) * 100)}`, { token })
    },
    enabled: Boolean(token && start && end && Number(rate) > 0),
  })

  async function handleExport() {
    setExportError('')
    setExporting(true)
    try {
      const response = await fetch(`${baseUrl}/reports/export?start=${start}&end=${end}`, {
        headers: { Authorization: `Bearer ${token}` },
      })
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
          <p>School receipts, government collections, outstanding dues, and operational ratios.</p>
        </div>
        <div className="dashboard-actions">
          {ranges.map(([label, from]) => (
            <Button key={label} onClick={() => { setStart(from); setEnd(today) }} aria-pressed={start === from && end === today}>{label}</Button>
          ))}
          <label className="field">
            <span className="skip-link">Start date</span>
            <input type="date" value={start} onChange={(e) => setStart(e.target.value)} />
          </label>
          <label className="field">
            <span className="skip-link">End date</span>
            <input type="date" value={end} onChange={(e) => setEnd(e.target.value)} />
          </label>
          <Button variant="primary" onClick={handleExport} disabled={exporting}>
            <Download size={16} aria-hidden="true" /> {exporting ? 'Exporting…' : 'Export CSV'}
          </Button>
        </div>
      </div>

      {exportError && <p className="form-error" role="alert">{exportError}</p>}

      <section className="stats" aria-label="Financial summary">
        <div className="stat"><h2>School receipts</h2><strong>{formatInr(data.school_receipts_paise)}</strong><p>Net of government fees</p></div>
        <div className="stat"><h2>Government fees</h2><strong>{formatInr(data.government_paise)}</strong><p>Allocated collections</p></div>
        <div className="stat"><h2>Outstanding dues</h2><strong>{formatInr(data.outstanding_paise)}</strong><p>As of {end}</p></div>
        <div className="stat"><h2>Lead conversion</h2><strong>{formatRatio(data.converted, data.enquiries)}</strong><p>First-time pass: {formatRatio(data.first_passes, data.first_attempts)}</p></div>
      </section>

      <div className="management-grid">
        <Panel title="Income by course" description="School receipts in INR">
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
              {Object.entries(data.instructor_minutes ?? {}).map(([instructor, mins]) => (
                <tr key={`hrs-${instructor}`}><td>Taught time</td><td>{instructor}</td><td>{Math.round(mins / 60 * 10) / 10} hrs ({mins} min)</td></tr>
              ))}
              {Object.keys(data.vehicle_costs ?? {}).length === 0 && Object.keys(data.instructor_minutes ?? {}).length === 0 && (
                <tr><td colSpan={3}>No vehicle costs or completed lessons in this period.</td></tr>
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
