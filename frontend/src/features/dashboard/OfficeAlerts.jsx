import { Panel } from '../../components/Panel.jsx'
import { useApi } from '../../components/useAction.jsx'
import { formatIstDateTime } from '../../utils/format.js'
import { Link } from 'react-router-dom'

// Things that fall due or wait on the front desk.
export function OfficeAlerts() {
  const fleet = useApi(['fleet'], '/fleet/summary')
  const callbacks = useApi(['assistance'], '/assistance')
  const incidents = useApi(['incidents'], '/incidents')
  const incident = (id) => incidents.data?.items.find((i) => i.id === id)
  const due = (fleet.data?.items ?? []).flatMap((car) => car.due.map((d) => ({ ...d, car: car.label })))
  const down = (fleet.data?.items ?? []).filter((car) => car.status !== 'available')
  const calls = callbacks.data?.items ?? []

  return (
    <div className="dashboard-grid">
      <Panel title="Vehicles to act on" description="Off the road, or papers due within 30 days">
        {down.map((car) => {
          const report = incident(car.open_incident_id)
          return (
            <div className="booking" key={car.id}>
              <strong><Link to="/app/fleet">{car.label}</Link></strong>
              <p>Off the road{report && `: ${report.data.reason} · reported by ${report.reporter_name ?? 'unknown'}`}</p>
            </div>
          )
        })}
        {due.map((d) => (
          <div className="booking" key={d.car + d.what}><strong><Link to="/app/fleet">{d.car}</Link></strong><p>{d.what} {d.days < 0 ? 'overdue since' : 'due'} {d.date}</p></div>
        ))}
        {!down.length && !due.length && <p className="attention-action">Nothing due.</p>}
      </Panel>
      <Panel title="Callback requests" description="From phone and Telegram">
        {calls.slice(0, 5).map((c) => (
          <div className="booking" key={c.id}><strong>{c.data.contact}</strong><p>{c.data.reason} · {formatIstDateTime(c.created_at)}</p></div>
        ))}
        {!calls.length && <p className="attention-action">No callbacks waiting.</p>}
      </Panel>
    </div>
  )
}
