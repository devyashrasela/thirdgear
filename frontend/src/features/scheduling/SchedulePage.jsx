import { useState } from 'react'
import { CalendarPlus } from 'lucide-react'
import { useSearchParams } from 'react-router-dom'
import { Button } from '../../components/Button.jsx'
import { Feedback, PageLoading } from '../../components/Feedback.jsx'
import { CalendarField } from '../../components/fields/CalendarField.jsx'
import { SearchSelect } from '../../components/fields/SearchSelect.jsx'
import { SidePanel } from '../../components/SidePanel.jsx'
import { useAction, useApi } from '../../components/useAction.jsx'
import { formatInr, formatIstDateTime, istDate } from '../../utils/format.js'
import { useAuth } from '../auth/authContext.jsx'
import { AutoScheduler } from './AutoScheduler.jsx'
import { BookingCard } from './BookingCard.jsx'
import { Calendar } from './Calendar.jsx'
import { clock, dayOf, minutesOf, weekOf } from './calendar.js'
import { SlotPicker } from './SlotPicker.jsx'
import { Toast } from '../../components/Toast.jsx'

function History({ learnerId }) {
  const progress = useApi(['progress', learnerId], `/learners/${learnerId}/progress`)
  const notes = (progress.data?.items ?? []).slice(0, 3)
  if (!notes.length) return <p>No earlier lesson notes.</p>
  return notes.map((lesson) => (
    <p key={lesson.id}>
      {formatIstDateTime(lesson.starts_at)} · {lesson.instructor_name}: {lesson.feedback?.skill} {lesson.feedback?.level}/5 — {lesson.feedback?.notes}
    </p>
  ))
}

function PreviousNotes({ learnerId }) {
  const [open, setOpen] = useState(false)
  return (
    <>
      <button type="button" className="lesson-link" onClick={() => setOpen(!open)}>{open ? 'Hide earlier notes' : 'Earlier notes'}</button>
      {open && <History learnerId={learnerId} />}
    </>
  )
}

function NewBooking({ run, busy, start, instructors }) {
  const enrollments = useApi(['enrollments'], '/enrollments')
  const [picked, setPicked] = useState('')
  const [pickup, setPickup] = useState(false)
  const [wantsExtra, setWantsExtra] = useState(false)
  const courses = enrollments.data?.items ?? []
  // Opened for one learner, start on the course they have lessons left in.
  const theirs = courses.filter((e) => e.learner_id === start.learnerId)
  const enrollmentId = picked || (theirs.find((e) => e.remaining > 0) ?? theirs[0])?.id || ''
  const chosen = courses.find((e) => e.id === enrollmentId)
  const extra = chosen && (wantsExtra || chosen.remaining <= 0)
  const price = chosen?.extra_lesson_paise

  return (
    <>
      <div className="stack-form">
        <SearchSelect label="Learner and course" value={enrollmentId} onChange={setPicked}>
          <option value="">Choose…</option>
          {courses.map((e) => (
            <option key={e.id} value={e.id}>{e.name} · {e.course} ({e.remaining} left)</option>
          ))}
        </SearchSelect>
        <label className="checkbox-field">
          <input type="checkbox" checked={pickup} onChange={(e) => setPickup(e.target.checked)} />
          <span>Pick the learner up</span>
        </label>
        {chosen?.remaining > 0 && (
          <label className="checkbox-field">
            <input type="checkbox" checked={wantsExtra} onChange={(e) => setWantsExtra(e.target.checked)} />
            <span>Extra class for {formatInr(price)}, keeping course lessons</span>
          </label>
        )}
        {extra && <p className="form-error">{chosen.remaining <= 0 && 'All course lessons are used. '}This booking adds {formatInr(price)} to the bill.</p>}
      </div>
      {enrollmentId && (
        <SlotPicker
          path={`/availability?enrollment_id=${enrollmentId}`}
          busy={busy}
          action={extra ? `Book for ${formatInr(price)}` : 'Book'}
          start={start}
          instructors={instructors}
          onPick={(slot) => {
            if (extra && !window.confirm(`Add ${formatInr(price)} to the bill for this extra lesson?`)) return
            run({
              path: '/bookings',
              body: { enrollment_id: enrollmentId, slot_id: slot.slot_id, pickup_requested: pickup, accept_extra_paise: extra ? price : 0 },
              done: `Booked ${formatIstDateTime(slot.starts_at)}. Everyone involved who has a login has been notified.`,
            })
          }}
        />
      )}
    </>
  )
}

