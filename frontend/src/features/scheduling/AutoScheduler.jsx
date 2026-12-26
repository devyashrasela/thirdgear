import { useState } from 'react'
import { Button } from '../../components/Button.jsx'
import { Feedback } from '../../components/Feedback.jsx'
import { Panel } from '../../components/Panel.jsx'
import { useAction, useApi } from '../../components/useAction.jsx'
import { formatIstDateTime } from '../../utils/format.js'

const DAYS = ['Monday', 'Tuesday', 'Wednesday', 'Thursday', 'Friday', 'Saturday', 'Sunday']
const TRIGGERS = { manual: 'Run from the desk', weekly: 'Weekly run', new_learner: 'New learner' }

const count = (n) => `${n} lesson${n === 1 ? '' : 's'}`

function Report({ report }) {
  return (
    <>
      {report.lessons.length > 0 && (
        <ul className="max-h-60 overflow-auto text-[13px]">
          {report.lessons.map((l) => (
            <li key={`${l.starts_at}${l.learner_name}`} className="py-1">
              {formatIstDateTime(l.starts_at)} · {l.learner_name} with {l.instructor_name} · {l.vehicle_label}
            </li>
          ))}
        </ul>
      )}
      {report.unplaced.map((u, i) => (
        <p key={i} className="form-error">No free time for {count(u.missing)} for {u.learner_name}.</p>
      ))}
      {report.unreachable.length > 0 && (
        <p className="text-[13px]">No login, so please phone: {report.unreachable.join(', ')}.</p>
      )}
    </>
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
        <span>Book automatically once a week</span>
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
      </div>
      <label className="field">
        <span>Days to fill ahead</span>
        <input type="number" required min="1" max="28" value={value.horizon_days} onChange={(e) => set('horizon_days', Number(e.target.value))} />
      </label>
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
      <label className="checkbox-field">
        <input type="checkbox" checked={value.book_new_learners} onChange={(e) => set('book_new_learners', e.target.checked)} />
        <span>Book a new learner as soon as they enrol</span>
      </label>
      <Button type="submit" disabled={action.busy || !value.working_days.length}>Save settings</Button>
    </form>
  )
}

export function AutoScheduler() {
  const runs = useApi(['schedule-runs'], '/schedule/runs')
  const action = useAction()
  const [preview, setPreview] = useState(null)
  const [settingsOpen, setSettingsOpen] = useState(false)
  const last = runs.data?.items[0]

  return (
    <Panel title="Automatic scheduling" description="For learners who allowed it on their lesson times">
      <div className="stack-form">
        {action.notices}
        <Button variant="primary" disabled={action.busy} onClick={() => action.run({ path: '/schedule/preview', then: setPreview })}>
          Preview the schedule
        </Button>
        {preview && (
          <>
            <p>{preview.booked ? `${count(preview.booked)} ${preview.done ? 'booked' : 'can be booked'}.` : 'Nothing to book right now.'}</p>
            <Report report={preview} />
            {preview.booked > 0 && !preview.done && (
              <Button
                disabled={action.busy}
                onClick={() => action.run({
                  path: '/schedule/runs',
                  then: (result) => setPreview({ ...result, done: true }),
                })}
              >
                Book these lessons
              </Button>
            )}
            {preview.done && preview.booked > 0 && <p className="form-success" role="status">Booked. Learners and instructors have a notice.</p>}
          </>
        )}
        {last && !preview && (
          <p className="text-[13px]">
            Last run: {TRIGGERS[last.trigger]}, {formatIstDateTime(last.created_at)}, {count(last.booked)} booked.
          </p>
        )}
        <button type="button" className="lesson-link" onClick={() => setSettingsOpen(!settingsOpen)}>
          {settingsOpen ? 'Hide settings' : 'Settings'}
        </button>
        {settingsOpen && <Settings />}
      </div>
    </Panel>
  )
}
