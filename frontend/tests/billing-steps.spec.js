import { expect, test } from '@playwright/test'

test('billing amounts step in whole rupees and can still clear a balance with paise', async ({ page }) => {
  const writes = []
  await page.route('**/api/v1/**', route => {
    const path = new URL(route.request().url()).pathname
    if (path.endsWith('/auth/session')) return route.fulfill({ json: { access_token: 'x', user: { id: 'u', name: 'Owner', role: 'owner' } } })
    if (path.endsWith('/learners')) return route.fulfill({ json: { items: [{ id: 'a', name: 'Aarav', phone: '111' }] } })
    if (path.endsWith('/billing')) return route.fulfill({ json: { due_paise: 575078, paid_paise: 0, charged_paise: 575078, charges: [], payments: [] } })
    if (route.request().method() === 'POST') {
      writes.push(route.request().postDataJSON())
      return route.fulfill({ status: 201, json: {} })
    }
    return route.fulfill({ json: { items: [] } })
  })
  await page.goto('/app/billing?learnerId=a')

  for (const label of ['Charge total (INR)', 'Government fee included (INR)']) {
    const box = page.getByLabel(label)
    await box.fill('450')
    await box.press('ArrowUp')
    await expect(box).toHaveValue('451')
  }

  await page.getByRole('button', { name: 'Record payment' }).click()
  const panel = page.getByRole('dialog', { name: 'Record payment' })
  const amount = panel.getByLabel('Amount (INR)')
  await amount.press('ArrowUp')
  await expect(amount).toHaveValue('1')
  await amount.press('ArrowDown')
  await panel.getByRole('button', { name: 'Record payment' }).click()
  await expect(page.getByText('Enter an amount above zero.').first()).toBeVisible()
  expect(writes).toEqual([])

  await amount.fill('5750.78')
  await panel.getByRole('button', { name: 'Record payment' }).click()
  await expect.poll(() => writes.map(w => w.amount_paise)).toEqual([575078])
})
