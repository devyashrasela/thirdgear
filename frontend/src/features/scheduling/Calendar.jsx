import { ChevronLeft, ChevronRight } from 'lucide-react'
import { formatIstTime, istDate } from '../../utils/format.js'
import {
  CLOSES, HOURS, OPENS, addDays, clock, dayNumber, dayOf, inLanes, isShown, longDate, minutesOf, shortDate, tone, usePhone, weekOf, weekdayName,
} from './calendar.js'
import './calendar.css'

const HOUR_HEIGHT = 78
const top = (minutes) => ((minutes - OPENS * 60) / 60) * HOUR_HEIGHT
const KIND = { trial: 'Trial', test: 'Driving test', extra: 'Extra' }

// Who matters depends on whose calendar it is: a learner looks for the instructor.
const titleOf = (booking, role) => (role === 'learner' ? booking.instructor_name : booking.learner_name)

function describe(booking, role) {
  return [
    `${formatIstTime(booking.starts_at)} to ${formatIstTime(booking.ends_at)}`,
    titleOf(booking, role),
    role !== 'learner' && `with ${booking.instructor_name}`,
    booking.vehicle_label,
    KIND[booking.kind],
    booking.status === 'needs_reassignment' && 'needs a car or instructor',
    booking.status === 'proposed' && 'proposed, not booked yet',
  ].filter(Boolean).join(', ')
}

function Lesson({ booking, role, onOpen, style, showInstructor }) {
  const details = [showInstructor && role !== 'learner' && booking.instructor_name, booking.vehicle_label, KIND[booking.kind]]
  return (
    <button
      type="button"
      className={`cal-lesson cal-${tone(booking)}`}
      style={style}
      aria-label={describe(booking, role)}
      disabled={booking.status === 'proposed'}
      onClick={() => onOpen(booking)}
    >
      <strong>{titleOf(booking, role)}</strong>
      <small>{formatIstTime(booking.starts_at)} · {details.filter(Boolean).join(' · ')}</small>
    </button>
  )
}

function NowLine({ day }) {
  const now = new Date().toISOString()
  const at = minutesOf(now)
  if (dayOf(now) !== day || at < OPENS * 60 || at > CLOSES * 60) return null
  return <span className="cal-now" style={{ top: top(at) }} aria-hidden="true" />
}

// Hours down the side; one column per instructor (a day) or per day (a week).
function TimeGrid({ columns, role, onOpen, onEmpty }) {
  return (
    <div className="cal-scroll">
      <div className="cal-grid" style={{ '--columns': columns.length }}>
        <div className="cal-corner" />
        {columns.map((column) => (
          <div key={column.key} className={`cal-head${column.current ? ' cal-current' : ''}`}>
            <strong>{column.title}</strong>
            <small>{column.away ? 'On leave' : column.note}</small>
          </div>
        ))}
        <div className="cal-hours" aria-hidden="true">
          {HOURS.map((hour) => <span key={hour} style={{ top: top(hour * 60) }}>{clock(hour * 60)}</span>)}
        </div>
        {columns.map((column) => (
          <div key={column.key} className={`cal-column${column.away ? ' cal-away' : ''}`} style={{ height: HOURS.length * HOUR_HEIGHT, backgroundSize: `100% ${HOUR_HEIGHT}px` }}>
            {column.closed?.map(([from, to]) => (
              <span key={from} className="cal-closed" style={{ top: top(from), height: top(to) - top(from) }} />
            ))}
            {onEmpty && !column.away && column.day >= istDate() && HOURS.map((hour) => (
              <button
                key={hour}
                type="button"
                tabIndex={-1}
                className="cal-empty"
                style={{ top: top(hour * 60), height: HOUR_HEIGHT }}
                aria-label={`Book ${column.title} at ${clock(hour * 60)}`}
                onClick={() => onEmpty({ day: column.day, time: clock(hour * 60), instructorId: column.instructorId })}
              />
            ))}
            {inLanes(column.items).map(({ booking, start, end, lane, lanes }) => (
              <Lesson
                key={booking.id}
                booking={booking}
                role={role}
                onOpen={onOpen}
                showInstructor={!column.instructorId}
                style={{
                  top: top(start) + 1,
                  height: Math.max(top(end) - top(start) - 2, 26),
                  left: `calc(${(lane / lanes) * 100}% + 2px)`,
                  width: `calc(${100 / lanes}% - 4px)`,
                }}
              />
            ))}
            <NowLine day={column.day} />
          </div>
        ))}
      </div>
    </div>
  )
}

