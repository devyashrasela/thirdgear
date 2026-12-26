import { useState } from 'react'
import { Button } from '../../components/Button.jsx'
import { Feedback } from '../../components/Feedback.jsx'
import { Panel } from '../../components/Panel.jsx'
import { useAction, useApi } from '../../components/useAction.jsx'
import { ScheduleOutcome } from './ScheduleOutcome.jsx'
import { EMPTY_PREFERENCES, PreferenceFields, preferenceProblem } from './PreferenceFields.jsx'

// `base` is `/me` for a learner, or `/learners/{id}` for the office.
// `next` is offered after saving, such as a link to the lessons.
export function LessonPreferences({ id, base, actions, next }) {
  const path = `${base}/preferences`
  const query = useApi(['preferences', path], path)
  const action = useAction()
  // Only what has been edited; until then the form follows the saved record.
  const [draft, setDraft] = useState(null)
  const [problem, setProblem] = useState('')
  const [schedule, setSchedule] = useState(null)
  const saved = query.data?.preferences
  const value = draft ?? saved ?? EMPTY_PREFERENCES

  function save(e) {
    e.preventDefault()
    const found = preferenceProblem(value)
    setProblem(found)
    if (!found) {
      setSchedule(null)
      action.run({ path, method: 'PUT', body: value, done: 'Lesson times saved.', then: (saved) => { setDraft(null); setSchedule(saved.schedule) } })
    }
  }

  return (
    <Panel id={id} title="Lesson times" description={saved ? 'Days, hours and instructor choice' : 'Not filled in yet'} actions={actions}>
      {query.isPending ? (
        <Feedback title="Loading lesson times…" busy />
      ) : query.isError ? (
        <Feedback title="Couldn’t load lesson times" action="Retry" onAction={() => query.refetch()} />
      ) : (
        <form className="stack-form" onSubmit={save} noValidate>
          {action.notices}
          {problem && <p className="form-error" role="alert">{problem}</p>}
          <PreferenceFields value={value} onChange={(next) => { setDraft(next); setProblem('') }} />
          <Button type="submit" variant="primary" disabled={action.busy}>
            {action.busy ? 'Saving…' : 'Save lesson times'}
          </Button>
          <ScheduleOutcome schedule={schedule} actions={next} />
        </form>
      )}
    </Panel>
  )
}
