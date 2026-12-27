import { expect, test } from '@playwright/test'

test('extra lesson fees step in whole rupees and every save is confirmed', async ({ page }) => {
  const course = { id: 'c1', name: 'Car Learner', description: '', vehicle_class: 'car', lessons: 20, lesson_minutes: 45, fee_paise: 750000, extra_lesson_paise: 45000 }
  const writes = []
  let fail = false
  await page.route('**/api/v1/**', route => {
    const request = route.request()
    const path = new URL(request.url()).pathname
    if (path.endsWith('/auth/session')) return route.fulfill({ json: { access_token: 'x', user: { id: 'u', name: 'Owner', role: 'owner' } } })
    if (request.method() === 'PATCH') {
      if (fail) return route.fulfill({ status: 503, json: {} })
      writes.push(request.postDataJSON())
      Object.assign(course, request.postDataJSON())
      return route.fulfill({ json: course })
    }
    if (request.method() === 'POST') return route.fulfill({ status: 201, json: { ...course, id: 'c2', name: 'Highway' } })
    return route.fulfill({ json: { items: path.endsWith('/courses') ? [course] : [] } })
  })
  await page.goto('/app/courses')
  const fee = page.getByLabel('Extra lesson fee for Car Learner (INR)')
  const save = page.getByRole('button', { name: 'Save', exact: true })
  const toast = page.locator('.toast')

  await save.click()
  await expect(toast).toContainText('already')
  expect(writes).toEqual([])

  await fee.press('ArrowUp')
  await expect(fee).toHaveValue('451')
  await fee.press('ArrowDown')
  await fee.press('ArrowDown')
  await expect(fee).toHaveValue('449')
  await save.click()
  await expect(toast).toContainText('Car Learner: an extra lesson is now')
  expect(writes).toEqual([{ extra_lesson_paise: 44900 }])

  fail = true
  await fee.fill('500')
  await save.click()
  await expect(page.getByRole('alert')).toBeVisible()
  await expect(fee).toHaveValue('500')

  await page.getByRole('button', { name: 'Add course' }).click()
  const panel = page.getByRole('dialog', { name: 'Add course' })
  await panel.getByLabel('Course name').fill('Highway')
  await panel.getByRole('button', { name: 'Create course' }).click()
  await expect(panel).toBeHidden()
  await expect(toast).toContainText('Highway added.')
})