// The whole school's week as a table: instructors down, days across.
function WeekTable({ days, instructors, items, leave, role, onOpen, onDay }) {
  return (
    <div className="cal-scroll">
      <table className="cal-table">
        <thead>
          <tr>
            <th scope="col">Instructor</th>
            {days.map((day) => (
              <th key={day} scope="col" className={day === istDate() ? 'cal-current' : undefined}>
                <button type="button" onClick={() => onDay(day)}>{weekdayName(day)} {shortDate(day)}</button>
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {instructors.map((teacher) => (
            <tr key={teacher.id}>
              <th scope="row">{teacher.name}</th>
              {days.map((day) => {
                const lessons = items.filter((b) => b.instructor_id === teacher.id && dayOf(b.starts_at) === day)
                const away = leave.some((l) => l.instructor_id === teacher.id && l.date === day)
                return (
                  <td key={day} className={away ? 'cal-away' : undefined}>
                    {away && <small>On leave</small>}
                    {lessons.map((b) => (
                      <button
                        key={b.id}
                        type="button"
                        className={`cal-chip cal-${tone(b)}`}
                        disabled={b.status === 'proposed'}
                        aria-label={describe(b, role)}
                        onClick={() => onOpen(b)}
                      >
                        <time>{formatIstTime(b.starts_at)}</time> {b.learner_name}
                      </button>
                    ))}
                  </td>
                )
              })}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  )
}

// A phone shows one day at a time, with the week above it.
function PhoneDay({ day, days, items, role, onOpen, onDay, onEmpty, away, instructorId }) {
  const today = items.filter((b) => dayOf(b.starts_at) === day)
  const hours = HOURS.filter((hour) => {
    // Quiet hours at both ends are left out, but a day always shows its working middle.
    const busy = today.map((b) => Math.floor(minutesOf(b.starts_at) / 60))
    return hour >= Math.min(9, ...busy) && hour <= Math.max(17, ...busy)
  })
  return (
    <>
      <div className="cal-strip" role="group" aria-label="Choose a day">
        {days.map((d) => {
          const count = items.filter((b) => dayOf(b.starts_at) === d).length
          return (
            <button
              key={d}
              type="button"
              aria-pressed={d === day}
              className={d === istDate() ? 'cal-current' : undefined}
              aria-label={`${longDate(d)}, ${count} lesson${count === 1 ? '' : 's'}`}
              onClick={() => onDay(d)}
            >
              <small>{weekdayName(d)}</small>
              <strong>{dayNumber(d)}</strong>
              <span>{count || ''}</span>
            </button>
          )
        })}
      </div>
      {away && <p className="cal-note">On leave this day.</p>}
      <ol className="cal-agenda" aria-label={longDate(day)}>
        {hours.map((hour) => (
          <li key={hour}>
            <time>{clock(hour * 60)}</time>
            <div>
              {today.filter((b) => Math.floor(minutesOf(b.starts_at) / 60) === hour).map((b) => (
                <Lesson key={b.id} booking={b} role={role} onOpen={onOpen} showInstructor />
              ))}
              {onEmpty && !away && day >= istDate() && !today.some((b) => Math.floor(minutesOf(b.starts_at) / 60) === hour) && (
                <button type="button" className="cal-add" aria-label={`Book at ${clock(hour * 60)}`} onClick={() => onEmpty({ day, time: clock(hour * 60), instructorId })}>+ Book</button>
              )}
            </div>
          </li>
        ))}
      </ol>
    </>
  )
}

// Hours an instructor does not work, as [from, to] minutes.
function offShift(shifts = []) {
  const gaps = []
  let at = OPENS * 60
  for (const [from, to] of [...shifts].sort()) {
    const start = Number(from.slice(0, 2)) * 60 + Number(from.slice(3))
    if (start > at) gaps.push([at, start])
    at = Math.max(at, Number(to.slice(0, 2)) * 60 + Number(to.slice(3)))
  }
  if (at < CLOSES * 60) gaps.push([at, CLOSES * 60])
  return gaps
}

/* `instructors` turns on the whole-school layouts; without it this is one person's calendar. */
export function Calendar({ day, onDay, view, onView, items, leave = [], instructors, role, onOpen, onEmpty }) {
  const onPhone = usePhone()
  const days = weekOf(day)
  const shown = items.filter(isShown)
  const step = onPhone || view === 'week' ? 7 : 1
  const awayOn = (id, d) => leave.some((l) => l.instructor_id === id && l.date === d)
  const many = instructors?.length > 1

  let body
  if (onPhone) {
    body = (
      <PhoneDay day={day} days={days} items={shown} role={role} onOpen={onOpen} onDay={onDay} onEmpty={onEmpty}
        instructorId={instructors?.length === 1 ? instructors[0].id : undefined}
        away={instructors?.length === 1 && awayOn(instructors[0].id, day)} />
    )
  } else if (view === 'week' && many) {
    body = <WeekTable days={days} instructors={instructors} items={shown} leave={leave} role={role} onOpen={onOpen} onDay={(d) => { onDay(d); onView('day') }} />
  } else if (view === 'week' || !instructors) {
    const only = instructors?.[0]
    body = (
      <TimeGrid role={role} onOpen={onOpen} onEmpty={onEmpty} columns={(view === 'week' ? days : [day]).map((d) => ({
        key: d,
        day: d,
        instructorId: only?.id,
        title: `${weekdayName(d)} ${shortDate(d)}`,
        current: d === istDate(),
        away: only && awayOn(only.id, d),
        closed: only && offShift(only.shifts),
        items: shown.filter((b) => dayOf(b.starts_at) === d),
      }))} />
    )
  } else {
    body = (
      <TimeGrid role={role} onOpen={onOpen} onEmpty={onEmpty} columns={instructors.map((t) => {
        const mine = shown.filter((b) => b.instructor_id === t.id && dayOf(b.starts_at) === day)
        return {
          key: t.id,
          day,
          instructorId: t.id,
          title: t.name,
          note: `${mine.length} lesson${mine.length === 1 ? '' : 's'}`,
          away: awayOn(t.id, day),
          closed: offShift(t.shifts),
          items: mine,
        }
      })} />
    )
  }

  return (
    <section className="calendar-board" aria-label="Lesson calendar">
      <header className="cal-bar">
        <div className="cal-steps">
          <button type="button" className="icon-button" aria-label={step === 7 ? 'Previous week' : 'Previous day'} onClick={() => onDay(addDays(day, -step))}><ChevronLeft size={18} aria-hidden="true" /></button>
          <button type="button" className="button button-secondary" onClick={() => onDay(istDate())}>Today</button>
          <button type="button" className="icon-button" aria-label={step === 7 ? 'Next week' : 'Next day'} onClick={() => onDay(addDays(day, step))}><ChevronRight size={18} aria-hidden="true" /></button>
        </div>
        <h2 aria-live="polite">{onPhone || view === 'day' ? longDate(day) : `${shortDate(days[0])} to ${shortDate(days[6])}`}</h2>
        {!onPhone && (
          <div className="filter" role="group" aria-label="Calendar view">
            {['day', 'week'].map((v) => (
              <button key={v} type="button" aria-pressed={view === v} onClick={() => onView(v)}>{v === 'day' ? 'Day' : 'Week'}</button>
            ))}
          </div>
        )}
      </header>
      {body}
    </section>
  )
}
