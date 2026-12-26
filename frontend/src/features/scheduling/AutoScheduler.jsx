import { useEffect, useId, useRef, useState } from 'react'
import { useQuery } from '@tanstack/react-query'
import { apiRequest } from '../../api/client.js'
import { Button } from '../../components/Button.jsx'
import { useAction, useApi } from '../../components/useAction.jsx'
import { formatIstDateTime } from '../../utils/format.js'
import { useAuth } from '../auth/authContext.jsx'

const DAYS = ['Monday', 'Tuesday', 'Wednesday', 'Thursday', 'Friday', 'Saturday', 'Sunday']

const count = (n, what = 'lesson') => `${n} ${what}${n === 1 ? '' : 's'}`

function Popup({ title, onClose, wide, children }) {
  const dialog = useRef(null)
  const heading = useId()
  useEffect(() => {
    if (!dialog.current.open) dialog.current.showModal()
  }, [])
  return (
    // Escape is handled here so that React, not the browser, closes the pop-up.
    <dialog ref={dialog} className={wide ? 'popup popup-wide' : 'popup'} aria-labelledby={heading}
      onCancel={(e) => { e.preventDefault(); onClose() }}>
      <h2 id={heading}>{title}</h2>
      {children}
    </dialog>
  )
}

function Settings({ onBack }) {
  const query = useApi(['schedule-settings'], '/schedule/settings')
  const action = useAction()
  const [draft, setDraft] = useState(null)
  const value = draft ?? query.data
  if (!value) {
    return (
      <Popup title="Scheduling settings" onClose={onBack} wide>
        <p>{query.isError ? 'Couldn’t load the settings.' : 'Loading…'}</p>
        <div className="popup-actions">
          <Button onClick={onBack}>Cancel</Button>
          {query.isError && <Button variant="primary" onClick={() => query.refetch()}>Try again</Button>}
        </div>
      </Popup>
    )
  }
  const set = (field, next) => setDraft({ ...value, [field]: next })
  const number = (field, label, min, max) => (
    <label className="field">
      <span>{label}</span>
      <input type="number" required min={min} max={max} value={value[field]} onChange={(e) => set(field, e.target.value === '' ? '' : Number(e.target.value))} />
    </label>
  )
  const toggle = (field, label) => (
    <label className="checkbox-field">
      <input type="checkbox" checked={value[field]} onChange={(e) => set(field, e.target.checked)} />
      <span>{label}</span>
    </label>
  )

  return (
    <Popup title="Scheduling settings" onClose={onBack} wide>
      <form
        className="popup-form"
        onSubmit={(e) => {
          e.preventDefault()
          action.run({ path: '/schedule/settings', method: 'PUT', body: value, then: onBack })
        }}
      >
        {action.notices}
        {toggle('weekly_enabled', 'Run automatically once a week')}
        {toggle('book_new_learners', 'Book a learner as soon as they enrol or save lesson times')}
        <div className="popup-grid popup-grid-two">
          <label className="field">
            <span>Day</span>
            <select value={value.weekday} onChange={(e) => set('weekday', Number(e.target.value))}>
              {DAYS.map((label, day) => <option key={label} value={day}>{label}</option>)}
            </select>
          </label>
          <label className="field">
            <span>Time (IST)</span>
            <input type="time" required value={value.run_at} onChange={(e) => set('run_at', e.target.value)} />
          </label>
        </div>
        <div className="popup-grid">
          {number('horizon_days', 'Days ahead', 1, 28)}
          {number('max_daily_lessons', 'Lessons a day', 1, 20)}
          {number('travel_minutes', 'Pickup travel (min)', 0, 60)}
        </div>
        <fieldset>
          <legend>School days</legend>
          <div className="popup-days">
            {DAYS.map((label, day) => (
              <label className="checkbox-field" key={label}>
                <input
                  type="checkbox"
                  checked={value.working_days.includes(day)}
                  onChange={() => set('working_days', value.working_days.includes(day) ? value.working_days.filter((d) => d !== day) : [...value.working_days, day].sort())}
                />
                <span>{label.slice(0, 3)}</span>
              </label>
            ))}
          </div>
        </fieldset>
        <div className="popup-actions">
          <Button onClick={onBack}>Cancel</Button>
          <Button variant="primary" type="submit" disabled={action.busy || !value.working_days.length}>{action.busy ? 'Saving…' : 'Save'}</Button>
        </div>
      </form>
    </Popup>
  )
}

