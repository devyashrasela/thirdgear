import { CalendarField } from '../../components/fields/CalendarField.jsx'
import { useState } from 'react'
import { keepPreviousData, useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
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

function toRatePaise(value) {
  if (!/^\d+(\.\d{1,2})?$/.test(value)) return null
  const paise = Math.round(Number(value) * 100)
  return paise >= 100 && paise <= 500000 ? paise : null
}

function InstructorRateForm({ row, label, token }) {
  const [draft, setDraft] = useState(null)
  const queryClient = useQueryClient()
  const saved = row.hourly_rate_paise == null ? '' : String(row.hourly_rate_paise / 100)
  const mutation = useMutation({
    mutationFn: (paise) => apiRequest(`/instructors/${row.instructor_id}/pay-rate`, {
      method: 'PUT', token, body: { hourly_rate_paise: paise },
    }),
    onSuccess: async () => {
      await queryClient.invalidateQueries({ queryKey: ['reports'] })
      setDraft(null)
    },
  })
  const paise = toRatePaise(draft ?? saved)

  return (
    <form className="flex flex-wrap items-end gap-2" onSubmit={(event) => {
      event.preventDefault()
      if (paise !== null) mutation.mutate(paise)
    }}>
      <label className="field flex-1">
        <span>{label} (INR per hour)</span>
        <input type="number" min="1" max="5000" step="0.01" required
          value={draft ?? saved} disabled={mutation.isPending}
          onChange={(event) => { mutation.reset(); setDraft(event.target.value) }} />
      </label>
      <Button type="submit" disabled={mutation.isPending || paise === null}
        aria-label={`Save rate for ${label}`}>Save</Button>
      {saved && (
        <Button type="button" disabled={mutation.isPending} onClick={() => {
          if (window.confirm(`Use the default hourly rate for ${label} going forward?`)) mutation.mutate(null)
        }}>Use default</Button>
      )}
      {mutation.isPending && <p role="status">Saving rate for {label}…</p>}
      {mutation.isSuccess && <p role="status">Rate updated for {label}.</p>}
      {mutation.isError && <p className="form-error" role="alert">{label}: {mutation.error.message}</p>}
    </form>
  )
}

export default function ReportsPage() {
  const { token } = useAuth()
  const today = istDate()
  const monthStart = `${today.slice(0, 7)}-01`
  const ranges = [['Week', istDate(-6)], ['Month', monthStart], ['Year', `${today.slice(0, 4)}-01-01`]]
  const [rate, setRate] = useState('300')
  const [ratePaise, setRatePaise] = useState(30000)
  const [start, setStart] = useState(monthStart)
  const [end, setEnd] = useState(today)
  const [exportError, setExportError] = useState('')
  const [exporting, setExporting] = useState(false)
  const period = `start=${start}&end=${end}&hourly_rate_paise=${ratePaise}`

  const reportQuery = useQuery({
    queryKey: ['reports', 'summary', start, end, ratePaise],
    queryFn: () => apiRequest(`/reports/summary?${period}`, { token }),
    enabled: Boolean(token && start && end && ratePaise),
    // Keeps the page, and the rate field being typed in, on screen while reloading.
    placeholderData: keepPreviousData,
  })

  function payBody() {
    if (payRows.length === 0) return <Feedback title="No completed bookings in period" />
    return (
      <div style={{ overflowX: 'auto' }}>
        <table className="lesson-table">
          <thead>
            <tr>
              <th scope="col">Instructor</th>
              <th scope="col">Bookings</th>
              <th scope="col">Time</th>
              <th scope="col">Rate</th>
              <th scope="col">Earnings</th>
            </tr>
          </thead>
          <tbody>
            {payRows.map((row) => (
              <tr key={row.instructor_id}>
                <td><strong>{instructorLabel(row)}</strong></td>
                <td>{row.lessons_completed}</td>
                <td>
                  {row.taught_minutes} min
                  <small>{Object.entries(row.minutes_by_kind ?? {}).filter(([, mins]) => mins).map(([kind, mins]) => `${kind} ${mins}`).join(' · ')}</small>
                </td>
                <td>{row.hourly_rates_paise.map((paise) => formatInr(paise)).join(", ")}/hr</td>
                <td><strong>{formatInr(row.earnings_paise)}</strong></td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    )
  }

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
      document.body.append(anchor)
      anchor.click()
      anchor.remove()
      setTimeout(() => URL.revokeObjectURL(url), 1000)
    } catch (err) {
      setExportError(err.message || 'Export failed.')
    } finally {
      setExporting(false)
    }
  }

  // The date controls stay on screen whatever happens below, so a bad period can be fixed.
  const heading = (
    <div className="page-heading">
      <div>
        <h1>Reports & reconciliation</h1>
        <p>Cash basis: money counts on the day it is received, including advances for lessons not yet taught.</p>
      </div>
      <div className="dashboard-actions">
        {ranges.map(([label, from]) => (
          <Button key={label} onClick={() => { setStart(from); setEnd(today) }} aria-pressed={start === from && end === today}>{label}</Button>
        ))}
        <CalendarField label="Start date" required value={start} max={end} onChange={setStart} />
        <CalendarField label="End date" required value={end} min={start} onChange={setEnd} />
        <Button variant="primary" onClick={handleExport} disabled={exporting || reportQuery.isPlaceholderData}>
          <Download size={16} aria-hidden="true" /> {exporting ? 'Exporting…' : 'Export CSV'}
        </Button>
      </div>
    </div>
  )

  if (reportQuery.isError) {
    return <>{heading}<Feedback title="Couldn’t load reports" description={reportQuery.error.message} action="Try again" onAction={() => reportQuery.refetch()} /></>
  }
  if (reportQuery.isPending) return <>{heading}<PageLoading /></>

  const data = reportQuery.data
  const payRows = data.pay_by_instructor ?? []
  const savedRates = data.instructor_rates ?? []
  const instructorLabel = (row) => savedRates.filter((other) => other.instructor_name === row.instructor_name).length > 1
    ? `${row.instructor_name} (${row.instructor_id.slice(0, 8)})`
    : row.instructor_name

  return (
    <>
      {heading}

      {exportError && <p className="form-error" role="alert">{exportError}</p>}

      {reportQuery.isPlaceholderData && <p role="status">Updating figures…</p>}

      <section className="stats" aria-label="Financial summary">
        <div className="stat"><h2>Gross collections</h2><strong>{formatInr(data.gross_collections_paise)}</strong><p>All money received</p></div>
        <div className="stat"><h2>Government fees</h2><strong>{formatInr(data.government_paise)}</strong><p>Passed on, not earnings</p></div>
        <div className="stat"><h2>School receipts</h2><strong>{formatInr(data.school_receipts_paise)}</strong><p>Includes GST, no government fees</p></div>
        <div className="stat"><h2>Net earnings</h2><strong>{formatInr(data.net_earnings_paise)}</strong><p>After GST, vehicle costs and pay</p></div>
      </section>
      <section className="stats" aria-label="Tax, balances and ratios">
        <div className="stat"><h2>GST in receipts</h2><strong>{formatInr(data.gst_paise)}</strong><p>Taxable value {formatInr(data.taxable_paise)}</p></div>
        <div className="stat"><h2>Outstanding dues</h2><strong>{formatInr(data.outstanding_paise)}</strong><p>As of {data.period_end}</p></div>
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
            <tr><th scope="row">Less instructor pay (estimate at each instructor’s rate)</th><td>{formatInr(-data.instructor_pay_paise)}</td></tr>
            <tr><th scope="row">Net earnings</th><td><strong>{formatInr(data.net_earnings_paise)}</strong></td></tr>
          </tbody>
        </table>
        <div className="detail-list">
          <p>Instructor pay is completed booked time at the rate in effect when each booking started, or {formatInr(data.hourly_rate_paise)}/hr if none is saved. It is not a record of money paid out.</p>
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
              {payRows.map((row) => (
                <tr key={`hrs-${row.instructor_id}`}><td>Taught time</td><td>{instructorLabel(row)}</td><td>{row.taught_minutes} min</td></tr>
              ))}
              {Object.keys(data.vehicle_costs ?? {}).length === 0 && payRows.length === 0 && !data.fines?.count && (
                <tr><td colSpan={3}>No vehicle costs, fines or completed lessons in this period.</td></tr>
              )}
            </tbody>
          </table>
        </Panel>

        <MoreReports data={data} />

        <Panel
          title="Instructor pay"
          description={`Default rate ${formatInr(data.hourly_rate_paise)}/hr`}
          actions={<span className="chart-total"><strong>{formatInr(data.instructor_pay_paise)}</strong> total</span>}
        >
          <form className="flex flex-wrap items-end gap-2" onSubmit={(event) => {
            event.preventDefault()
            const nextRate = toRatePaise(rate)
            if (nextRate !== null) setRatePaise(nextRate)
          }}>
            <label className="field"><span>Default hourly rate (INR)</span>
              <input type="number" min="1" max="5000" step="0.01" required value={rate} onChange={(e) => setRate(e.target.value)} />
            </label>
            <Button type="submit" disabled={toRatePaise(rate) === null}>Apply rate</Button>
          </form>
          {payBody()}
          {savedRates.length > 0 && (
            <div className="stack-form">
              <h3>Saved rates</h3>
              <p>Changes apply to bookings that start after the rate is saved.</p>
              {savedRates.map((row) => (
                <InstructorRateForm key={row.instructor_id} row={row} label={instructorLabel(row)} token={token} />
              ))}
            </div>
          )}
        </Panel>
      </div>
    </>
  )
}
