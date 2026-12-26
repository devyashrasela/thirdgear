import { expect, test } from '@playwright/test'

for (const payload of [
  { contentType: 'application/json', body: '{"broken"' },
  { json: { error: { message: 'Traceback at server.py:12', request_id: 'req_fixture_private' } } },
]) {
  test(`sign-in hides ${payload.json ? 'server details' : 'parser details'}`, async ({ page }) => {
    await page.route('**/api/v1/auth/session', route => route.fulfill({ status: 401 }))
    await page.route('**/api/v1/auth/login', route => route.fulfill({ status: 502, ...payload }))
    await page.goto('/login')
    await page.locator('input[type=email]').fill('demo@example.test')
    await page.locator('input[type=password]').fill('fixture-password')
    await page.getByRole('button', { name: 'Sign in' }).click()
    await expect(page.getByRole('alert')).toHaveText('The service could not complete your request. Please try again.')
  })
}

test('a stalled session restore times out and can be retried', async ({ page }) => {
  await page.clock.install()
  await page.route('**/api/v1/auth/session', () => {})
  await page.goto('/login')
  await expect(page.getByText('Restoring your session…')).toBeVisible()
  await page.clock.fastForward(16_000)
  await expect(page.getByText('Could not restore your session')).toBeVisible()
  await page.unroute('**/api/v1/auth/session')
  await page.route('**/api/v1/auth/session', route => route.fulfill({ status: 401 }))
  await page.getByRole('button', { name: 'Try again' }).click()
  await expect(page.getByRole('button', { name: 'Sign in' })).toBeVisible()
})

test('a malformed session stays on a recoverable error screen', async ({ page }) => {
  await page.route('**/api/v1/auth/session', route => route.fulfill({
    json: { access_token: 'fixture', user: { id: 'owner', name: { invalid: true }, role: 'owner' } },
  }))
  await page.goto('/app')
  await expect(page.getByText('Could not restore your session')).toBeVisible()
  await expect(page.getByRole('button', { name: 'Try again' })).toBeVisible()
})
