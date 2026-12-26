import { formatIstDateTime } from '../../utils/format.js'

const DAYS = ['Monday', 'Tuesday', 'Wednesday', 'Thursday', 'Friday', 'Saturday', 'Sunday']
const lessons = (n) => `${n} lesson${n === 1 ? '' : 's'}`

const TITLES = {
  full: 'No lesson could be booked',
  up_to_date: 'The coming week is already booked',
  closed_days: 'The school is closed on those days',
  no_lessons_left: 'No course lessons left to book',
  no_times: 'Lesson times are still needed',
  opted_out: 'Automatic booking is off',
  switched_off: 'The school is not booking lessons automatically',
  failed: 'Lessons could not be booked just now',
}

const NEXT = {
  full: 'Choose more days or a wider time range and save again, or book a lesson by hand.',
  closed_days: 'Choose at least one other day and save again.',
  no_lessons_left: 'Lessons are booked here as soon as a course is joined.',
  no_times: 'Save the days and times that suit, and lessons are booked straight away.',
  opted_out: 'Tick “Book lessons automatically at these times” and save, or book each lesson by hand.',
  switched_off: 'Book lessons by hand. The office can turn it on under Schedule, Auto-schedule, Settings.',
  failed: 'Everything else was saved. Save the lesson times again to retry.',
}

// What automatic booking did after an enrolment or a change of lesson times.
export function ScheduleOutcome({ schedule, actions }) {
  if (!schedule) return null
  const { status, booked, missing, reason, suggestion, closed_days: closed } = schedule
  return (
    <div className={`schedule-outcome${status === 'booked' || status === 'up_to_date' ? ' is-ok' : ''}`} role="status">
      <strong>{status === 'booked' ? `${lessons(booked)} booked` : TITLES[status]}</strong>
      {status === 'booked' && (
        <ul>
          {schedule.lessons.map((l) => <li key={l.starts_at}>{formatIstDateTime(l.starts_at)} with {l.instructor_name}, {l.vehicle_label}</li>)}
        </ul>
      )}
      {missing > 0 && <p>{status === 'booked' && `${missing} more could not be placed. `}{reason}</p>}
      {suggestion && <p>Nearest free time: {formatIstDateTime(suggestion.starts_at)} with {suggestion.instructor_name}.</p>}
      {closed.length > 0 && status !== 'closed_days' && <p>The school is closed on {closed.map((day) => DAYS[day]).join(' and ')}.</p>}
      {NEXT[status] && <p>{NEXT[status]}</p>}
      {actions}
    </div>
  )
}
