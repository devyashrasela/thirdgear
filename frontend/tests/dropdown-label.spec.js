import { expect, test } from '@playwright/test'

test('choosing the whole account shows its name on the dropdown', async ({ page }) => {
  await page.route('**/api/v1/**', route => {
    const path = new URL(route.request().url()).pathname
    if (path.endsWith('/auth/session')) return route.fulfill({ json: { access_token: 'x', user: { id: 'u', name: 'Owner', role: 'owner' } } })
    if (path.endsWith('/learners')) return route.fulfill({ json: { items: [{ id: 'a', name: 'Aarav', phone: '111' }] } })
    if (path.endsWith('/enrollments')) return route.fulfill({ json: { items: [{ id: 'e', learner_id: 'a', course: 'Car + Licence' }] } })
    if (path.endsWith('/billing')) return route.fulfill({ json: { due_paise: 0, paid_paise: 0, charged_paise: 0, charges: [], payments: [] } })
    return route.fulfill({ json: { items: [] } })
  })
  await page.goto('/app/billing?learnerId=a')
  const box = page.getByRole('button', { name: /^Invoice for/ })
  await expect(box).toContainText('Invoice the whole account')
  await box.click()
  await page.getByRole('option', { name: 'Invoice Car + Licence only' }).click()
  await expect(box).toContainText('Invoice Car + Licence only')
  await box.click()
  await page.getByRole('option', { name: 'Invoice the whole account' }).click()
  await expect(box).toContainText('Invoice the whole account')
})
