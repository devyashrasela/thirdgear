const DAYS = ['Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat', 'Sun']

export const EMPTY_PREFERENCES = {
  days: [],
  time_from: '06:00',
  time_to: '20:00',
  lessons_per_week: 3,
  woman_instructor: false,
  pickup: false,
  auto_schedule: false,
}

const minutes = (value) => Number(value.slice(0, 2)) * 60 + Number(value.slice(3, 5))

// The same rules the API applies, worded for the person filling the form.
export function preferenceProblem(p) {
  if (!p.time_from || !p.time_to) return 'Enter both lesson times.'
  if (p.time_from < '06:00' || p.time_to > '20:00') return 'Lessons run from 06:00 to 20:00.'
  if (minutes(p.time_to) - minutes(p.time_from) < 60) return 'Allow at least one hour between the two times.'
  if (p.days.length && p.lessons_per_week > p.days.length) return 'One lesson a day: choose more days or fewer lessons a week.'
  if (p.auto_schedule && !p.days.length) return 'Choose the days before turning on automatic booking.'
  return ''
}

export function PreferenceFields({ value, onChange }) {
  const set = (field, next) => onChange({ ...value, [field]: next })
  const toggleDay = (day) =>
    set('days', value.days.includes(day) ? value.days.filter((d) => d !== day) : [...value.days, day].sort())

  return (
    <>
      <fieldset className="text-[13px]">
        <legend className="mb-2 font-medium">Days that suit</legend>
        <div className="flex flex-wrap gap-x-4 gap-y-2">
          {DAYS.map((label, day) => (
            <label className="checkbox-field" key={label}>
              <input type="checkbox" checked={value.days.includes(day)} onChange={() => toggleDay(day)} />
              <span>{label}</span>
            </label>
          ))}
        </div>
      </fieldset>
      <div className="flex flex-wrap items-end gap-2">
        <label className="field flex-1">
          <span>Lessons from</span>
          <input type="time" min="06:00" max="20:00" step="900" value={value.time_from} onChange={(e) => set('time_from', e.target.value)} />
        </label>
        <label className="field flex-1">
          <span>to (IST)</span>
          <input type="time" min="06:00" max="20:00" step="900" value={value.time_to} onChange={(e) => set('time_to', e.target.value)} />
        </label>
      </div>
      <label className="field">
        <span>Lessons a week</span>
        <select value={value.lessons_per_week} onChange={(e) => set('lessons_per_week', Number(e.target.value))}>
          {[1, 2, 3, 4, 5, 6, 7].map((n) => <option key={n} value={n}>{n}</option>)}
        </select>
      </label>
      <label className="checkbox-field">
        <input type="checkbox" checked={value.woman_instructor} onChange={(e) => set('woman_instructor', e.target.checked)} />
        <span>Woman instructor only</span>
      </label>
      <label className="checkbox-field">
        <input type="checkbox" checked={Boolean(value.pickup)} onChange={(e) => set('pickup', e.target.checked)} />
        <span>Pick up from the saved address</span>
      </label>
      <label className="checkbox-field">
        <input type="checkbox" checked={value.auto_schedule} onChange={(e) => set('auto_schedule', e.target.checked)} />
        <span>Allow lessons to be booked automatically</span>
      </label>
    </>
  )
}
