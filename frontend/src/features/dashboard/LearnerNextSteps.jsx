import { NextSteps } from '../../components/NextSteps.jsx'
import { useApi } from '../../components/useAction.jsx'
import { learnerSteps } from '../enrollment/enrolmentSteps.js'

export function LearnerNextSteps() {
  const profile = useApi(['me', 'profile'], '/me/profile')
  const enrollments = useApi(['me', 'enrollments'], '/me/enrollments')
  const wishes = useApi(['preferences', '/me/preferences'], '/me/preferences')
  if (!profile.data || !enrollments.data || !wishes.data) return null
  return (
    <NextSteps
      title="What to do next"
      steps={learnerSteps({ learner: profile.data, enrollments: enrollments.data.items, preferences: wishes.data.preferences })}
    />
  )
}
