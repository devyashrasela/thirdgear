import { Panel } from '../../components/Panel.jsx'
import { StatusBadge } from '../../components/StatusBadge.jsx'
import { formatInr } from '../../utils/format.js'
import { CreditsTable, DebtorsTable, Table } from './Balances.jsx'

const SOURCE_LABELS = { direct: 'Enrolled without an enquiry', phone: 'Phone', telegram: 'Telegram', 'walk-in': 'Walk-in', web: 'Website', voice: 'Phone bot' }
const METHOD_LABELS = { upi: 'UPI', cash: 'Cash', card: 'Card' }

function runningRows(costs) {
  if (!costs?.vehicles.length) return []
  const money = (paise) => (paise == null ? '—' : formatInr(paise))
  return [...costs.vehicles, { vehicle: 'Fleet', ...costs.fleet }].map((row) => ({
    key: row.vehicle,
    cells: [
      row.vehicle,
      ...['fuel', 'service', 'repair', 'insurance', 'other', 'fines', 'total'].map((name) => money(row[`${name}_paise`])),
      row.completed_lessons,
      money(row.per_lesson_paise),
      money(row.per_hour_paise),
    ],
  }))
}

export function MoneyByMethod({ data }) {
  const methods = Object.entries(data.receipts_by_method ?? {}).map(([method, paise]) => ({ key: method, cells: [METHOD_LABELS[method] ?? method, formatInr(paise)] }))
  if (methods.length) methods.push({ key: 'total', cells: [<strong key="t">Gross collections</strong>, <strong key="v">{formatInr(data.gross_collections_paise)}</strong>] })
  return (
    <Panel title="Where money came from" description="Gross collections by method, government fees included">
      <Table head={['Method', 'Amount']} rows={methods} numeric={[1]} />
    </Panel>
  )
}

export function DuesReports({ data }) {
  return (
    <div className="report-stack">
      <Panel title="Who still owes" description={`Balance at the end of the period. Total ${formatInr(data.outstanding_paise)}`}>
        <DebtorsTable debtors={data.debtors} />
      </Panel>
      <Panel title="Learner credit" description={`Money held for learners at the end of the period. Total ${formatInr(data.credit_paise)}`}>
        <CreditsTable credits={data.learner_credits} />
      </Panel>
    </div>
  )
}

export function EnquiryReports({ data }) {
  return (
    <Panel title="Enquiries to learners" description="Counts are enquiries made in the period. Fees are those received in the period, without government fees, under the channel of the learner’s first enquiry">
      <Table
        head={['Source', 'Enquiries', 'On trial now', 'Had a trial', 'Joined after trial', 'Became learners', 'Fees received']}
        rows={Object.entries(data.enquiry_sources ?? {}).map(([source, n]) => ({
          key: source,
          cells: [SOURCE_LABELS[source] ?? source, n.enquiries, n.trials, n.trials_ever, n.trial_conversions, n.learners, formatInr(n.receipts_paise)],
        }))}
        numeric={[1, 2, 3, 4, 5, 6]}
      />
    </Panel>
  )
}

export function VehicleReports({ data }) {
  return (
    <div className="report-stack">
      <Panel title="Cost to run each vehicle" description="Recorded costs and traffic fines in the period, per completed booking and taught hour. Fines are not taken off net earnings">
        <Table
          head={['Vehicle', 'Fuel', 'Service', 'Repair', 'Insurance', 'Other', 'Fines', 'Total', 'Bookings', 'Per booking', 'Per hour']}
          rows={runningRows(data.running_costs)}
          numeric={[1, 2, 3, 4, 5, 6, 7, 8, 9, 10]}
        />
      </Panel>
      <Panel title="Breakdown frequency" description="Most breakdowns first. Two or more in the period is marked as repeated">
        <Table
          head={['Vehicle', 'Breakdowns', 'Per 100 completed lessons']}
          rows={(data.breakdown_stats ?? []).map((row) => ({
            key: row.vehicle,
            cells: [
              row.vehicle,
              <span key="n">{row.breakdowns} {row.repeat && <StatusBadge tone="warn">Repeated</StatusBadge>}</span>,
              row.per_100_lessons ?? 'No completed lessons',
            ],
          }))}
        />
      </Panel>
    </div>
  )
}
