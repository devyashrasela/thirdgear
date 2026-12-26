import { useState } from 'react'
import { Button } from '../../components/Button.jsx'
import { Panel } from '../../components/Panel.jsx'
import { useAction, useApi } from '../../components/useAction.jsx'

export function EnrolAndLogin({ learnerId }) {
  const courses = useApi(['courses'], '/courses')
  const action = useAction()
  const [courseId, setCourseId] = useState('')
  const [email, setEmail] = useState('')
  const [password, setPassword] = useState('')

  return (
    <Panel title="Join a course and sign-in" description="Uses the details already on file">
      {action.notices}
      <form
        className="stack-form"
        onSubmit={(e) => {
          e.preventDefault()
          action.run({ path: `/learners/${learnerId}/enrol`, body: { course_id: courseId }, done: 'Enrolled and billed.' })
        }}
      >
        <label className="field">
          <span>Course</span>
          <select required value={courseId} onChange={(e) => setCourseId(e.target.value)}>
            <option value="">Choose…</option>
            {(courses.data?.items ?? []).map((c) => <option key={c.id} value={c.id}>{c.name} ({c.vehicle_class})</option>)}
          </select>
        </label>
        <Button type="submit" variant="primary" disabled={action.busy}>Enrol</Button>
      </form>
      <form
        className="stack-form"
        onSubmit={(e) => {
          e.preventDefault()
          action.run({ path: `/learners/${learnerId}/account`, body: { email, password }, done: 'Sign-in created. The learner can now sign the form on their phone.', then: () => { setEmail(''); setPassword('') } })
        }}
      >
        <label className="field"><span>Learner email</span><input type="email" required value={email} onChange={(e) => setEmail(e.target.value)} /></label>
        <label className="field"><span>Temporary password</span><input type="password" required minLength={10} value={password} onChange={(e) => setPassword(e.target.value)} /></label>
        <Button type="submit" disabled={action.busy}>Create sign-in</Button>
      </form>
    </Panel>
  )
}
