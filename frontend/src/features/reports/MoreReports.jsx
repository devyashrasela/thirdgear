import { Link } from 'react-router-dom'
import { Feedback } from '../../components/Feedback.jsx'
import { Panel } from '../../components/Panel.jsx'
import { formatInr } from '../../utils/format.js'

function Table({ head, rows }) {
  if (!rows.length) return <Feedback title="Nothing in this period" />
  return (
    <table className="lesson-table">
      <thead><tr>{head.map((h) => <th scope="col" key={h}>{h}</th>)}</tr></thead>
      <tbody>{rows.map(({ key, cells }) => <tr key={key}>{cells.map((cell, i) => <td key={head[i]}>{cell}</td>)}</tr>)}</tbody>
    </table>
  )
}

export function MoreReports({ data }) {
  return (
    <>
      <Panel title="Who still owes" description="Balance at the end of the period">
        <Table
          head={['Learner', 'Phone', 'Due']}
          rows={(data.debtors ?? []).map((d) => ({ key: d.learner_id, cells: [<Link key="l" to={`/app/billing?learnerId=${d.learner_id}`}>{d.name}</Link>, d.phone, formatInr(d.due_paise)] }))}
        />
      </Panel>
      <Panel title="Where money came from" description="Payments received by method">
        <Table head={['Method', 'Amount']} rows={Object.entries(data.receipts_by_method ?? {}).map(([method, paise]) => ({ key: method, cells: [method.toUpperCase(), formatInr(paise)] }))} />
      </Panel>
      <Panel title="Enquiries to learners" description="By where the enquiry came from">
        <Table head={['Source', 'Enquiries', 'On trial', 'Became learners']} rows={Object.entries(data.enquiry_sources ?? {}).map(([source, n]) => ({ key: source, cells: [source, n.enquiries, n.trials, n.learners] }))} />
      </Panel>
      <Panel title="Breakdown frequency" description="Breakdowns per vehicle in the period">
        <Table head={['Vehicle', 'Breakdowns']} rows={Object.entries(data.breakdowns ?? {}).map(([car, n]) => ({ key: car, cells: [car, n] }))} />
      </Panel>
    </>
  )
}
