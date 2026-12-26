import { useEffect, useState } from 'react'
import { Button } from '../../components/Button.jsx'
import { CalendarField } from '../../components/fields/CalendarField.jsx'
import { Panel } from '../../components/Panel.jsx'
import { useAction, useApi } from '../../components/useAction.jsx'
import { formatIstDate, istDate } from '../../utils/format.js'

// The API creates every new instructor with these hours.
const defaultShifts = [['06:00', '12:00'], ['15:00', '20:00']]
const genders = ['unspecified', 'female', 'male']

function shiftProblem(shifts) {
  if (shifts.some((s) => s.start >= s.end)) return 'Each shift must end after it starts.'
  const ordered = [...shifts].sort((a, b) => a.start.localeCompare(b.start))
  if (ordered.some((s, i) => i > 0 && s.start < ordered[i - 1].end)) return 'Shift windows cannot overlap.'
  return ''
}

function Leave({ instructorId, name }) {
  const absences = useApi(['absences', instructorId], `/instructors/${instructorId}/absences`)
  const action = useAction()
  const [from, setFrom] = useState(() => istDate(1))
  const [until, setUntil] = useState(() => istDate(1))
  const upcoming = (absences.data?.items ?? []).map((a) => a.data.date).filter((d) => d >= istDate()).sort()

  function record(e) {
    e.preventDefault()
    if (!window.confirm(`Record leave for ${name}? Lessons on those days move to other instructors and learners are told. This cannot be undone here.`)) return
    action.run({
      path: `/instructors/${instructorId}/absences?date=${from}&until=${until}`,
      done: 'Leave recorded. Lessons moved to free instructors where possible.',
    })
  }

  return (
    <form className="stack-form" onSubmit={record}>
      <h3 className="text-sm font-semibold">Leave</h3>
      {action.notices}
      <p>{upcoming.length ? `Upcoming: ${upcoming.map(formatIstDate).join(', ')}` : 'No upcoming leave.'}</p>
      <CalendarField label="From" required min={istDate()} value={from} onChange={(day) => { setFrom(day); if (day > until) setUntil(day) }} />
      <CalendarField label="To" required min={from} value={until} onChange={setUntil} />
      <Button type="submit" disabled={action.busy}>Record leave</Button>
    </form>
  )
}

export function InstructorForm({ instructor, onSaved, onClose }) {
  const [name, setName] = useState(instructor?.name ?? '')
  const [qualification, setQualification] = useState(instructor?.qualification ?? 'both')
  const [gender, setGender] = useState(instructor?.gender ?? 'unspecified')
  const [shifts, setShifts] = useState(() =>
    (instructor ? instructor.shifts ?? [] : defaultShifts).map(([start, end]) => ({ start, end })),
  )
  // Set once saved, so retrying after a partial failure updates instead of creating a duplicate.
  const [id, setId] = useState(instructor?.id)
  const [problem, setProblem] = useState('')
  const action = useAction()
  const editing = Boolean(instructor)

  useEffect(() => {
    if (!editing) return
    const panel = document.getElementById('instructor-form')
    panel?.scrollIntoView({ block: 'nearest' })
    panel?.focus({ preventScroll: true })
  }, [editing])

  const setShift = (index, field, value) =>
    setShifts((rows) => rows.map((row, i) => (i === index ? { ...row, [field]: value } : row)))

  function save(e) {
    e.preventDefault()
    const found = shiftProblem(shifts)
    setProblem(found)
    if (found) return
    const details = { name: name.trim(), qualification, gender }
    if (id) {
      action.run({ path: `/instructors/${id}`, method: 'PATCH', body: { ...details, shifts }, done: 'Instructor saved.' })
      return
    }
    action.run({
      path: '/instructors',
      body: details,
      then: (row) => {
        setId(row.id)
        onSaved(row.id)
        // Creation does not accept hours, so they are saved with a second call.
        action.run({ path: `/instructors/${row.id}`, method: 'PATCH', body: { shifts }, done: 'Instructor added.' })
      },
    })
  }

  return (
    <Panel
      id="instructor-form"
      title={id ? `Edit ${instructor?.name ?? name}` : 'Add instructor'}
      description="Working hours are in IST and apply every day. Lessons run 06:00 to 20:00."
      actions={id && <Button onClick={onClose}>Add new</Button>}
    >
      <form className="stack-form" onSubmit={save}>
        {action.notices}
        {problem && <p className="form-error" role="alert">{problem}</p>}
        <label className="field">
          <span>Full name</span>
          <input required maxLength={250} pattern=".*\S.*" value={name} onChange={(e) => setName(e.target.value)} />
        </label>
        <label className="field">
          <span>Can teach</span>
          <select value={qualification} onChange={(e) => setQualification(e.target.value)}>
            <option value="both">Car and scooter</option>
            <option value="car">Car only</option>
            <option value="scooter">Scooter only</option>
          </select>
        </label>
        <label className="field">
          <span>Gender</span>
          <select value={gender} onChange={(e) => setGender(e.target.value)}>
            {!genders.includes(gender) && <option value={gender}>{gender}</option>}
            <option value="unspecified">Not specified</option>
            <option value="female">Female</option>
            <option value="male">Male</option>
          </select>
        </label>
        {shifts.map((shift, index) => (
          <div className="flex flex-wrap items-end gap-2" key={index}>
            <label className="field flex-1">
              <span>Shift {index + 1} from</span>
              <input required type="time" value={shift.start} onChange={(e) => setShift(index, 'start', e.target.value)} />
            </label>
            <label className="field flex-1">
              <span>to</span>
              <input required type="time" value={shift.end} onChange={(e) => setShift(index, 'end', e.target.value)} />
            </label>
            {shifts.length > 1 && (
              <Button aria-label={`Remove shift ${index + 1}`} onClick={() => setShifts((rows) => rows.filter((_, i) => i !== index))}>Remove</Button>
            )}
          </div>
        ))}
        {shifts.length < 8 && <Button onClick={() => setShifts((rows) => [...rows, { start: '', end: '' }])}>Add shift</Button>}
        {id && <p><small>Changing hours or vehicle type does not move lessons already booked. Check the schedule.</small></p>}
        <Button type="submit" variant="primary" disabled={action.busy}>
          {action.busy ? 'Saving…' : id ? 'Save changes' : 'Add instructor'}
        </Button>
      </form>
      {id && <Leave instructorId={id} name={name} />}
    </Panel>
  )
}
