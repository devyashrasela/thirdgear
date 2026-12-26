import { StatusBadge } from '../../components/StatusBadge.jsx'
import { formatIstDate } from '../../utils/format.js'

// Overdue and coming up look different, and today is not "in 0 days".
export function DueBadge({ due }) {
  const { what, date, days } = due
  const text = days < 0
    ? `${what} overdue since ${formatIstDate(date)}`
    : days === 0
      ? `${what} due today`
      : `${what} due in ${days} ${days === 1 ? 'day' : 'days'}`
  return <StatusBadge tone={days < 0 ? 'danger' : 'warn'}>{text}</StatusBadge>
}
