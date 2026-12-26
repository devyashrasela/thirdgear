import { Feedback } from '../../components/Feedback.jsx'
import { Panel } from '../../components/Panel.jsx'
import { DueBadge } from '../fleet/DueBadge.jsx'
import { useApi } from '../../components/useAction.jsx'
import { formatIstDateTime } from '../../utils/format.js'
import { DashboardList } from './DashboardList.jsx'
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
  const vehicleItems = [
    ...down.map((car) => ({ type: 'breakdown', id: car.id, car })),
    ...due.map((item) => ({ type: 'due', id: `${item.carId}-${item.what}`, due: item })),
    ...fined.map((car) => ({ type: 'fine', id: car.id, car })),
  ]

  return (
    <div className="dashboard-grid">
      <Panel className="dashboard-panel--list" title="Vehicles to act on" description="Off the road, papers due within 30 days, or unassigned fines">
        {fleet.isPending && <Feedback title="Loading vehicles…" busy />}
        {fleet.isError && <Feedback title="Couldn’t load vehicles" action="Try again" onAction={() => fleet.refetch()} />}
        <DashboardList
          items={vehicleItems}
          emptyMessage="Nothing due."
          emptyState={fleet.data ? undefined : null}
          renderItem={(item) => {
            if (item.type === 'breakdown') {
              const report = incident(item.car.open_incident_id)
              return (
                <div className="booking" key={`${item.type}-${item.id}`}>
                  <strong><Link to={`/app/fleet?vehicle=${item.car.id}`}>{item.car.label}</Link></strong>
                  <p>Off the road{report && `: ${report.data.reason} · reported by ${report.reporter_name ?? 'unknown'}`}</p>
                </div>
              )
            }
            if (item.type === 'due') {
              return (
                <div className="booking" key={`${item.type}-${item.id}`}>
                  <strong><Link to={`/app/fleet?vehicle=${item.due.carId}`}>{item.due.car}</Link></strong>
                  <p><DueBadge due={item.due} /></p>
                </div>
              )
            }
            return (
              <div className="booking" key={`${item.type}-${item.id}`}>
                <strong><Link to={`/app/fleet?vehicle=${item.car.id}`}>{item.car.label}</Link></strong>
                <p>{item.car.unassigned_fines} unassigned {item.car.unassigned_fines === 1 ? 'fine' : 'fines'}</p>
              </div>
            )
          }}
        />
      </Panel>
      <Panel className="dashboard-panel--list" title="Callback requests" description="From phone and Telegram">
        {callbacks.isPending && <Feedback title="Loading callbacks…" busy />}
        {callbacks.isError && <Feedback title="Couldn’t load callbacks" action="Try again" onAction={() => callbacks.refetch()} />}
        <DashboardList
          items={calls}
          emptyMessage="No callbacks waiting."
          emptyState={callbacks.data ? undefined : null}
          renderItem={(c) => (
            <div className="booking" key={c.id}><strong>{c.data.contact}</strong><p>{c.data.reason} · {formatIstDateTime(c.created_at)}</p></div>
          )}
        />
      </Panel>
    </div>
  )
}
