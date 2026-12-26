import { formatIstDate } from '../../utils/format.js'

// Shown to the learner from 30 days before expiry, and after it.
export function LicenceAlert({ licence }) {
  if (!licence?.alert_level) return null
  const { days_remaining: days, data } = licence
  const when = days < 0 ? 'expired' : days === 0 ? 'expires today' : `expires in ${days} day${days === 1 ? '' : 's'}`

  return (
    <p className="form-error" role="alert">
      Your learner&apos;s licence {when} ({formatIstDate(data.expires_on)}). Ask reception about {days < 0 ? 'applying again' : 'your test date'}.
    </p>
  )
}
