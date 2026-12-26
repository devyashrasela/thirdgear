import { useState } from 'react'
import { Link } from 'react-router-dom'
import { Button } from '../../components/Button.jsx'
import { Feedback } from '../../components/Feedback.jsx'
import { Panel } from '../../components/Panel.jsx'
import { useAction, useApi } from '../../components/useAction.jsx'
import { formatIstDateTime } from '../../utils/format.js'

const DAYS = ['Monday', 'Tuesday', 'Wednesday', 'Thursday', 'Friday', 'Saturday', 'Sunday']
const TRIGGERS = { manual: 'run from the desk', weekly: 'weekly run', new_learner: 'for one learner' }

const count = (n, what = 'lesson') => `${n} ${what}${n === 1 ? '' : 's'}`

function List({ title, items, children }) {
  if (!items?.length) return null
  return (
    <div>
      <h3>{title}</h3>
      <ul>{items.map((item, i) => <li key={i}>{children(item)}</li>)}</ul>
    </div>
  )
}

function Report({ report, onOffer }) {
  return (
    <div className="run-columns">
      <List title={`${report.preview ? 'Will repair' : 'Repaired'} ${count(report.repaired.length)}`} items={report.repaired}>
        {(l) => <>{l.learner_name}: {l.was !== l.starts_at && <>moves from {formatIstDateTime(l.was)} to </>}{formatIstDateTime(l.starts_at)} with {l.instructor_name}, {l.vehicle_label}</>}
      </List>
      <List title={`${report.preview ? 'Will book' : 'Booked'} ${count(report.lessons.length)}`} items={report.lessons}>
        {(l) => <>{formatIstDateTime(l.starts_at)}: {l.learner_name} with {l.instructor_name}, {l.vehicle_label}</>}
      </List>
      <List title="Could not repair" items={report.not_repaired}>
        {(l) => <>{l.learner_name}, {formatIstDateTime(l.starts_at)}. Nobody is free then; move it from the calendar.</>}
      </List>
      <List title="Could not place" items={report.unplaced}>
        {(u) => (
          <>
            {u.learner_name}: {count(u.missing)} short. {u.reason}{' '}
            {u.suggestion && (
              <button type="button" className="lesson-link" onClick={() => onOffer(u.suggestion)}>
                Offer {formatIstDateTime(u.suggestion.starts_at)}
              </button>
            )}
          </>
        )}
      </List>
      <List title="Not booked automatically" items={report.not_set_up}>
        {(n) => <><Link className="lesson-link" to={`/app/learners/${n.learner_id}`}>{n.learner_name}</Link>: {n.reason}</>}
      </List>
      <List title="Please phone: no login" items={report.unreachable}>{(name) => name}</List>
    </div>
  )
}

function Settings() {
  const query = useApi(['schedule-settings'], '/schedule/settings')
  const action = useAction()
  const [draft, setDraft] = useState(null)
  const value = draft ?? query.data
  if (query.isError) return <Feedback title="Couldn’t load the settings" action="Retry" onAction={() => query.refetch()} />
  if (!value) return <Feedback title="Loading settings…" busy />
  const set = (field, next) => setDraft({ ...value, [field]: next })
  const number = (field, label, min, max) => (
    <label className="field flex-1">
      <span>{label}</span>
      <input type="number" required min={min} max={max} value={value[field]} onChange={(e) => set(field, e.target.value === '' ? '' : Number(e.target.value))} />
    </label>
  )

  return (
    <form
      className="stack-form"
      onSubmit={(e) => {
        e.preventDefault()
        action.run({ path: '/schedule/settings', method: 'PUT', body: value, done: 'Settings saved.', then: () => setDraft(null) })
      }}
    >
      {action.notices}
      <label className="checkbox-field">
        <input type="checkbox" checked={value.weekly_enabled} onChange={(e) => set('weekly_enabled', e.target.checked)} />
        <span>Run automatically once a week</span>
      </label>
      <label className="checkbox-field">
        <input type="checkbox" checked={value.book_new_learners} onChange={(e) => set('book_new_learners', e.target.checked)} />
        <span>Book a learner as soon as they enrol or save their lesson times</span>
      </label>
      <div className="flex flex-wrap items-end gap-2">
        <label className="field flex-1">
          <span>Every</span>
          <select value={value.weekday} onChange={(e) => set('weekday', Number(e.target.value))}>
            {DAYS.map((label, day) => <option key={label} value={day}>{label}</option>)}
          </select>
        </label>
        <label className="field flex-1">
          <span>at (IST)</span>
          <input type="time" required value={value.run_at} onChange={(e) => set('run_at', e.target.value)} />
        </label>
        {number('horizon_days', 'Days to fill ahead', 1, 28)}
        {number('max_daily_lessons', 'Most lessons a day per instructor', 1, 20)}
        {number('travel_minutes', 'Minutes to reach a pickup', 0, 60)}
      </div>
      <fieldset className="text-[13px]">
        <legend className="mb-2 font-medium">School days</legend>
        <div className="flex flex-wrap gap-x-4 gap-y-2">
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
      <div><Button type="submit" disabled={action.busy || !value.working_days.length}>Save settings</Button></div>
    </form>
  )
}

// `report` lives in the page, so the calendar can draw what a preview proposes.
export function AutoScheduler({ report, onReport, onOffer }) {
  const runs = useApi(['schedule-runs'], '/schedule/runs')
  const action = useAction()
  const [settingsOpen, setSettingsOpen] = useState(false)
  const last = runs.data?.items[0]
  const changes = report ? report.lessons.length + report.repaired.length : 0

  return (
    <Panel
      title="Automatic scheduling"
      description={last ? `Last run: ${TRIGGERS[last.trigger]}, ${formatIstDateTime(last.created_at)}, ${count(last.booked)} booked` : 'Not run yet'}
      actions={<Button onClick={() => setSettingsOpen(!settingsOpen)}>{settingsOpen ? 'Hide settings' : 'Settings'}</Button>}
    >
      {settingsOpen && <Settings />}
      <div className="stack-form">
        {action.notices}
        <p className="text-[13px]">Repairs lessons without a car or instructor, then fills free times around learners’ saved days and hours. Lessons already booked stay where they are.</p>
        <div className="dashboard-actions">
          <Button variant={report?.preview && changes ? 'secondary' : 'primary'} disabled={action.busy} onClick={() => action.run({ path: '/schedule/preview', then: onReport })}>
            {action.busy ? 'Working…' : report ? 'Preview again' : 'Preview the schedule'}
          </Button>
          {report?.preview && changes > 0 && (
            <Button variant="primary" disabled={action.busy} onClick={() => action.run({ path: '/schedule/runs', done: 'Schedule saved. Learners and instructors with a login have been notified.', then: onReport })}>
              Confirm {count(changes)}
            </Button>
          )}
        </div>
        {report?.preview && <p role="status">{changes ? 'Nothing is booked yet. Proposed lessons are dashed on the calendar.' : 'Nothing to change right now.'}</p>}
        {report && <Report report={report} onOffer={onOffer} />}
      </div>
    </Panel>
  )
}
