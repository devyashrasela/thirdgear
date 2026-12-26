import { expect, test } from '@playwright/test'

function session(role) {
  return { access_token: 'fixture-token', user: { id: 'fixture-user', name: 'Audit user', role } }
}

test('an unsaved pickup draft stays with its learner', async ({ page }) => {
  await page.route('**/api/v1/**', async (route) => {
    const path = new URL(route.request().url()).pathname
    if (path.endsWith('/auth/session')) return route.fulfill({ json: session('owner') })
    if (path.endsWith('/parents')) return route.fulfill({ json: { items: [], available: [] } })
    const learner = path.match(/\/learners\/(a|b)$/)?.[1]
    if (learner) {
      return route.fulfill({ json: { id: learner, name: `Learner ${learner}`, pickup: `Pickup ${learner}`, documents: {} } })
    }
    return route.fulfill({ json: { items: [] } })
  })
  await page.goto('/app/learners/a')
  const pickup = page.getByRole('textbox', { name: 'Pickup area' })
  await pickup.fill('Unsaved pickup')
  await page.evaluate(() => {
    history.pushState({}, '', '/app/learners/b')
    window.dispatchEvent(new PopStateEvent('popstate'))
  })
  await expect(page.getByRole('heading', { name: 'Learner b' })).toBeVisible()
  await expect(pickup).toHaveValue('Pickup b')
})

test('lesson enrollment failures show retry and recover on mobile', async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 })
  let available = false
  await page.route('**/api/v1/**', async (route) => {
    const path = new URL(route.request().url()).pathname
    if (path.endsWith('/auth/session')) return route.fulfill({ json: session('learner') })
    if (path.endsWith('/me/enrollments') && !available) {
      return route.fulfill({ status: 500, json: { error: { message: 'Enrollment unavailable' } } })
    }
    return route.fulfill({ json: { items: [] } })
  })
  await page.goto('/me/lessons?book=1')
  await expect(page.getByText('Couldn’t load your courses')).toBeVisible({ timeout: 15_000 })
  await expect(page.getByText('No course yet')).toHaveCount(0)
  available = true
  await page.getByRole('button', { name: 'Try again' }).click()
  await expect(page.getByRole('heading', { name: 'My lessons' })).toBeVisible()
})

test('disabling an account requires confirmation and shows a failed save', async ({ page }) => {
  const account = { id: 'staff', name: 'Desk user', role: 'receptionist', active: true }
  let writes = 0
  await page.route('**/api/v1/**', async (route) => {
    const path = new URL(route.request().url()).pathname
    if (path.endsWith('/auth/session')) return route.fulfill({ json: session('owner') })
    if (path.endsWith('/users/staff')) {
      writes += 1
      return route.fulfill({ status: 409, json: { error: { message: 'Account update failed' } } })
    }
    return route.fulfill({ json: { items: path.endsWith('/users') ? [account] : [] } })
  })
  await page.goto('/app/users')
  const disable = page.getByRole('button', { name: 'Disable' })
  page.once('dialog', dialog => dialog.dismiss())
  await disable.click()
  expect(writes).toBe(0)
  page.once('dialog', dialog => dialog.accept())
  await disable.click()
  await expect(page.getByRole('alert')).toHaveText('This action conflicts with the current record. Review it and try again.')
  await expect(disable).toBeVisible()
  expect(writes).toBe(1)
})

test('an open lesson page refreshes bookings and notifications', async ({ page }) => {
  const requests = { schedule: 0, notifications: 0 }
  await page.clock.install()
  await page.route('**/api/v1/**', async (route) => {
    const endpoint = new URL(route.request().url()).pathname.split('/').at(-1)
    if (endpoint === 'session') return route.fulfill({ json: session('learner') })
    if (Object.hasOwn(requests, endpoint)) requests[endpoint] += 1
    return route.fulfill({ json: { items: [] } })
  })
  await page.goto('/me/lessons')
  await expect(page.getByRole('heading', { name: 'My lessons' })).toBeVisible()
  const initial = { ...requests }
  await page.clock.fastForward(31_000)
  await expect.poll(() => requests.schedule).toBeGreaterThan(initial.schedule)
  await expect.poll(() => requests.notifications).toBeGreaterThan(initial.notifications)
})
