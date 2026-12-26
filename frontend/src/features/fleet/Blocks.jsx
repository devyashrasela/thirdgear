import { useState } from 'react'
import { Button } from '../../components/Button.jsx'
import { Feedback } from '../../components/Feedback.jsx'
import { Panel } from '../../components/Panel.jsx'
import { CalendarField } from '../../components/fields/CalendarField.jsx'
import { useApi } from '../../components/useAction.jsx'
import { formatIstDateTime, istDate } from '../../utils/format.js'

export function Blocks({ id, office, run, busy }) {
  const blocks = useApi(['blocks', id], `/vehicles/${id}/blocks`)
  const [day, setDay] = useState('')
  const [until, setUntil] = useState('')
  const [from, setFrom] = useState('')
  const [to, setTo] = useState('')
  const [reason, setReason] = useState('')
  const last = until && until > day ? until : day
  const sameDay = last === day
  const upcoming = (blocks.data?.items ?? []).filter((b) => new Date(b.data.ends_at) > new Date())

  return (
    <Panel title="Maintenance blocks" description="Times this vehicle cannot be booked">
      {office && (
        <form
          className="stack-form"
          onSubmit={(e) => {
            e.preventDefault()
            if (!window.confirm('Block this time? Lessons in it move to another car.')) return
            run({
              path: `/vehicles/${id}/blocks`,
              body: { starts_at: `${day}T${from}:00+05:30`, ends_at: `${last}T${to}:00+05:30`, reason },
              done: 'Vehicle blocked.',
              then: () => { setUntil(''); setFrom(''); setTo(''); setReason('') },
            })
          }}
        >
          <CalendarField label="Date" required min={istDate()} value={day} onChange={setDay} />
          <CalendarField label="Last day (if more than one)" min={day || istDate()} value={until} onChange={setUntil} />
          <label className="field"><span>From (IST)</span><input required type="time" value={from} onChange={(e) => setFrom(e.target.value)} /></label>
          <label className="field"><span>To (IST)</span><input
              required
              type="time"
              value={to}
              onChange={(e) => setTo(e.target.value)}
              ref={(input) => input?.setCustomValidity(sameDay && from && to && to <= from ? 'End after the start time.' : '')}
            /></label>
          <label className="field"><span>Reason</span><input required maxLength={250} pattern=".*\S.*" value={reason} onChange={(e) => setReason(e.target.value)} /></label>
          <Button type="submit" variant="primary" disabled={busy}>Block time</Button>
        </form>
      )}
      {blocks.isPending && <Feedback title="Loading blocks…" busy />}
      {blocks.isError && <Feedback title="Couldn’t load blocks" action="Try again" onAction={() => blocks.refetch()}>{blocks.error.message}</Feedback>}
      {blocks.data && !upcoming.length && <p className="attention-action">No upcoming blocks.</p>}
      {upcoming.map((b) => (
        <div className="booking" key={b.id}>
          <p>{b.data.reason}</p>
          <small>{formatIstDateTime(b.data.starts_at)} to {formatIstDateTime(b.data.ends_at)}</small>
          {office && (
            <Button
              disabled={busy}
              onClick={() => {
                if (!window.confirm('Remove this block? Lessons already moved or flagged stay as they are.')) return
                run({ path: `/vehicles/${id}/blocks/${b.id}/cancel`, done: 'Block removed.' })
              }}
            >
              Remove block
            </Button>
          )}
        </div>
      ))}
    </Panel>
  )
}
