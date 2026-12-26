import { StatusBadge } from '../../components/StatusBadge.jsx'

export const STAGE = { learner_licence: "Learner's licence", booked: 'Test booked', passed: 'Passed', failed: 'Failed — retest needed' }

// Expired, 1d, 7d or 30d. Nothing when the licence has longer left or the test is passed.
export function LicenceBadge({ licence }) {
  const level = licence?.alert_level
  if (!level) return null
  return <StatusBadge tone={level === '30d' ? 'neutral' : 'warn'}>{level === 'expired' ? 'Expired' : level}</StatusBadge>
}
