import { expect, test } from '@playwright/test'

const enrolment = {
  id: 'e1', learner_id: 'l1', course: 'Car Learner', credits: 20, remaining: 20, signed_at: null,
  credit_summary: { total: 20, reserved: 0, consumed: 0, remaining_unreserved: 20 },
}
const lesson = {
  learner_id: 'l1', instructor_id: 'i1', instructor_name: 'Meera Joshi', vehicle_label: 'Car 1',
  starts_at: '2030-01-07T07:00:00+05:30', ends_at: '2030-01-07T07:45:00+05:30',
}
const outcome = { status: 'booked', booked: 1, lessons: [lesson], missing: 0, reason: null, suggestion: null, closed_days: [] }

// `state` is changed by the test to stand in for the server's records.
async function serve(page, role, state) {
  await page.route('**/api/v1/**', route => {
    const path = new URL(route.request().url()).pathname
    if (path.endsWith('/auth/session')) return route.fulfill({ json: { access_token: 'x', user: { id: 'u', name: 'Riya Sharma', role } } })
    if (path.endsWith('/preferences')) {
      if (route.request().method() === 'PUT') {
        state.preferences = route.request().postDataJSON()
        return route.fulfill({ json: { preferences: state.preferences, schedule: state.outcome } })
      }
      return route.fulfill({ json: { preferences: state.preferences } })
    }
    if (path.endsWith('/me/profile') || path.endsWith('/learners/l1')) return route.fulfill({ json: { id: 'l1', name: 'Riya Sharma', phone: '+919800000001', pickup: '', documents: {}, has_login: false } })
    if (path.endsWith('/enrollments')) return route.fulfill({ json: { items: state.enrollments } })
    if (path.endsWith('/me/billing')) return route.fulfill({ json: { due_paise: 0 } })
    if (path.endsWith('/parents')) return route.fulfill({ json: { items: [], available: [] } })
    return route.fulfill({ json: { items: [] } })
  })
}

test('a new learner is shown each step and sees the lessons that were booked', async ({ page }) => {
  const state = { preferences: null, enrollments: [], outcome }
  await serve(page, 'learner', state)
  await page.goto('/me')
  const steps = page.getByRole('region', { name: 'What to do next' })
  await expect(steps.locator('[aria-current=step]')).toContainText('Join a course')

  state.enrollments = [enrolment]
  await page.reload()
  await expect(steps.locator('[aria-current=step]')).toContainText('Sign your enrolment form')
  await expect(steps.getByRole('link', { name: 'Sign now' })).toHaveAttribute('href', '/me/forms/e1')

  await steps.getByRole('link', { name: 'Choose times' }).click()
  const times = page.locator('#lesson-times')
  await expect(times).toBeFocused()
  await expect(times.getByLabel('Book lessons automatically')).toBeChecked()
  for (const day of ['Mon', 'Tue', 'Wed']) await times.getByLabel(day).check()
  await times.getByRole('button', { name: 'Save lesson times' }).click()
  await expect(times.getByText('1 lesson booked')).toBeVisible()
  await expect(times.getByText(/Meera Joshi, Car 1/)).toBeVisible()
  expect(state.preferences.auto_schedule).toBe(true)
})

test('the reason is shown when no lesson could be booked', async ({ page }) => {
  const state = {
    preferences: { days: [0], time_from: '06:00', time_to: '07:00', lessons_per_week: 1, auto_schedule: true },
    enrollments: [enrolment],
    outcome: { ...outcome, status: 'full', booked: 0, lessons: [], missing: 1, reason: 'Those times are full.', suggestion: lesson },
  }
  await serve(page, 'learner', state)
  await page.goto('/me/account')
  await page.getByRole('button', { name: 'Save lesson times' }).click()
  const result = page.locator('.schedule-outcome')
  await expect(result).toContainText('No lesson could be booked')
  await expect(result).toContainText('Those times are full.')
  await expect(result).toContainText('Nearest free time')
})

test('the office sees what is left to do for a learner', async ({ page }) => {
  await serve(page, 'owner', { preferences: null, enrollments: [{ ...enrolment, signed_at: '2030-01-01T10:00:00Z' }], outcome })
  await page.goto('/app/learners/l1')
  const steps = page.getByRole('region', { name: 'Next steps' })
  await expect(steps).toContainText('2 of 6 done')
  await steps.getByRole('link', { name: 'Add times' }).click()
  await expect(page.getByRole('button', { name: 'Save lesson times' })).toBeVisible()
})
