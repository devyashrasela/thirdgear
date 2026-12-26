import { useState } from 'react'
import { Button } from '../../components/Button.jsx'
import { Feedback } from '../../components/Feedback.jsx'
import { Panel } from '../../components/Panel.jsx'
import { CalendarField } from '../../components/fields/CalendarField.jsx'
import { useApi } from '../../components/useAction.jsx'
import { formatInr, formatIstDate, istDate } from '../../utils/format.js'

const CATEGORIES = { fuel: 'Fuel', service: 'Service', repair: 'Repair', insurance: 'Insurance' }

export function Money({ id, run, busy }) {
  const [from, setFrom] = useState('')
  const [to, setTo] = useState('')
  const query = new URLSearchParams({ ...(from && { start: from }), ...(to && { end: to }) }).toString()
  const costs = useApi(['costs', id, from, to], `/vehicles/${id}/costs${query && `?${query}`}`)
  const [category, setCategory] = useState('fuel')
  const [note, setNote] = useState('')
  const [amount, setAmount] = useState('')
  const [odometer, setOdometer] = useState('')
  const [spent, setSpent] = useState(istDate())
  const [shown, setShown] = useState(10)

  return (
    <Panel title="Service and fuel costs" description={costs.data ? `Total ${formatInr(costs.data.total_paise)}` : undefined}>
      <form
        className="stack-form"
        onSubmit={(e) => {
          e.preventDefault()
          run({
            path: `/vehicles/${id}/costs`,
            body: {
              category,
              note: note.trim() || CATEGORIES[category],
              amount_paise: Math.round(Number(amount) * 100),
              odometer_km: odometer ? Number(odometer) : null,
              occurred_at: `${spent}T12:00:00+05:30`,
            },
            done: 'Cost recorded.',
            then: () => { setNote(''); setAmount(''); setOdometer('') },
          })
        }}
      >
        <label className="field">
          <span>Type</span>
          <select value={category} onChange={(e) => setCategory(e.target.value)}>
            {Object.entries(CATEGORIES).map(([value, text]) => <option key={value} value={value}>{text}</option>)}
          </select>
        </label>
        <label className="field"><span>Details (optional)</span><input maxLength={250} value={note} onChange={(e) => setNote(e.target.value)} /></label>
        <label className="field"><span>Amount (INR)</span><input required type="number" min="0.01" max="1000000" step="0.01" value={amount} onChange={(e) => setAmount(e.target.value)} /></label>
        <label className="field"><span>Odometer in km (optional)</span><input type="number" min="0" max="5000000" step="1" value={odometer} onChange={(e) => setOdometer(e.target.value)} /></label>
        <CalendarField label="Spent on" required max={istDate()} value={spent} onChange={setSpent} />
        <Button type="submit" variant="primary" disabled={busy}>Add cost</Button>
      </form>
      <div className="stack-form">
        <CalendarField label="Show from" value={from} onChange={setFrom} max={to || undefined} />
        <CalendarField label="Show to" value={to} onChange={setTo} min={from || undefined} />
      </div>
      {costs.isPending && <Feedback title="Loading costs…" busy />}
      {costs.isError && <Feedback title="Couldn’t load costs" action="Try again" onAction={() => costs.refetch()}>{costs.error.message}</Feedback>}
      {costs.data?.items.length === 0 && <p className="attention-action">No costs recorded for these dates.</p>}
      {(costs.data?.items ?? []).slice(0, shown).map((c) => (
        <div className="booking" key={c.id}>
          <p>{CATEGORIES[c.data.category] ? `${CATEGORIES[c.data.category]}: ` : ''}{c.data.note} · <strong>{formatInr(c.data.amount_paise)}</strong></p>
          <small>{formatIstDate(c.data.occurred_at ?? c.created_at)}{c.data.odometer_km != null && ` · ${c.data.odometer_km} km`}</small>
          <Button
            disabled={busy}
            onClick={() => {
              if (!window.confirm(`Remove this ${formatInr(c.data.amount_paise)} cost from the totals?`)) return
              run({ path: `/vehicles/${id}/costs/${c.id}/void`, done: 'Cost removed.' })
            }}
          >
            Remove
          </Button>
        </div>
      ))}
      {costs.data?.items.length > shown && <Button onClick={() => setShown(shown + 10)}>Show more</Button>}
    </Panel>
  )
}
