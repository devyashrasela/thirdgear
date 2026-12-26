import { CalendarField } from '../../components/fields/CalendarField.jsx'
import { useState } from 'react'
import { Button } from '../../components/Button.jsx'
import { Feedback, PageLoading } from '../../components/Feedback.jsx'
import { Panel } from '../../components/Panel.jsx'
import { StatusBadge } from '../../components/StatusBadge.jsx'
import { useAction, useApi } from '../../components/useAction.jsx'
import { formatInr, formatIstDate, formatIstDateTime } from '../../utils/format.js'
import { useAuth } from '../auth/authContext.jsx'
import { VehicleEditor } from './VehicleEditor.jsx'

function Money({ id, run, busy }) {
  const costs = useApi(['costs', id], `/vehicles/${id}/costs`)
  const [note, setNote] = useState('Fuel')
  const [amount, setAmount] = useState('')
  return (
    <Panel title="Service and fuel costs" description={`Total ${formatInr(costs.data?.total_paise ?? 0)}`}>
      <form
        className="stack-form"
        onSubmit={(e) => {
          e.preventDefault()
          run({ path: `/vehicles/${id}/costs`, body: { note, amount_paise: Math.round(Number(amount) * 100) }, done: 'Cost recorded.', then: () => setAmount('') })
        }}
      >
        <label className="field"><span>What for</span><input required value={note} onChange={(e) => setNote(e.target.value)} placeholder="Fuel, service, repair" /></label>
        <label className="field"><span>Amount (INR)</span><input required type="number" min="1" value={amount} onChange={(e) => setAmount(e.target.value)} /></label>
        <Button type="submit" variant="primary" disabled={busy}>Add cost</Button>
      </form>
      {(costs.data?.items ?? []).map((c) => (
        <div className="booking" key={c.id}><p>{c.data.note} · <strong>{formatInr(c.data.amount_paise)}</strong></p><small>{formatIstDateTime(c.created_at)}</small></div>
      ))}
    </Panel>
  )
}

function Fines({ id, run, busy }) {
  const fines = useApi(['fines', id], `/vehicles/${id}/fines`)
  const schedule = useApi(['schedule'], '/schedule')
  const [note, setNote] = useState('')
  const [amount, setAmount] = useState('')
  const [offenceDate, setOffenceDate] = useState('')
  const [offenceTime, setOffenceTime] = useState('')
  const booking = (bookingId) => schedule.data?.items.find((b) => b.id === bookingId)

  return (
    <Panel title="Traffic fines" description="Matched to the lesson at that time, confirmed by a person">
      <form
        className="stack-form"
        onSubmit={(e) => {
          e.preventDefault()
          run({
            path: `/vehicles/${id}/fines`,
            body: { note, amount_paise: Math.round(Number(amount) * 100), occurred_at: `${offenceDate}T${offenceTime}:00+05:30` },
            done: 'Fine recorded.',
            then: () => { setNote(''); setAmount('') },
          })
        }}
      >
        <label className="field"><span>Offence</span><input required value={note} onChange={(e) => setNote(e.target.value)} /></label>
        <label className="field"><span>Amount (INR)</span><input required type="number" min="1" value={amount} onChange={(e) => setAmount(e.target.value)} /></label>
        <CalendarField label="Date of offence" required value={offenceDate} onChange={setOffenceDate} />
        <label className="field"><span>Time of offence (IST)</span><input required type="time" value={offenceTime} onChange={(e) => setOffenceTime(e.target.value)} /></label>
        <Button type="submit" variant="primary" disabled={busy}>Trace fine</Button>
      </form>
      {(fines.data?.items ?? []).map((f) => {
        const match = booking(f.data.possible_booking_id)
        return (
          <div className="booking" key={f.id}>
            <p>{f.data.note} · <strong>{formatInr(f.data.amount_paise)}</strong> · {formatIstDateTime(f.data.occurred_at)}</p>
            {f.data.attribution_reviewed_by ? (
              <p>Driver confirmed.</p>
            ) : match ? (
              <>
                <p>Likely driver: {match.learner_name} with {match.instructor_name}</p>
                <Button onClick={() => run({ path: `/fines/${f.id}`, method: 'PATCH', body: { status: 'confirmed', confirmed_learner_id: match.learner_id, confirmed_booking_id: match.id }, done: 'Driver confirmed.' })} disabled={busy}>Confirm driver</Button>
              </>
            ) : (
              <p>No lesson was booked in this car at that time.</p>
            )}
          </div>
        )
      })}
    </Panel>
  )
}

