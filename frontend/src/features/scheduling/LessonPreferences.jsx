import { useState } from 'react'
import { Button } from '../../components/Button.jsx'
import { Feedback } from '../../components/Feedback.jsx'
import { Panel } from '../../components/Panel.jsx'
import { useAction, useApi } from '../../components/useAction.jsx'
import { EMPTY_PREFERENCES, PreferenceFields, preferenceProblem } from './PreferenceFields.jsx'

// `base` is `/me` for a learner, or `/learners/{id}` for the office.
export function LessonPreferences({ base, actions }) {
  const path = `${base}/preferences`
  const query = useApi(['preferences', path], path)
  const action = useAction()
  // Only what has been edited; until then the form follows the saved record.
  const [draft, setDraft] = useState(null)
  const [problem, setProblem] = useState('')
  const saved = query.data?.preferences
  const value = draft ?? saved ?? EMPTY_PREFERENCES

  function save(e) {
    e.preventDefault()
    const found = preferenceProblem(value)
    setProblem(found)
    if (!found) {
      action.run({ path, method: 'PUT', body: value, done: value.auto_schedule ? 'Lesson times saved. Matching lessons, if any are free, will appear on the schedule shortly.' : 'Lesson times saved.', then: () => setDraft(null) })
    }
  }

  return (
    <Panel title="Lesson times" description={saved ? 'Days, hours and instructor choice' : 'Not filled in yet'} actions={actions}>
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
        </form>
      )}
    </Panel>
  )
}