// What the office has to act on after a run.
function followUps(report) {
  return report.unplaced.length + report.not_repaired.length + report.unreachable.length
}

function Outcome({ report, onClose, onOffer }) {
  return (
    <Popup title={`${count(report.booked)} booked`} onClose={onClose}>
      <ul className="popup-list">
        {report.not_repaired.map((l) => (
          <li key={`${l.learner_id}${l.starts_at}`}>{l.learner_name}, {formatIstDateTime(l.starts_at)}: nobody is free. Move it from the calendar.</li>
        ))}
        {report.unplaced.map((u) => (
          <li key={u.learner_id}>
            {u.learner_name}: {count(u.missing)} short. {u.reason}{' '}
            {u.suggestion && (
              <button type="button" className="lesson-link" onClick={() => onOffer(u.suggestion)}>
                Offer {formatIstDateTime(u.suggestion.starts_at)}
              </button>
            )}
          </li>
        ))}
        {report.unreachable.length > 0 && <li>Please phone (no login): {report.unreachable.join(', ')}.</li>}
      </ul>
      <div className="popup-actions"><Button variant="primary" onClick={onClose}>Close</Button></div>
    </Popup>
  )
}

// Asks before booking. `onPreview` lets the calendar draw what would be booked.
export function AutoScheduler({ onPreview, onBooked, onClose, onOffer }) {
  const { token } = useAuth()
  const action = useAction()
  const [settings, setSettings] = useState(false)
  const [outcome, setOutcome] = useState(null)
  // Writes nothing. Saving the settings invalidates it, so the counts are worked out again.
  const preview = useQuery({
    queryKey: ['schedule-preview'],
    queryFn: () => apiRequest('/schedule/preview', { method: 'POST', token }),
    enabled: !outcome,
    gcTime: 0,
  })
  const report = preview.data
  const shown = settings || outcome || preview.isFetching ? null : report

  useEffect(() => {
    onPreview(shown ?? null)
  }, [shown]) // eslint-disable-line react-hooks/exhaustive-deps

  if (outcome) return <Outcome report={outcome} onClose={onClose} onOffer={onOffer} />
  if (settings) return <Settings onBack={() => setSettings(false)} />

  const booking = report?.lessons.length ?? 0
  const repairing = report?.repaired.length ?? 0
  const waiting = report?.not_set_up.length ?? 0
  const short = (report?.unplaced.length ?? 0) + (report?.not_repaired.length ?? 0)
  const changes = booking + repairing

  let title = 'Checking…'
  if (preview.isError) title = 'Couldn’t check the schedule'
  else if (report && !preview.isFetching) {
    if (!changes) title = 'Nothing to book'
    else if (!booking) title = `Fix ${count(repairing)}?`
    else title = `Book ${count(booking)}${repairing ? ` and fix ${repairing}` : ''}?`
  }
  const ready = report && !preview.isFetching && !preview.isError

  const confirm = () => action.run({
    path: '/schedule/runs',
    then: (result) => {
      if (followUps(result)) setOutcome(result)
      else {
        onBooked(`${count(result.booked)} booked${result.repaired.length ? `, ${result.repaired.length} fixed` : ''}.`)
        onClose()
      }
    },
  })

  return (
    <Popup title={title} onClose={onClose}>
      {action.notices}
      {preview.isError && <p>{preview.error.message}</p>}
      {ready && changes > 0 && <p>Learners are notified straight away.</p>}
      {ready && short > 0 && <p>{short} cannot be placed.</p>}
      {ready && waiting > 0 && <p>{count(waiting, 'learner')} {waiting === 1 ? 'has' : 'have'} no automatic booking set up.{!changes && ' Add their lesson times on their learner page.'}</p>}
      {ready && !changes && !short && !waiting && <p>Everyone is already booked.</p>}
      <div className="popup-actions">
        <button type="button" className="popup-link" onClick={() => { action.clear(); setSettings(true) }}>Settings</button>
        <Button onClick={onClose} disabled={action.busy}>Cancel</Button>
        {preview.isError && <Button variant="primary" onClick={() => preview.refetch()}>Try again</Button>}
        {!preview.isError && <Button variant="primary" disabled={action.busy || !ready || !changes} onClick={confirm}>{action.busy ? 'Booking…' : 'Run scheduling'}</Button>}
      </div>
    </Popup>
  )
}