function Manage({ car, office, owner, run, busy }) {
  const [reason, setReason] = useState('')
  const [insurance, setInsurance] = useState(car.insurance_due ?? '')
  const [service, setService] = useState(car.service_due ?? '')
  return (
    <div className="column">
      <Panel title={`Report a breakdown: ${car.label}`} description="Upcoming lessons move to a free car and learners are told">
        {car.can_report === false ? (
          <p className="attention-action">You can report a breakdown only for a vehicle you have a lesson in.</p>
        ) : <form
          className="stack-form"
          onSubmit={(e) => {
            e.preventDefault()
            if (!window.confirm(`Take ${car.label} off the road?`)) return
            run({ path: `/vehicles/${car.id}/incidents`, body: { reason }, done: 'Breakdown recorded. Affected lessons are listed below.', then: () => setReason('') })
          }}
        >
          {car.open_incident_id ? (
            <p>Already reported off the road.</p>
          ) : (
            <>
              <label className="field"><span>What happened</span><input required value={reason} onChange={(e) => setReason(e.target.value)} /></label>
              <Button type="submit" variant="primary" disabled={busy}>Report breakdown</Button>
            </>
          )}
          {office && car.open_incident_id && (
            <Button onClick={() => run({ path: `/incidents/${car.open_incident_id}/resolve`, done: `${car.label} repair recorded.` })} disabled={busy}>Mark repaired</Button>
          )}
        </form>}
      </Panel>
      {office && (
        <Panel title="Papers" description="Reminders appear 30 days before a date">
          <form
            className="stack-form"
            onSubmit={(e) => {
              e.preventDefault()
              run({ path: `/vehicles/${car.id}`, method: 'PATCH', body: { insurance_due: insurance || null, service_due: service || null }, done: 'Dates saved.' })
            }}
          >
            <CalendarField label="Insurance valid until" value={insurance} onChange={setInsurance} />
            <CalendarField label="Next service due" value={service} onChange={setService} />
            <Button type="submit" disabled={busy}>Save dates</Button>
          </form>
        </Panel>
      )}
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
  const [selected, setSelected] = useState('')

  if (fleet.isPending) return <PageLoading />
  if (fleet.isError) return <Feedback title="Couldn’t load vehicles" action="Try again" onAction={() => fleet.refetch()}>{fleet.error.message}</Feedback>

  const cars = fleet.data.items
  const car = cars.find((c) => c.id === selected)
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
      {action.notices}
      {office && <VehicleEditor car={car} />}

      {incidents.isPending && <Feedback title="Loading breakdowns…" busy />}
      {incidents.isError && (
        <Feedback title="Couldn’t load breakdowns" action="Try again" onAction={() => incidents.refetch()}>{incidents.error.message}</Feedback>
      )}

      {open.length > 0 && (
        <Panel title="Open breakdowns" description="Who is affected">
          {open.map((incident) => (
            <div className="booking" key={incident.id}>
              <strong>{label(incident.vehicle_id)}: {incident.data.reason}</strong>
              <p><small>Reported by {incident.reporter_name ?? 'unknown'} · {formatIstDateTime(incident.created_at)}</small></p>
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
              <p><small>Reported by {incident.reporter_name ?? 'unknown'} · {formatIstDateTime(incident.created_at)}{incident.data.resolved_at && ` · repaired ${formatIstDateTime(incident.data.resolved_at)}`}</small></p>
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
          {cars.map((c) => (
            <div className="booking" key={c.id}>
              <div className="booking-head">
                <div>
                  <button type="button" className="lesson-link" onClick={() => setSelected(c.id)}>{c.label}</button>
                  <p>Insurance {formatIstDate(c.insurance_due)} · Service {formatIstDate(c.service_due)}</p>
                  <p>{c.breakdowns} breakdowns ({c.breakdowns_90d} in 90 days){owner && ` · Cost to run ${formatInr(c.cost_paise)}`}</p>
                  {c.due.map((d) => (
                    <p key={d.what}><StatusBadge tone="warn">{d.what} {d.days < 0 ? 'overdue' : `due in ${d.days} days`}</StatusBadge></p>
                  ))}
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
