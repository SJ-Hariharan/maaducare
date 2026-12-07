/**
 * Farmer account management added in the 2026-11-26 review: edit farm and animal details, consent
 * withdrawal notes, and "sign out everywhere" (old tokens stop working).
 */
import { expect, test } from '@playwright/test'

// Unique across parallel workers (Date.now() alone collides within one millisecond).
const phone = () => '96' + String(Math.floor(Math.random() * 1e8)).padStart(8, '0')

test('farmer edits farm and animal details, then signs out everywhere', async ({ page, request }) => {
  const r = await request.post('/api/v1/auth/register', {
    data: { phone: phone(), full_name: 'Account Farmer', password: 'e2e-local-pass-1', consent_data_storage: true, preferred_language: 'en' },
  })
  expect(r.ok()).toBeTruthy()
  const { access_token } = await r.json()
  const h = { Authorization: `Bearer ${access_token}` }
  const farm = await (await request.post('/api/v1/farms', { headers: h, data: { name: 'Old name' } })).json()
  const animal = await (await request.post(`/api/v1/farms/${farm.id}/animals`, { headers: h, data: { local_id: 'K1', species: 'buffalo' } })).json()

  await page.goto('/')
  await page.evaluate((t) => { localStorage.setItem('mc.token', t); localStorage.setItem('mc.lang', 'en') }, access_token)
  await page.goto('/farms')
  await page.getByRole('link', { name: 'Edit' }).click()
  await page.getByLabel('Farm name').fill('Renamed farm')
  await page.getByRole('button', { name: 'Save' }).click()
  await expect(page.getByText('Renamed farm')).toBeVisible()

  await page.goto(`/animals/${animal.id}`)
  await page.getByRole('button', { name: 'Edit details' }).click()
  await page.getByLabel('Name', { exact: true }).fill('Kaveri')
  await page.getByRole('button', { name: 'Save' }).first().click()
  await expect(page.getByRole('heading', { name: 'Kaveri' })).toBeVisible()

  await page.goto('/settings')
  await expect(page.getByText(/also removes your earlier recordings from research use/)).toBeVisible()
  page.on('dialog', (d) => d.accept())
  await page.getByRole('button', { name: 'Sign out everywhere' }).click()
  await expect(page.getByRole('button', { name: 'Log in' })).toBeVisible()
  // the token issued before sign-out no longer works
  expect((await request.get('/api/v1/auth/me', { headers: h })).status()).toBe(401)
})
