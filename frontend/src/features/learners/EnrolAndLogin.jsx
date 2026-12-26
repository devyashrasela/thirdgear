import { SearchSelect } from '../../components/fields/SearchSelect.jsx'
import { useState } from 'react'
import { Button } from '../../components/Button.jsx'
import { Panel } from '../../components/Panel.jsx'
import { ScheduleOutcome } from '../scheduling/ScheduleOutcome.jsx'
import { useAction, useApi } from '../../components/useAction.jsx'

export function EnrolPanel({ learnerId }) {
  const courses = useApi(['courses'], '/courses')
  const action = useAction()
  const [courseId, setCourseId] = useState('')
  const [schedule, setSchedule] = useState(null)

  return (
    <Panel title="Join a course" description="Uses the details already on file">
      {action.notices}
      <form
        className="stack-form"
        onSubmit={(e) => {
          e.preventDefault()
          action.run({ path: `/learners/${learnerId}/enrol`, body: { course_id: courseId }, done: 'Enrolled and billed.', then: (saved) => { setCourseId(''); setSchedule(saved.schedule) } })
        }}
      >
        <SearchSelect label="Course" required value={courseId} onChange={setCourseId}>
          <option value="">Choose…</option>
          {(courses.data?.items ?? []).map((c) => <option key={c.id} value={c.id}>{c.name} ({c.vehicle_class})</option>)}
        </SearchSelect>
        <Button type="submit" variant="primary" disabled={action.busy}>Enrol</Button>
        <ScheduleOutcome schedule={schedule} />
      </form>
    </Panel>
  )
}

export function SignInPanel({ learnerId }) {
  const action = useAction()
  const [email, setEmail] = useState('')
  const [password, setPassword] = useState('')

  return (
    <Panel title="Learner sign-in" description="Lets the learner log in to book lessons and practise">
      {action.notices}
      <form
        className="stack-form"
        onSubmit={(e) => {
          e.preventDefault()
          action.run({ path: `/learners/${learnerId}/account`, body: { email, password }, done: 'Sign-in created. Give the learner this email and password.', then: () => { setEmail(''); setPassword('') } })
        }}
      >
        <label className="field"><span>Learner email</span><input type="email" required value={email} onChange={(e) => setEmail(e.target.value)} /></label>
        <label className="field"><span>Temporary password</span><input type="password" required minLength={10} value={password} onChange={(e) => setPassword(e.target.value)} /></label>
        <Button type="submit" disabled={action.busy}>Create sign-in</Button>
      </form>
    </Panel>
  )
}
