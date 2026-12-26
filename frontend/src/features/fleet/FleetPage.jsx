import { useState } from 'react'
import { useSearchParams } from 'react-router-dom'
import { CalendarField } from '../../components/fields/CalendarField.jsx'
import { Button } from '../../components/Button.jsx'
import { Feedback, PageLoading } from '../../components/Feedback.jsx'
import { Panel } from '../../components/Panel.jsx'
import { StatusBadge } from '../../components/StatusBadge.jsx'
import { useAction, useApi } from '../../components/useAction.jsx'
import { formatInr, formatIstDate, formatIstDateTime, istClock, istDate } from '../../utils/format.js'
import { useAuth } from '../auth/authContext.jsx'
import { DocumentFiles } from '../documents/DocumentFiles.jsx'
import { VEHICLE_DOCUMENTS } from '../documents/upload.js'
import { Blocks } from './Blocks.jsx'
import { DueBadge } from './DueBadge.jsx'
import { Fines } from './Fines.jsx'
import { Money } from './Money.jsx'
import { Papers } from './Papers.jsx'
import { VehicleEditor } from './VehicleEditor.jsx'

function Manage({ car, office, owner, run, busy }) {
  const [reason, setReason] = useState('')
  const [day, setDay] = useState('')
  const [time, setTime] = useState('')
  return (
    <div className="column">
      <Panel title={`Report a breakdown: ${car.label}`} description="Upcoming lessons move to a free car and learners are told">
        {car.status === 'inactive' && !car.open_incident_id ? (
          <p className="attention-action">This vehicle is inactive, so it has no lessons to move.</p>
        ) : car.can_report === false ? (
          <p className="attention-action">You can report a breakdown only for a vehicle you have a lesson in.</p>
        ) : <form
          className="stack-form"
          onSubmit={(e) => {
            e.preventDefault()
            if (!window.confirm(`Take ${car.label} off the road?`)) return
            const occurred_at = day && time ? `${day}T${time}:00+05:30` : null
            run({ path: `/vehicles/${car.id}/incidents`, body: { reason, occurred_at }, done: 'Breakdown recorded. Affected lessons are listed below.', then: () => { setReason(''); setDay(''); setTime('') } })
          }}
        >
          {car.open_incident_id ? (
            <p>Already reported off the road.</p>
          ) : (
            <>
              <label className="field"><span>What happened</span><input required maxLength={250} pattern=".*\S.*" value={reason} onChange={(e) => setReason(e.target.value)} /></label>
              <CalendarField label="Date it happened (if earlier)" max={istDate()} value={day} onChange={setDay} />
              {day && <label className="field"><span>Time it happened (IST)</span><input required type="time" max={day === istDate() ? istClock() : undefined} value={time} onChange={(e) => setTime(e.target.value)} /></label>}
              <Button type="submit" variant="primary" disabled={busy}>Report breakdown</Button>
            </>
          )}
          {office && car.open_incident_id && (
            <Button onClick={() => run({ path: `/incidents/${car.open_incident_id}/resolve`, done: `${car.label} repair recorded.` })} disabled={busy}>Mark repaired</Button>
          )}
        </form>}
      </Panel>
      {office && <Papers car={car} run={run} busy={busy} />}
      {office && (
        <DocumentFiles base={`/vehicles/${car.id}`} title="Vehicle documents" documents={VEHICLE_DOCUMENTS} />
      )}
      <Blocks id={car.id} office={office} run={run} busy={busy} />
      {owner && <Money id={car.id} run={run} busy={busy} />}
      {office && <Fines id={car.id} run={run} busy={busy} />}
    </div>
  )
}

