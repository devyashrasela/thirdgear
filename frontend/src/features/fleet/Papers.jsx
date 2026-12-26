import { useState } from 'react'
import { Button } from '../../components/Button.jsx'
import { Panel } from '../../components/Panel.jsx'
import { CalendarField } from '../../components/fields/CalendarField.jsx'

const DATES = [
  ['insurance_due', 'Insurance valid until'],
  ['service_due', 'Next service due'],
  ['puc_due', 'PUC valid until'],
  ['fitness_due', 'Fitness certificate valid until'],
  ['permit_due', 'Permit valid until'],
]
const TEXTS = [
  ['registration_number', 'Registration number', 30],
  ['policy_number', 'Insurance policy number', 60],
]

export function Papers({ car, run, busy }) {
  const [form, setForm] = useState(() => ({
    ...car.papers,
    insurance_due: car.insurance_due,
    service_due: car.service_due,
  }))
  const set = (field) => (value) => setForm((old) => ({ ...old, [field]: value }))

  return (
    <Panel title="Papers" description="The office is alerted 30 days before a date. A car with lapsed papers cannot be booked">
      <form
        className="stack-form"
        onSubmit={(e) => {
          e.preventDefault()
          run({
            path: `/vehicles/${car.id}`,
            method: 'PATCH',
            body: {
              ...Object.fromEntries(DATES.map(([field]) => [field, form[field] || null])),
              ...Object.fromEntries(TEXTS.map(([field]) => [field, (form[field] ?? '').trim()])),
              dual_controls: Boolean(form.dual_controls),
            },
            done: 'Papers saved.',
          })
        }}
      >
        {DATES.map(([field, label]) => <CalendarField key={field} label={label} value={form[field] ?? ''} onChange={set(field)} />)}
        {TEXTS.map(([field, label, max]) => (
          <label className="field" key={field}><span>{label}</span><input maxLength={max} value={form[field] ?? ''} onChange={(e) => set(field)(e.target.value)} /></label>
        ))}
        <label><input type="checkbox" checked={Boolean(form.dual_controls)} onChange={(e) => set('dual_controls')(e.target.checked)} /> Has dual controls</label>
        <Button type="submit" disabled={busy}>Save papers</Button>
      </form>
    </Panel>
  )
}
