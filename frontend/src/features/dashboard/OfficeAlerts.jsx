import { Feedback } from '../../components/Feedback.jsx'
import { Panel } from '../../components/Panel.jsx'
import { DueBadge } from '../fleet/DueBadge.jsx'
import { useApi } from '../../components/useAction.jsx'
import { formatIstDateTime } from '../../utils/format.js'
import { Link } from 'react-router-dom'

// Things that fall due or wait on the front desk.
export function OfficeAlerts() {
  const fleet = useApi(['fleet'], '/fleet/summary')
  const callbacks = useApi(['assistance'], '/assistance')
  const incidents = useApi(['incidents'], '/incidents')
  const incident = (id) => incidents.data?.items.find((i) => i.id === id)
  // Overdue first, then the soonest.
  const due = (fleet.data?.items ?? [])
    .flatMap((car) => car.due.map((d) => ({ ...d, car: car.label, carId: car.id })))
    .sort((a, b) => a.days - b.days)
  const down = (fleet.data?.items ?? []).filter((car) => car.status !== 'available')
  const calls = callbacks.data?.items ?? []
  const fined = (fleet.data?.items ?? []).filter((car) => car.unassigned_fines > 0)

  return (
    <div className="dashboard-grid">
      <Panel title="Vehicles to act on" description="Off the road, papers due within 30 days, or unassigned fines">
        {fleet.isPending && <Feedback title="Loading vehicles…" busy />}
        {fleet.isError && <Feedback title="Couldn’t load vehicles" action="Try again" onAction={() => fleet.refetch()} />}
        {down.map((car) => {
          const report = incident(car.open_incident_id)
          return (
            <div className="booking" key={car.id}>
              <strong><Link to={`/app/fleet?vehicle=${car.id}`}>{car.label}</Link></strong>
              <p>Off the road{report && `: ${report.data.reason} · reported by ${report.reporter_name ?? 'unknown'}`}</p>
            </div>
          )
        })}
        {due.map((d) => (
          <div className="booking" key={d.carId + d.what}><strong><Link to={`/app/fleet?vehicle=${d.carId}`}>{d.car}</Link></strong><p><DueBadge due={d} /></p></div>
        ))}
        {fined.map((car) => (
          <div className="booking" key={car.id}><strong><Link to={`/app/fleet?vehicle=${car.id}`}>{car.label}</Link></strong><p>{car.unassigned_fines} unassigned {car.unassigned_fines === 1 ? 'fine' : 'fines'}</p></div>
        ))}
        {fleet.data && !down.length && !due.length && !fined.length && <p className="attention-action">Nothing due.</p>}
      </Panel>
      <Panel title="Callback requests" description="From phone and Telegram">
        {calls.slice(0, 5).map((c) => (
          <div className="booking" key={c.id}><strong>{c.data.contact}</strong><p>{c.data.reason} · {formatIstDateTime(c.created_at)}</p></div>
        ))}
        {callbacks.isPending && <Feedback title="Loading callbacks…" busy />}
        {callbacks.isError && <Feedback title="Couldn’t load callbacks" action="Try again" onAction={() => callbacks.refetch()} />}
        {callbacks.data && !calls.length && <p className="attention-action">No callbacks waiting.</p>}
      </Panel>
    </div>
  )
}