export default function FleetPage() {
  const { user } = useAuth()
  const office = ['owner', 'receptionist'].includes(user.role)
  const owner = user.role === 'owner'
  const fleet = useApi(['fleet'], '/fleet/summary')
  const incidents = useApi(['incidents'], '/incidents')
  const action = useAction()
  // Kept in the address so that alerts can link straight to one vehicle.
  const [params, setParams] = useSearchParams()
  const selected = params.get('vehicle')
  const [show, setShow] = useState('all')
  const [sort, setSort] = useState('name')

  if (fleet.isPending) return <PageLoading />
  if (fleet.isError) return <Feedback title="Couldn’t load vehicles" action="Try again" onAction={() => fleet.refetch()}>{fleet.error.message}</Feedback>

  const cars = fleet.data.items
  const car = cars.find((c) => c.id === selected)
  const filtered = cars.filter((c) => show === 'all' || (show === 'broken' ? c.breakdowns > 0 : c.repeat_breakdowns))
  // Sorting is stable, so cars with equal counts stay in name order.
  const listed = sort === 'breakdowns'
    ? [...filtered].sort((a, b) => b.breakdowns_90d - a.breakdowns_90d || b.breakdowns - a.breakdowns)
    : filtered
  const open = (incidents.data?.items ?? []).filter((i) => i.data.status === 'open')
  const resolved = (incidents.data?.items ?? []).filter((i) => i.data.status !== 'open')
  const label = (id) => cars.find((c) => c.id === id)?.label

  return (
    <>
      <div className="page-heading">
        <div>
          <h1>Vehicles</h1>
          <p>Status, papers, breakdowns and running costs.</p>
        </div>
      </div>
      {/* Fixed, so the outcome is seen from any panel on this long page. */}
      {action.hasNotice && (
        <div className="fixed bottom-20 right-4 z-50 flex max-w-sm flex-col items-end gap-2 md:bottom-4">
          {action.notices}
          <Button onClick={action.clear}>Dismiss</Button>
        </div>
      )}
      {office && <VehicleEditor car={car} run={action.run} busy={action.busy} />}

      {incidents.isPending && <Feedback title="Loading breakdowns…" busy />}
      {incidents.isError && (
        <Feedback title="Couldn’t load breakdowns" action="Try again" onAction={() => incidents.refetch()}>{incidents.error.message}</Feedback>
      )}

      {open.length > 0 && (
        <Panel title="Open breakdowns" description="Who is affected">
          {open.map((incident) => (
            <div className="booking" key={incident.id}>
              <strong>{label(incident.vehicle_id)}: {incident.data.reason}</strong>
              <p><small>Reported by {incident.reporter_name ?? 'unknown'} · {formatIstDateTime(incident.data.occurred_at ?? incident.created_at)}</small></p>
              {(incident.data.changes ?? []).map((c) => (
                <p key={c.booking_id}>
                  {formatIstDateTime(c.starts_at)} · {c.learner_name}{c.learner_phone && ` (${c.learner_phone})`} with {c.instructor_name} — {c.to_vehicle ? `moved to ${c.to_vehicle}` : 'no free car, reassign from the schedule'}
                </p>
              ))}
              {!incident.data.changes?.length && <p>No upcoming lessons were affected.</p>}
            </div>
          ))}
        </Panel>
      )}

      {resolved.length > 0 && (
        <Panel title="Breakdown history" description="Repaired">
          {resolved.slice(0, 10).map((incident) => (
            <div className="booking" key={incident.id}>
              <strong>{label(incident.vehicle_id)}: {incident.data.reason}</strong>
              <p><small>Reported by {incident.reporter_name ?? 'unknown'} · {formatIstDateTime(incident.data.occurred_at ?? incident.created_at)}{incident.data.resolved_at && ` · repaired ${formatIstDateTime(incident.data.resolved_at)}`}</small></p>
            </div>
          ))}
        </Panel>
      )}

      <div className="management-grid">
        {car ? (
          <Manage key={car.id} car={car} office={office} owner={owner} run={action.run} busy={action.busy} />
        ) : (
          <Panel title="Choose a vehicle"><Feedback title="Select a vehicle to report a breakdown or update it" /></Panel>
        )}
        <Panel title="Fleet" description={`${cars.length} vehicles`}>
          <div className="stack-form">
            <label className="field">
              <span>Show</span>
              <select value={show} onChange={(e) => setShow(e.target.value)}>
                <option value="all">All vehicles</option>
                <option value="broken">With breakdowns</option>
                <option value="repeat">Repeated breakdowns (90 days)</option>
              </select>
            </label>
            <label className="field">
              <span>Sort by</span>
              <select value={sort} onChange={(e) => setSort(e.target.value)}>
                <option value="name">Name</option>
                <option value="breakdowns">Most breakdowns</option>
              </select>
            </label>
          </div>
          {!listed.length && <p className="attention-action">No vehicles match.</p>}
          {listed.map((c) => (
            <div className="booking" key={c.id}>
              <div className="booking-head">
                <div>
                  <button type="button" className="lesson-link" onClick={() => setParams({ vehicle: c.id }, { replace: true })}>{c.label}</button>
                  <p>Insurance {formatIstDate(c.insurance_due)} · Service {formatIstDate(c.service_due)}</p>
                  <p>{c.breakdowns} {c.breakdowns === 1 ? 'breakdown' : 'breakdowns'} ({c.breakdowns_90d} in 90 days){owner && ` · Cost to run ${formatInr(c.cost_paise)}`}</p>
                  {c.due.map((d) => <p key={d.what}><DueBadge due={d} /></p>)}
                  {c.repeat_breakdowns && <p><StatusBadge tone="warn">Repeated breakdowns</StatusBadge></p>}
                  {c.unassigned_fines > 0 && <p><StatusBadge tone="warn">{c.unassigned_fines} {c.unassigned_fines === 1 ? 'fine' : 'fines'} unassigned</StatusBadge></p>}
                </div>
                <StatusBadge tone={c.status === 'available' ? 'ok' : 'warn'}>{c.status}</StatusBadge>
              </div>
            </div>
          ))}
        </Panel>
      </div>
    </>
  )
}
