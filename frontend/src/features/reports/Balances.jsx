import { Link } from 'react-router-dom'
import { Feedback } from '../../components/Feedback.jsx'
import { formatInr, formatIstDate } from '../../utils/format.js'

export function Table({ head, rows }) {
  if (!rows.length) return <Feedback title="Nothing in this period" />
  return (
    <div style={{ overflowX: 'auto' }}>
      <table className="lesson-table">
        <thead><tr>{head.map((h) => <th scope="col" key={h}>{h}</th>)}</tr></thead>
        <tbody>{rows.map(({ key, cells }) => <tr key={key}>{cells.map((cell, i) => <td key={head[i]}>{cell}</td>)}</tr>)}</tbody>
      </table>
    </div>
  )
}

function billingLink(row) {
  return <Link key="l" to={`/app/billing?learnerId=${row.learner_id}`}>{row.name}</Link>
}

function lastPaid(row) {
  return row.last_payment_at ? formatIstDate(row.last_payment_at) : 'Never'
}

export function DebtorsTable({ debtors = [] }) {
  return (
    <Table
      head={['Learner', 'Phone', 'Owed for', 'Last paid', 'Unpaid since', 'Due']}
      rows={debtors.map((d) => ({
        key: d.learner_id,
        cells: [
          billingLink(d),
          d.phone,
          (d.courses ?? []).map((c) => (
            <div key={`${c.enrollment_id}-${c.course_id}`}>{c.course}: {formatInr(c.due_paise)}</div>
          )),
          lastPaid(d),
          <span key="u">{formatIstDate(d.unpaid_since)}{d.days_unpaid != null && <small>{d.days_unpaid} {d.days_unpaid === 1 ? 'day' : 'days'}</small>}</span>,
          formatInr(d.due_paise),
        ],
      }))}
    />
  )
}

export function CreditsTable({ credits = [] }) {
  return (
    <Table
      head={['Learner', 'Phone', 'Last paid', 'Credit']}
      rows={credits.map((c) => ({ key: c.learner_id, cells: [billingLink(c), c.phone, lastPaid(c), formatInr(c.credit_paise)] }))}
    />
  )
}
