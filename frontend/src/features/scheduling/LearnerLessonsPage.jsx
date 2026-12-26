import { useEffect, useRef, useState } from 'react'
import { CalendarPlus, X } from 'lucide-react'
import { useSearchParams } from 'react-router-dom'
import { Button } from '../../components/Button.jsx'
import { Feedback, PageLoading } from '../../components/Feedback.jsx'
import { SearchSelect } from '../../components/fields/SearchSelect.jsx'
import { Panel } from '../../components/Panel.jsx'
import { SidePanel } from '../../components/SidePanel.jsx'
import { StatusBadge } from '../../components/StatusBadge.jsx'
import { useAction, useApi } from '../../components/useAction.jsx'
import { formatInr, formatIstDate, formatIstDateTime, formatIstTime, istDate } from '../../utils/format.js'
import { BookingCard, isActive } from './BookingCard.jsx'
import { Calendar } from './Calendar.jsx'
import { SlotPicker } from './SlotPicker.jsx'
import { dayOf } from './calendar.js'
import './lessons.css'

const KIND = { lesson: 'Lesson', extra: 'Extra lesson', trial: 'Trial lesson', test: 'Driving test' }
const STATUS = { complete: 'Completed', cancelled: 'Cancelled', late_cancelled: 'Cancelled late (counted)', scheduled: 'Scheduled' }

function CourseProgress({ course }) {
  const { total, consumed, reserved, remaining_unreserved: open } = course.credit_summary
  return (
    <article className="course-progress">
      <h2>{course.course}</h2>
      <p><strong>{consumed}</strong> of {total} lessons done</p>
      <progress max={total} value={consumed} aria-label={`${course.course}: ${consumed} of ${total} lessons done`} />
      <dl>
        <div><dt>Still to take</dt><dd>{Math.max(total - consumed, 0)}</dd></div>
        <div><dt>Booked</dt><dd>{reserved}</dd></div>
        <div><dt>Left to book</dt><dd>{Math.max(open, 0)}</dd></div>
      </dl>
    </article>
  )
}

function NextLesson({ booking }) {
  if (!booking) return <Feedback title="Nothing booked yet">Use “Book a lesson” to pick a time.</Feedback>
  return (
    <dl className="next-lesson">
      <div><dt>Date</dt><dd>{formatIstDate(booking.starts_at)}</dd></div>
      <div><dt>Time</dt><dd>{formatIstTime(booking.starts_at)} to {formatIstTime(booking.ends_at)} IST</dd></div>
      <div><dt>Instructor</dt><dd>{booking.reassignment_reason === 'instructor' ? 'Being arranged' : booking.instructor_name}</dd></div>
      <div><dt>Vehicle</dt><dd>{booking.reassignment_reason === 'vehicle' ? 'Being arranged' : booking.vehicle_label}</dd></div>
      <div><dt>Type</dt><dd>{KIND[booking.kind] ?? booking.kind}</dd></div>
      <div><dt>Home pick-up</dt><dd>{booking.pickup_requested ? 'Yes' : 'No'}</dd></div>
    </dl>
  )
}

function LessonDetail({ booking, onClose }) {
  const panel = useRef(null)
  const { skill, level, notes } = booking.feedback ?? {}

  // On a phone the detail sits above the list, so bring it into view.
  useEffect(() => {
    panel.current.focus({ preventScroll: true })
    panel.current.scrollIntoView({ block: 'nearest', behavior: 'smooth' })
  }, [booking.id])

  return (
    <aside ref={panel} tabIndex={-1} className="dashboard-panel lesson-detail" aria-label="Lesson details">
      <header className="panel-header">
        <div>
          <h2>{formatIstDate(booking.starts_at)}</h2>
          <p>{formatIstTime(booking.starts_at)} to {formatIstTime(booking.ends_at)} IST</p>
        </div>
        <button type="button" className="icon-button" onClick={onClose} aria-label="Close lesson details"><X size={20} aria-hidden="true" /></button>
      </header>
      <dl className="detail-list">
        <div><dt>Status</dt><dd>{STATUS[booking.status] ?? booking.status}</dd></div>
        <div><dt>Type</dt><dd>{KIND[booking.kind] ?? booking.kind}</dd></div>
        <div><dt>Instructor</dt><dd>{booking.instructor_name}</dd></div>
        <div><dt>Vehicle</dt><dd>{booking.vehicle_label}</dd></div>
        <div><dt>Home pick-up</dt><dd>{booking.pickup_requested ? 'Yes' : 'No'}</dd></div>
        {skill && <div><dt>Skill practised</dt><dd>{skill}</dd></div>}
        {level && <div><dt>Instructor’s rating</dt><dd>{level} of 5</dd></div>}
      </dl>
      <div className="lesson-notes">
        <h3>Instructor’s notes</h3>
        <p>{notes || 'No notes were added for this lesson.'}</p>
      </div>
    </aside>
  )
}