function Absence({ run, busy, instructors }) {
  const [id, setId] = useState('')
  const [day, setDay] = useState(() => istDate())
  const [until, setUntil] = useState(() => istDate())
  return (
    <form
      className="stack-form"
      onSubmit={(e) => {
        e.preventDefault()
        run({ path: `/instructors/${id}/absences?date=${day}&until=${until}`, done: 'Absence recorded. Lessons moved to free instructors where possible, and those with a login notified.' })
      }}
    >
      <SearchSelect label="Instructor" required value={id} onChange={setId}>
        <option value="">Choose…</option>
        {instructors.map((i) => <option key={i.id} value={i.id}>{i.name}</option>)}
      </SearchSelect>
      <CalendarField label="From" required value={day} onChange={(next) => { setDay(next); if (next > until) setUntil(next) }} />
      <CalendarField label="To" required min={day} value={until} onChange={setUntil} />
      <Button type="submit" disabled={busy}>Record absence</Button>
    </form>
  )
}

const KEY = [['lesson', 'Lesson'], ['trial', 'Trial'], ['test', 'Driving test'], ['attention', 'Needs a car or instructor'], ['done', 'Completed'], ['proposed', 'Proposed']]

export default function SchedulePage() {
  const { user } = useAuth()
  const office = ['owner', 'receptionist'].includes(user.role)
  // In the address, so a filtered calendar can be linked to and survives a reload.
  const [params, setParams] = useSearchParams()
  const day = params.get('day') || istDate()
  const view = params.get('view') || (office ? 'day' : 'week')
  const instructorId = params.get('instructor') ?? ''
  const learnerId = params.get('learner') ?? ''
  const set = (changes) => setParams((old) => {
    const next = new URLSearchParams(old)
    for (const [name, value] of Object.entries(changes)) {
      if (value) next.set(name, value)
      else next.delete(name)
    }
    return next
  }, { replace: true })

  const week = weekOf(day)
  const query = new URLSearchParams({ start: week[0], end: week[6] })
  if (instructorId) query.set('instructor_id', instructorId)
  if (learnerId) query.set('learner_id', learnerId)
  const schedule = useApi(['schedule', String(query)], `/schedule?${query}`)
  const stranded = useApi(['schedule', 'stranded'], '/schedule?status=needs_reassignment')
  const teachers = useApi(['instructors'], '/instructors', office)
  const learners = useApi(['learners'], '/learners', office)
  const incidents = useApi(['incidents'], '/incidents')
  const action = useAction()
  const [open, setOpen] = useState(null)
  const [planning, setPlanning] = useState(false)
  const [report, setReport] = useState(null)
  const [booked, setBooked] = useState('')

  const instructors = teachers.data?.items ?? []
  const shownTeachers = instructorId ? instructors.filter((i) => i.id === instructorId) : instructors
  const everything = schedule.data?.items ?? []
  const waiting = (stranded.data?.items ?? []).filter((b) => new Date(b.ends_at) > new Date())
  const booking = open?.booking && [...everything, ...waiting].find((b) => b.id === open.booking)
  const proposed = report
    ? [...report.lessons, ...report.repaired]
        .filter((l) => (!instructorId || l.instructor_id === instructorId) && (!learnerId || l.learner_id === learnerId))
        .map((l) => ({ ...l, id: `${l.learner_id}${l.starts_at}`, status: 'proposed', kind: 'lesson' }))
    : []
  const changes = (incidents.data?.items ?? []).flatMap((i) => i.data.changes ?? [])
  const change = booking && changes.find((c) => c.booking_id === booking.id && c.to_vehicle)

  // After a change, close the panel and show the lesson where it now is.
  const run = (write) => {
    setReport(null)
    action.run({
      ...write,
      then: (result) => {
        write.then?.(result)
        setOpen(null)
        if (result?.starts_at) set({ day: dayOf(result.starts_at) })
      },
    })
  }

  if (schedule.isError) return <Feedback title="Couldn’t load the schedule" action="Try again" onAction={() => schedule.refetch()}>{schedule.error.message}</Feedback>
  if (office && teachers.isPending) return <PageLoading />

  return (
    <>
      <div className="page-heading">
        <div>
          <h1>{office ? 'Schedule' : 'My lessons'}</h1>
          <p>Select a lesson to change it{office && ', or an empty time to book it'}. Times are IST.</p>
        </div>
        {office && (
          <div className="dashboard-actions cal-actions">
            <Button onClick={() => setOpen({ absence: true })}>Record absence</Button>
            <Button onClick={() => { setBooked(''); setPlanning(true) }} aria-haspopup="dialog">Auto-schedule</Button>
            <Button variant="primary" onClick={() => setOpen({ book: { day, instructorId, learnerId } })}><CalendarPlus size={15} aria-hidden="true" /> Book a lesson</Button>
          </div>
        )}
      </div>
      {!open && <div className="cal-notice">{action.notices}</div>}
      <Toast message={booked} onClose={() => setBooked('')} />

      {office && planning && (
        <AutoScheduler
          onPreview={(next) => {
            setReport(next)
            // Bring the first change into view on the calendar.
            const first = next && [...next.repaired, ...next.lessons].map((l) => l.starts_at).sort()[0]
            if (first) set({ day: dayOf(first) })
          }}
          onBooked={setBooked}
          onClose={() => { setPlanning(false); setReport(null) }}
          onOffer={(s) => {
            setPlanning(false)
            setOpen({ book: { day: dayOf(s.starts_at), time: clock(minutesOf(s.starts_at)), instructorId: s.instructor_id, learnerId: s.learner_id } })
          }}
        />
      )}

      {waiting.length > 0 && (
        <section className="cal-waiting" aria-label="Lessons that need a car or instructor">
          <p>
            <strong>{waiting.length} lesson{waiting.length === 1 ? ' needs' : 's need'} a car or instructor.</strong>{' '}
            {office ? 'Auto-schedule can repair them, or open one to move it.' : 'Reception is arranging a replacement.'}
          </p>
          <div>
            {waiting.map((b) => (
              <button key={b.id} type="button" className="cal-chip cal-attention" onClick={() => setOpen({ booking: b.id })}>
                <time>{formatIstDateTime(b.starts_at)}</time> {b.learner_name}
              </button>
            ))}
          </div>
        </section>
      )}

      <div className="cal-tools">
        {office && (
          <>
            <SearchSelect label="Instructor" placeholder="All instructors" value={instructorId} onChange={(id) => set({ instructor: id })}>
              <option value="">All instructors</option>
              {instructors.map((i) => <option key={i.id} value={i.id}>{i.name}</option>)}
            </SearchSelect>
            <SearchSelect label="Learner" placeholder="All learners" value={learnerId} onChange={(id) => set({ learner: id })}>
              <option value="">All learners</option>
              {(learners.data?.items ?? []).map((l) => <option key={l.id} value={l.id}>{l.name}</option>)}
            </SearchSelect>
          </>
        )}
        <CalendarField label="Go to date" required value={day} onChange={(next) => set({ day: next })} />
        {(instructorId || learnerId) && <Button onClick={() => set({ instructor: '', learner: '' })}>Clear filters</Button>}
      </div>

      <div aria-busy={schedule.isFetching}>
        <Calendar
          day={day}
          onDay={(next) => set({ day: next })}
          view={view}
          onView={(next) => set({ view: next })}
          items={[...everything, ...proposed]}
          leave={schedule.data?.leave}
          // One learner's calendar is about their days, not everyone's columns.
          instructors={office && !learnerId ? shownTeachers : undefined}
          role={user.role}
          onOpen={(b) => setOpen({ booking: b.id })}
          onEmpty={office ? (at) => setOpen({ book: { ...at, learnerId } }) : undefined}
        />
      </div>
      {schedule.isPending && <p role="status">Loading lessons…</p>}
      <ul className="cal-key">
        {KEY.map(([name, label]) => <li key={name}><span className={`cal-chip cal-${name}`} aria-hidden="true" />{label}</li>)}
      </ul>

      <SidePanel open={Boolean(booking || open?.book || open?.absence)} title={booking ? booking.learner_name : open?.absence ? 'Record absence' : 'Book a lesson'} onClose={() => setOpen(null)}>
        {open && action.notices}
        {booking && (
          <BookingCard key={booking.id} booking={booking} role={user.role} run={run} busy={action.busy} instructors={office ? instructors : undefined}>
            {change && <p>Car changed from {change.from_vehicle} after a breakdown.</p>}
            <PreviousNotes learnerId={booking.learner_id} />
          </BookingCard>
        )}
        {open?.book && <NewBooking run={run} busy={action.busy} start={open.book} instructors={instructors} />}
        {open?.absence && <Absence run={run} busy={action.busy} instructors={instructors} />}
      </SidePanel>
    </>
  )
}
