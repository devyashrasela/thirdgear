import { CalendarField } from '../../components/fields/CalendarField.jsx'
import { useState } from 'react'
import { keepPreviousData, useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Download } from 'lucide-react'
import { apiFetch, apiRequest } from '../../api/client.js'
import { Button } from '../../components/Button.jsx'
import { Feedback, PageLoading } from '../../components/Feedback.jsx'
import { Panel } from '../../components/Panel.jsx'
import { formatInr, formatIstDate, istDate } from '../../utils/format.js'
import { DuesReports, EnquiryReports, MoneyByMethod, VehicleReports } from './MoreReports.jsx'
import { useAuth } from '../auth/authContext.jsx'
import './reports.css'

const TABS = [['earnings', 'Earnings'], ['dues', 'Dues'], ['instructors', 'Instructor pay'], ['vehicles', 'Vehicles'], ['enquiries', 'Enquiries']]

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
    <form className="rate-form" onSubmit={(event) => {
      event.preventDefault()
      if (paise !== null) mutation.mutate(paise)
    }}>
      <input type="number" min="1" max="5000" step="0.01" required aria-label={`${label} rate in INR per hour`}
        placeholder="Default" value={draft ?? saved} disabled={mutation.isPending}
        onChange={(event) => { mutation.reset(); setDraft(event.target.value) }} />
      {draft !== null && draft !== saved && (
        <Button type="submit" disabled={mutation.isPending || paise === null}
          aria-label={`Save rate for ${label}`}>{mutation.isPending ? 'Saving…' : 'Save'}</Button>
      )}
      {saved && (draft === null || draft === saved) && (
        <button type="button" className="link-button" disabled={mutation.isPending} onClick={() => {
          if (window.confirm(`Use the default hourly rate for ${label} going forward?`)) mutation.mutate(null)
        }}>Use default</button>
      )}
      {mutation.isSuccess && <small role="status">Saved</small>}
      {mutation.isError && <small className="form-error" role="alert">{mutation.error.message}</small>}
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
  const [tab, setTab] = useState('earnings')
  const period = `start=${start}&end=${end}&hourly_rate_paise=${ratePaise}`

  const reportQuery = useQuery({
    queryKey: ['reports', 'summary', start, end, ratePaise],
    queryFn: () => apiRequest(`/reports/summary?${period}`, { token }),
    enabled: Boolean(token && start && end && ratePaise),
    // Keeps the page, and the rate field being typed in, on screen while reloading.
    placeholderData: keepPreviousData,
  })

  function payBody() {
    const worked = new Map(payRows.map((row) => [row.instructor_id, row]))
    const rows = [...payRows, ...savedRates.filter((row) => !worked.has(row.instructor_id))]
    if (rows.length === 0) return <Feedback title="No instructors yet" />
    const rateById = new Map(savedRates.map((row) => [row.instructor_id, row]))
    return (
      <div className="table-scroll">
        <table className="lesson-table report-table">
          <thead>
            <tr>
              <th scope="col">Instructor</th>
              <th scope="col" className="num">Bookings</th>
              <th scope="col" className="num">Time</th>
              <th scope="col" className="num">Earnings</th>
              <th scope="col">Rate (INR per hour)</th>
            </tr>
          </thead>
          <tbody>
            {rows.map((row) => {
              const work = worked.get(row.instructor_id)
              const saved = rateById.get(row.instructor_id)
              const paid = work?.hourly_rates_paise ?? []
              return (
                <tr key={row.instructor_id}>
                  <td><strong>{instructorLabel(row)}</strong></td>
                  <td className="num">{work?.lessons_completed ?? 0}</td>
                  <td className="num">
                    {work?.taught_minutes ?? 0} min
                    <small>{Object.entries(work?.minutes_by_kind ?? {}).filter(([, mins]) => mins).map(([kind, mins]) => `${kind} ${mins}`).join(' · ')}</small>
                  </td>
                  <td className="num">
                    <strong>{formatInr(work?.earnings_paise ?? 0)}</strong>
                    {paid.length > 0 && <small>at {paid.map((paise) => formatInr(paise)).join(', ')}/hr</small>}
                  </td>
                  <td>{saved ? <InstructorRateForm row={saved} label={instructorLabel(saved)} token={token} /> : '—'}</td>
                </tr>
              )
            })}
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
    <>
      <div className="page-heading">
        <div>
          <h1>Reports</h1>
          <p>Money counts on the day it is received, including advances for lessons not yet taught.</p>
        </div>
        <Button variant="primary" onClick={handleExport} disabled={exporting || reportQuery.isPlaceholderData}>
          <Download size={16} aria-hidden="true" /> {exporting ? 'Exporting…' : 'Export CSV'}
        </Button>
      </div>
      <div className="report-toolbar">
        <div className="segmented" role="group" aria-label="Quick periods">
          {ranges.map(([label, from]) => (
            <button type="button" key={label} onClick={() => { setStart(from); setEnd(today) }} aria-pressed={start === from && end === today}>{label}</button>
          ))}
        </div>
        <CalendarField label="Start date" required value={start} max={end} onChange={setStart} />
        <CalendarField label="End date" required value={end} min={start} onChange={setEnd} />
      </div>
    </>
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

  const statement = [
    ['Gross collections', data.gross_collections_paise, 'total'],
    ['Government fees, passed on', -data.government_paise],
    ['School receipts', data.school_receipts_paise, 'total'],
    ['GST included in receipts', -data.gst_paise],
    ['Vehicle costs', -data.vehicle_costs_total_paise],
    ['Instructor pay (estimate)', -data.instructor_pay_paise],
    ['Net earnings', data.net_earnings_paise, 'result'],
  ]
  const income = Object.entries(data.income_by_course ?? {}).sort((a, b) => b[1] - a[1])

  return (
    <>
      {heading}

      {exportError && <p className="form-error" role="alert">{exportError}</p>}
      {reportQuery.isPlaceholderData && <p role="status">Updating figures…</p>}

      <section className="stats report-stats" aria-label="Summary">
        <div className="stat"><h2>Gross collections</h2><strong>{formatInr(data.gross_collections_paise)}</strong><p>All money received</p></div>
        <div className="stat"><h2>Net earnings</h2><strong>{formatInr(data.net_earnings_paise)}</strong><p>After fees, GST, costs and pay</p></div>
        <div className="stat"><h2>Outstanding dues</h2><strong>{formatInr(data.outstanding_paise)}</strong><p>As of {formatIstDate(data.period_end)}</p></div>
        <div className="stat"><h2>Lead conversion</h2><strong>{formatRatio(data.converted, data.enquiries)}</strong><p>First-time test pass: {formatRatio(data.first_passes, data.first_attempts)}</p></div>
      </section>

      <div className="report-tabs" role="tablist" aria-label="Report sections">
        {TABS.map(([key, label]) => (
          <button type="button" role="tab" key={key} id={`tab-${key}`} aria-selected={tab === key} aria-controls="report-section" onClick={() => setTab(key)}>{label}</button>
        ))}
      </div>

      <div id="report-section" role="tabpanel" aria-labelledby={`tab-${tab}`} className="report-section">
        {tab === 'earnings' && (
          <div className="report-columns">
            <Panel title="How net earnings is worked out" description={`${formatIstDate(data.period_start)} to ${formatIstDate(data.period_end)}, both days included`}>
              <table className="lesson-table report-table statement">
                <tbody>
                  {statement.map(([label, paise, kind]) => (
                    <tr key={label} className={kind}><th scope="row">{label}</th><td className="num">{formatInr(paise)}</td></tr>
                  ))}
                </tbody>
              </table>
              <ul className="report-notes">
                <li>Instructor pay is completed booked time at each instructor’s rate, or {formatInr(data.hourly_rate_paise)}/hr if none is saved. It is not money paid out.</li>
                <li>Traffic fines and learner credit are not deducted.</li>
              </ul>
            </Panel>
            <div className="report-stack">
              <Panel title="Income by course" description="School receipts, GST included">
                {income.length === 0 ? <Feedback title="No course receipts in range" /> : (
                  <table className="lesson-table report-table">
                    <thead><tr><th scope="col">Course</th><th scope="col" className="num">Receipts</th></tr></thead>
                    <tbody>{income.map(([course, paise]) => <tr key={course}><td>{course}</td><td className="num"><strong>{formatInr(paise)}</strong></td></tr>)}</tbody>
                  </table>
                )}
              </Panel>
              <MoneyByMethod data={data} />
            </div>
          </div>
        )}
        {tab === 'dues' && <DuesReports data={data} />}
        {tab === 'instructors' && (
          <Panel
            title="Instructor pay"
            description="A changed rate applies to bookings that start after it is saved"
            actions={<span className="chart-total"><strong>{formatInr(data.instructor_pay_paise)}</strong> total</span>}
          >
            <form className="default-rate" onSubmit={(event) => {
              event.preventDefault()
              const nextRate = toRatePaise(rate)
              if (nextRate !== null) setRatePaise(nextRate)
            }}>
              <label htmlFor="default-rate">Default rate (INR per hour)</label>
              <input id="default-rate" type="number" min="1" max="5000" step="0.01" required value={rate} onChange={(e) => setRate(e.target.value)} />
              <Button type="submit" disabled={toRatePaise(rate) === null}>Apply</Button>
            </form>
            {payBody()}
          </Panel>
        )}
        {tab === 'vehicles' && <VehicleReports data={data} />}
        {tab === 'enquiries' && <EnquiryReports data={data} />}
      </div>
    </>
  )
}
