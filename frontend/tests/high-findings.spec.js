import { expect, test } from '@playwright/test'

const session = { access_token: 'fixture', user: { id: 'owner', name: 'Demo owner', role: 'owner' } }

test('browser Back clears billing drafts belonging to a different learner', async ({ page }) => {
  const writes = []
  await page.route('**/api/v1/**', route => {
    const path = new URL(route.request().url()).pathname
    if (path.endsWith('/auth/session')) return route.fulfill({ json: session })
    if (path.endsWith('/learners')) return route.fulfill({ json: { items: [
      { id: 'a', name: 'Learner Alpha', phone: '111' },
      { id: 'b', name: 'Learner Beta', phone: '222' },
    ] } })
    if (path.endsWith('/billing')) return route.fulfill({ json: {
      due_paise: 8500, paid_paise: 0, charged_paise: 8500, charges: [], payments: [],
    } })
    if (path.endsWith('/payments')) {
      writes.push(route.request().postDataJSON())
      return route.fulfill({ status: 201, json: {} })
    }
    return route.fulfill({ json: { items: [] } })
  })
  await page.goto('/app/billing?learnerId=a')
  await page.getByRole('button', { name: /Select learner/ }).click()
  await page.getByRole('option', { name: /Learner Beta/ }).click()
  await expect(page).toHaveURL(/learnerId=b/)
  const openPayment = page.getByRole('button', { name: 'Record payment' })
  const panel = page.getByRole('dialog', { name: 'Record payment' })
  const amount = panel.getByPlaceholder('3500')
  await openPayment.click()
  await amount.fill('42')
  await page.goBack()
  await expect(page).toHaveURL(/learnerId=a/)
  await expect(panel).toBeHidden()
  await openPayment.click()
  await expect(amount).toHaveValue('')
  await amount.fill('25')
  await panel.getByRole('button', { name: 'Record payment' }).click()
  await expect(page.getByRole('status').filter({ hasText: 'Payment recorded.' })).toBeVisible()
  expect(writes).toEqual([expect.objectContaining({ learner_id: 'a', amount_paise: 2500 })])
})

test('last owner is protected in the users screen', async ({ page }) => {
  await page.route('**/api/v1/**', route => {
    const path = new URL(route.request().url()).pathname
    if (path.endsWith('/auth/session')) return route.fulfill({ json: session })
    return route.fulfill({ json: { items: path.endsWith('/users') ? [{ ...session.user, active: true }] : [] } })
  })
  await page.goto('/app/users')
  await expect(page.getByRole('button', { name: 'Disable' })).toBeDisabled()
  await expect(page.getByText('Keep one active owner.')).toBeVisible()
})
