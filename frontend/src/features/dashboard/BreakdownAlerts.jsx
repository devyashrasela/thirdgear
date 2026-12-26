import { Feedback } from '../../components/Feedback.jsx'
import { Panel } from '../../components/Panel.jsx'
import { useApi } from '../../components/useAction.jsx'
import { DashboardList } from './DashboardList.jsx'
import { formatIstDateTime } from '../../utils/format.js'

// Staff alerts and lessons already moved off a broken-down car.
export function BreakdownAlerts() {
  const alerts = useApi(['staff-alerts'], '/staff-alerts')
  const incidents = useApi(['incidents'], '/incidents')
  const moved = (incidents.data?.items ?? [])
    .flatMap((i) => (i.data.changes ?? []).map((c) => ({ ...c, reason: i.data.reason })))
    .filter((c) => c.to_vehicle && new Date(c.starts_at) > new Date())
  const items = alerts.data?.items ?? []
  const failed = alerts.isError || incidents.isError
  const loading = alerts.isPending || incidents.isPending

  if (!failed && !loading && !items.length && !moved.length) return null

  return (
    <>
      {failed && (
        <Panel title="Alerts">
          <Feedback title="Couldn’t load alerts" action="Try again" onAction={() => { alerts.refetch(); incidents.refetch() }} />
        </Panel>
      )}
      {(items.length > 0 || (loading && !failed)) && (
        <Panel className="dashboard-panel--list" title="Alerts" description="Last 14 days">
          <DashboardList
            items={items}
            emptyMessage="No recent alerts."
            emptyState={loading ? <Feedback title="Loading alerts…" busy /> : undefined}
            renderItem={(a) => (
              <div className="booking" key={a.id}><p>{a.message}</p><small>{formatIstDateTime(a.created_at)}</small></div>
            )}
          />
        </Panel>
      )}
      {moved.length > 0 && (
        <Panel className="dashboard-panel--list" title="Moved after a breakdown" description="Upcoming lessons now in another car">
          <DashboardList
            items={moved}
            emptyMessage="No upcoming lessons have moved after a breakdown."
            renderItem={(c) => (
              <div className="booking" key={c.booking_id + c.from_vehicle}>
                <strong>{c.learner_name} · {formatIstDateTime(c.starts_at)}</strong>
                <p>{c.from_vehicle} → {c.to_vehicle}: {c.reason}</p>
              </div>
            )}
          />
        </Panel>
      )}
    </>
  )
}