export default function LearnerLessonsPage() {
  const enrollments = useApi(['me', 'enrollments'], '/me/enrollments')
  const schedule = useApi(['schedule'], '/schedule')
  const notices = useApi(['notifications'], '/notifications')
  const action = useAction()
  const [chosen, setChosen] = useState('')
  const [pickup, setPickup] = useState(false)
  const [wantsExtra, setWantsExtra] = useState(false)
  // ?book=1 lets the dashboard's button land straight on the booking form.
  const [params, setParams] = useSearchParams()
  const booking = params.has('book')
  const setBooking = (open) => setParams(open ? { book: '1' } : {}, { replace: true })
  const [openId, setOpenId] = useState('')
  const [day, setDay] = useState('')
  const [view, setView] = useState('week')
  const [calendarId, setCalendarId] = useState('')

  if (schedule.isPending || enrollments.isPending) return <PageLoading />
  if (schedule.isError) return <Feedback title="Couldn’t load your lessons" action="Try again" onAction={() => schedule.refetch()}>{schedule.error.message}</Feedback>
  if (enrollments.isError) return <Feedback title="Couldn’t load your courses" action="Try again" onAction={() => enrollments.refetch()}>{enrollments.error.message}</Feedback>

  const courses = enrollments.data?.items ?? []
  const current = courses.find((c) => c.id === chosen) ?? courses.find((c) => c.remaining > 0) ?? courses.at(-1)
  const upcoming = schedule.data.items.filter(isActive)
  const past = schedule.data.items.filter((b) => !isActive(b)).reverse()
  const opened = past.find((b) => b.id === openId)
  const selected = schedule.data.items.find((b) => b.id === calendarId)
  // Opens on the week of the next lesson.
  const shownDay = day || (upcoming[0] ? dayOf(upcoming[0].starts_at) : istDate())
  // With no lessons left every booking is an extra one.
  const extra = Boolean(current) && (wantsExtra || current.remaining <= 0)
  const fee = current && formatInr(current.extra_lesson_paise)
  const messages = [...(notices.data?.items ?? [])].reverse().slice(0, 5)

  return (
    <>
      <div className="page-heading">
        <div>
          <h1>My lessons</h1>
          <p>Book, move or cancel. Changes are free until 3 hours before.</p>
        </div>
        <Button variant="primary" onClick={() => setBooking(true)}>
          <CalendarPlus size={16} aria-hidden="true" /> Book a lesson
        </Button>
      </div>
      {!booking && !selected && action.notices}

      {courses.length > 0 && (
        <section className="course-grid" aria-label="Course progress">
          {courses.map((c) => <CourseProgress key={c.id} course={c} />)}
        </section>
      )}

      <Calendar
        day={shownDay}
        onDay={setDay}
        view={view}
        onView={setView}
        items={schedule.data.items}
        role="learner"
        onOpen={(b) => setCalendarId(b.id)}
      />

      <div className="lessons-columns">
        <Panel title="Next lesson" description={`${upcoming.length} upcoming`}>
          <NextLesson booking={upcoming[0]} />
        </Panel>
        <div className="column">
          <Panel title="Messages" description="Reminders and changes">
            {messages.length ? (
              <ul className="message-list">
                {messages.map((n) => (
                  <li key={n.id}>
                    <time dateTime={n.created_at}>{formatIstDateTime(n.created_at)}</time>
                    <p>{n.message}</p>
                  </li>
                ))}
              </ul>
            ) : <Feedback title="No messages" />}
          </Panel>
        </div>
      </div>

      <div className={opened ? 'past-lessons with-detail' : 'past-lessons'}>
        <Panel title="Past lessons and notes" description={past.length ? 'Select a lesson to see its details' : undefined}>
          {past.length ? (
            <ul className="past-list">
              {past.map((b) => (
                <li key={b.id}>
                  <button type="button" aria-expanded={b.id === openId} onClick={() => setOpenId(b.id)}>
                    <span>
                      <strong>{formatIstDateTime(b.starts_at)}</strong>
                      <small>{b.instructor_name} · {b.vehicle_label}{b.feedback?.notes ? ' · Has notes' : ''}</small>
                    </span>
                    <StatusBadge tone={b.status === 'complete' ? 'ok' : 'warn'}>{STATUS[b.status] ?? b.status}</StatusBadge>
                  </button>
                </li>
              ))}
            </ul>
          ) : <Feedback title="No past lessons" />}
        </Panel>
        {opened && <LessonDetail booking={opened} onClose={() => setOpenId('')} />}
      </div>

      <SidePanel open={Boolean(selected)} title="Your lesson" onClose={() => setCalendarId('')}>
        {selected && action.notices}
        {selected && (
          <BookingCard
            key={selected.id}
            booking={selected}
            role="learner"
            busy={action.busy}
            run={(write) => action.run({
              ...write,
              then: (result) => {
                write.then?.(result)
                setCalendarId('')
                if (result?.starts_at) setDay(dayOf(result.starts_at))
              },
            })}
          />
        )}
      </SidePanel>

      <SidePanel open={booking} title="Book a lesson" subtitle="Only free times are shown" onClose={() => setBooking(false)}>
        {booking && action.notices}
        {!current ? (
          <Feedback title="No course yet">Ask reception to enrol you.</Feedback>
        ) : (
          <div className="book-form">
            <div className="stack-form">
              <SearchSelect label="Course" value={current.id} onChange={setChosen}>
                {courses.map((c) => <option key={c.id} value={c.id}>{c.course} ({c.remaining} left)</option>)}
              </SearchSelect>
              <label className="checkbox-field">
                <input type="checkbox" checked={pickup} onChange={(e) => setPickup(e.target.checked)} />
                <span>Pick me up</span>
              </label>
              {current.remaining > 0 && (
                <label className="checkbox-field">
                  <input type="checkbox" checked={wantsExtra} onChange={(e) => setWantsExtra(e.target.checked)} />
                  <span>Extra class for {fee}, keeping my course lessons</span>
                </label>
              )}
              {extra && <p>{current.remaining <= 0 && 'All course lessons are booked. '}This extra class adds {fee} to your bill.</p>}
            </div>
            {booking && (
              <SlotPicker
                path={`/availability?enrollment_id=${current.id}`}
                busy={action.busy}
                action={extra ? `Book for ${fee}` : 'Book'}
                onPick={(slot) => {
                  if (extra && !window.confirm(`${formatIstDateTime(slot.starts_at)}\n\nAdd ${fee} to your bill for this extra class?`)) return
                  action.run({
                    path: '/bookings',
                    body: { enrollment_id: current.id, slot_id: slot.slot_id, pickup_requested: pickup, accept_extra_paise: extra ? current.extra_lesson_paise : 0 },
                    done: `Booked ${formatIstDateTime(slot.starts_at)}.${extra ? ` ${fee} added to your bill.` : ''}`,
                    then: () => { setWantsExtra(false); setBooking(false) },
                  })
                }}
              />
            )}
          </div>
        )}
      </SidePanel>
    </>
  )
}
