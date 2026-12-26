import { useSyncExternalStore } from 'react'

export const OPENS = 6
export const CLOSES = 20
export const HOURS = Array.from({ length: CLOSES - OPENS }, (_, i) => OPENS + i)

const istDay = new Intl.DateTimeFormat('en-CA', { timeZone: 'Asia/Kolkata' })
const istClock = new Intl.DateTimeFormat('en-GB', { timeZone: 'Asia/Kolkata', hour: '2-digit', minute: '2-digit' })
const named = (options) => {
  const format = new Intl.DateTimeFormat('en-IN', { timeZone: 'UTC', ...options })
  return (day) => format.format(new Date(`${day}T00:00:00Z`))
}

export const dayOf = (iso) => istDay.format(new Date(iso))
export const weekdayName = named({ weekday: 'short' })
export const dayNumber = named({ day: 'numeric' })
export const shortDate = named({ day: 'numeric', month: 'short' })
export const longDate = named({ weekday: 'long', day: 'numeric', month: 'long' })

export const minutesOf = (iso) => {
  const [hours, minutes] = istClock.format(new Date(iso)).split(':')
  return Number(hours) * 60 + Number(minutes)
}
export const clock = (minutes) =>
  `${String(Math.floor(minutes / 60)).padStart(2, '0')}:${String(minutes % 60).padStart(2, '0')}`

export function addDays(day, count) {
  const date = new Date(`${day}T00:00:00Z`)
  date.setUTCDate(date.getUTCDate() + count)
  return date.toISOString().slice(0, 10)
}

// Monday to Sunday around a day.
export function weekOf(day) {
  const monday = addDays(day, -((new Date(`${day}T00:00:00Z`).getUTCDay() + 6) % 7))
  return Array.from({ length: 7 }, (_, i) => addDays(monday, i))
}

// Cancelled lessons leave their time free, so the calendar leaves them out.
export const isShown = (booking) => !['cancelled', 'late_cancelled'].includes(booking.status)

export function tone(booking) {
  if (booking.status === 'proposed') return 'proposed'
  if (booking.status === 'needs_reassignment') return 'attention'
  if (booking.status === 'complete') return 'done'
  return ['trial', 'test'].includes(booking.kind) ? booking.kind : 'lesson'
}

// Side-by-side lanes for lessons that overlap in one column.
export function inLanes(bookings) {
  const placed = []
  let group = []
  let groupEnds = 0
  const close = () => {
    const lanes = Math.max(0, ...group.map((item) => item.lane + 1))
    group.forEach((item) => placed.push({ ...item, lanes }))
    group = []
  }
  for (const booking of [...bookings].sort((a, b) => a.starts_at.localeCompare(b.starts_at))) {
    const start = minutesOf(booking.starts_at)
    const end = minutesOf(booking.ends_at)
    if (group.length && start >= groupEnds) close()
    const busy = new Set(group.filter((item) => item.end > start).map((item) => item.lane))
    let lane = 0
    while (busy.has(lane)) lane += 1
    groupEnds = group.length ? Math.max(groupEnds, end) : end
    group.push({ booking, start, end, lane })
  }
  close()
  return placed
}

const phone = window.matchMedia('(max-width: 760px)')
const watch = (changed) => {
  phone.addEventListener('change', changed)
  return () => phone.removeEventListener('change', changed)
}
export const usePhone = () => useSyncExternalStore(watch, () => phone.matches)
