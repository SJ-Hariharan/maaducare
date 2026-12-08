/**
 * Acceptance tests 1–5 + 9 through the real UI, against a running API + worker + Vite dev server.
 * Run: npm run e2e   (see docs/TEST_PLAN.md for the services that must be up)
 */
import { expect, test } from '@playwright/test'
import path from 'node:path'
import { fileURLToPath } from 'node:url'

const VIDEO = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '../../backend/tests/fixtures/chrome_mediarecorder_canvas.webm')
// Unique across parallel workers (Date.now() alone collides within one millisecond).
const phone = () => '97' + String(Math.floor(Math.random() * 1e8)).padStart(8, '0')

test('farmer registers, adds farm and animal, records a walking video and sees the processed result', async ({ page }) => {
  await page.goto('/register')
  await page.getByRole('button', { name: 'English' }).click()
  await page.getByLabel('Your name').fill('E2E Farmer')
  await page.getByLabel('Mobile number').fill(phone())
  await page.getByLabel('Password').fill('e2e-local-pass-1')
  await page.getByText(/I agree that MaaduCare stores/).click()
  await page.getByRole('button', { name: 'Create account' }).click()

  await expect(page).toHaveURL(/farms\/new/)
  await page.getByLabel('Farm name').fill('E2E Farm')
  await page.getByLabel('Village').fill('Testpatti')
  await page.getByRole('button', { name: 'Save' }).click()

  await expect(page).toHaveURL(/animals\/new/)
  for (const [i, id] of ['A1', 'A2', 'A3'].entries()) {
    if (i > 0) await page.goto('/animals/new')
    await page.getByLabel('Animal number (your own)').fill(id)
    await page.getByRole('button', { name: 'Save' }).click()
    await expect(page.getByRole('heading', { name: 'History' })).toBeVisible()
  }
  await page.goto('/animals')
  await expect(page.getByRole('link', { name: /A1/ })).toBeVisible()
  await expect(page.getByRole('link', { name: /A3/ })).toBeVisible()

  await page.getByRole('link', { name: /A1/ }).click()
  await page.getByRole('button', { name: 'Record' }).click()
  await page.getByRole('button', { name: /Walking video/ }).click()
  await page.locator('input[type=file][multiple]').setInputFiles(VIDEO)
  await expect(page.locator('video[controls]').first()).toBeVisible()
  await page.getByText('What did you notice?').click()
  await page.getByRole('radio', { name: 'Limping', exact: true }).click()
  await page.getByRole('button', { name: 'Send recording' }).click()

  await expect(page).toHaveURL(/recordings\//, { timeout: 30_000 })
  // Real backend status, polled until the worker finishes
  await expect(page.getByText(/Result ready|Please record again/).first()).toBeVisible({ timeout: 60_000 })
  await expect(page.getByText('Contact a veterinarian')).toBeVisible()
  // The video is a synthetic canvas animation with no cow: with the lameness model installed it must abstain with a
  // reason (never a score); without model files it reports the model as unavailable.
  const card = page.getByTestId('model-run-card').first()
  await expect(card.getByText(/Needs a new recording|Unavailable/)).toBeVisible({ timeout: 60_000 })
  await expect(card.getByText(/^\d\.\d+ \/ 5$/)).toHaveCount(0)

  await page.getByRole('button', { name: 'Open animal history' }).click()
  await expect(page.getByText('Recording checked')).toBeVisible()
  await expect(page.getByText('Health check').first()).toBeVisible()
})

test('a farmer cannot open another farmer\'s animal by changing the URL', async ({ page, request }) => {
  const mk = async (name: string) => {
    const r = await request.post('/api/v1/auth/register', { data: { phone: phone() + name.length, full_name: name, password: 'e2e-local-pass-1', consent_data_storage: true } })
    const tok = (await r.json()).access_token
    const h = { Authorization: `Bearer ${tok}` }
    const farm = await (await request.post('/api/v1/farms', { headers: h, data: { name: `${name} farm` } })).json()
    return { tok, h, farm }
  }
  const a = await mk('Owner A')
  const animal = await (await request.post(`/api/v1/farms/${a.farm.id}/animals`, { headers: a.h, data: { local_id: 'X1', species: 'cattle' } })).json()
  const b = await mk('Intruder B')
  expect((await request.get(`/api/v1/animals/${animal.id}`, { headers: b.h })).status()).toBe(404)
  await page.goto('/')
  await page.evaluate((t) => { localStorage.setItem('mc.token', t); localStorage.setItem('mc.lang', 'en') }, b.tok)
  await page.goto(`/animals/${animal.id}`)
  await expect(page.getByRole('alert')).toBeVisible() // 'not found' (shown in the account's language)
  await expect(page.getByText('X1')).toHaveCount(0)
})
