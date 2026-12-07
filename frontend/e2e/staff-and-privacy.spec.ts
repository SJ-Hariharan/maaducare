/**
 * Staff case review, evidence flags, audit verification, job re-queue, privacy requests/erasure and
 * negative authorisation — through the real UI and API.
 *
 * Needs a DISPOSABLE instance with `python -m app.cli seed-demo` applied (labelled demo accounts) and
 * MC_DEMO_PASSWORD set to the password seed-demo used. It creates accounts, cases and an erasure. Synthetic media only.
 */
import { expect, test, type APIRequestContext, type Page } from '@playwright/test'
import { readFileSync } from 'node:fs'
import path from 'node:path'
import { fileURLToPath } from 'node:url'

const VIDEO = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '../../backend/tests/fixtures/chrome_mediarecorder_canvas.webm')
const DEMO_PASS = process.env.MC_DEMO_PASSWORD ?? ''  // the password given to seed-demo on the disposable stack
const ADMIN = '9000000005'
const INSURER = '9000000003'
const VET = '9000000002'
// Unique across parallel workers (Date.now() alone collides within one millisecond).
const phone = () => '96' + String(Math.floor(Math.random() * 1e8)).padStart(8, '0')

async function apiLogin(request: APIRequestContext, p: string, pw = DEMO_PASS) {
  const r = await request.post('/api/v1/auth/login', { data: { phone: p, password: pw } })
  expect(r.status(), `login ${p}`).toBe(200)
  return { Authorization: `Bearer ${(await r.json()).access_token}` }
}

async function newFarmer(request: APIRequestContext, name: string) {
  const ph = phone()
  const r = await request.post('/api/v1/auth/register', { data: { phone: ph, full_name: name, password: 'e2e-local-pass-1', consent_data_storage: true, preferred_language: 'en' } })
  expect(r.status()).toBe(201)
  const body = await r.json()
  const h = { Authorization: `Bearer ${body.access_token}` }
  const farm = await (await request.post('/api/v1/farms', { headers: h, data: { name: `${name} farm`, village: 'Testpatti' } })).json()
  return { h, farm, phone: ph, token: body.access_token as string, user: body.user }
}

async function uiLogin(page: Page, p: string, pw = DEMO_PASS) {
  await page.goto('/')
  await page.evaluate(() => { localStorage.clear(); localStorage.setItem('mc.lang', 'en') })
  await page.goto('/')
  await page.getByLabel('Mobile number').fill(p)
  await page.getByLabel('Password').fill(pw)
  await page.getByRole('button', { name: 'Log in' }).click()
  await expect(page).toHaveURL(/\/staff/)  // staff accounts land on the staff dashboard
}

async function useToken(page: Page, token: string) {
  await page.goto('/')
  await page.evaluate((t) => { localStorage.setItem('mc.token', t); localStorage.setItem('mc.lang', 'en') }, token)
}

async function uploadAndSubmit(request: APIRequestContext, h: Record<string, string>, body: Record<string, unknown>,
                               file: Buffer, mime = 'video/webm') {
  const rec = await (await request.post('/api/v1/recordings', { headers: h, data: { consent_storage: true, ...body } })).json()
  const slot = await (await request.post(`/api/v1/recordings/${rec.id}/media`, { headers: h, data: { kind: 'video', mime_type: mime, size_bytes: file.length } })).json()
  expect((await request.put(`/api/v1/media/${slot.id}/chunk?offset=0`, { headers: { ...h, 'Content-Type': 'application/octet-stream' }, data: file })).status()).toBe(200)
  expect((await request.post(`/api/v1/media/${slot.id}/complete`, { headers: h })).status()).toBe(200)
  expect((await request.post(`/api/v1/recordings/${rec.id}/submit`, { headers: h })).status()).toBe(200)
  await expect.poll(async () => (await (await request.get(`/api/v1/recordings/${rec.id}`, { headers: h })).json()).status,
    { timeout: 90_000 }).toMatch(/COMPLETED|INCONCLUSIVE|FAILED/)
  return rec.id as string
}

test('privacy request: farmer files it in the UI, operator answers it, farmer sees the reply', async ({ page, request }) => {
  const f = await newFarmer(request, 'Privacy Farmer')
  await useToken(page, f.token)
  await page.goto('/settings')
  await expect(page.getByRole('heading', { name: 'Privacy notice' })).toBeVisible()
  await expect(page.getByText('Not published yet')).toHaveCount(2)  // no invented organisation or contact
  await expect(page.getByText(/This notice is a draft/)).toBeVisible()
  await page.getByLabel('What do you need?').selectOption('correction')
  await page.getByLabel(/Details \(optional\)/).fill('Animal breed is wrong (e2e)')
  await page.getByRole('button', { name: 'Send request' }).click()
  await expect(page.getByText('Request received. You can follow it below.')).toBeVisible()
  await expect(page.getByLabel('My requests').getByText('Correct my data')).toBeVisible()

  await uiLogin(page, ADMIN)
  await page.goto('/staff/privacy')  // phone viewport: the staff menu is collapsed
  const reqId = (await (await request.get('/api/v1/privacy/requests', { headers: f.h })).json())[0].id
  const card = page.getByTestId(`privacy-request-${reqId}`)
  await expect(card.getByText('Animal breed is wrong (e2e)')).toBeVisible()  // requester's words reach staff
  await card.getByLabel('Status').selectOption('completed')
  await card.getByLabel('Reply shown to the requester').fill('Breed corrected by staff (e2e)')
  await card.getByRole('button', { name: 'Save' }).click()
  await expect(card.getByText('Completed')).toBeVisible()
  await expect(card.getByRole('button', { name: 'Save' })).toHaveCount(0)  // closed requests can no longer be edited

  const mine = await (await request.get('/api/v1/privacy/requests', { headers: f.h })).json()
  expect(mine[0].status).toBe('completed')
  expect(mine[0].response_note).toBe('Breed corrected by staff (e2e)')
})

test('erasure: operator must type ERASE; afterwards the account cannot sign in', async ({ page, request }) => {
  const f = await newFarmer(request, 'Erase Farmer')
  const req = await (await request.post('/api/v1/privacy/requests', { headers: f.h, data: { kind: 'erasure' } })).json()
  await uiLogin(page, ADMIN)
  await page.goto('/staff/privacy')
  const card = page.getByTestId(`privacy-request-${req.id}`)
  const erase = card.getByRole('button', { name: 'Erase now' })
  await expect(erase).toBeDisabled()
  await card.getByLabel('Type ERASE to confirm').fill('ERASE')
  await erase.click()
  await expect(card.getByText('Completed')).toBeVisible()
  expect((await request.post('/api/v1/auth/login', { data: { phone: f.phone, password: 'e2e-local-pass-1' } })).status()).toBe(401)
  const ah = await apiLogin(request, ADMIN)
  const all = await (await request.get('/api/v1/admin/privacy/requests', { headers: ah })).json()
  expect(all.find((r: { id: string }) => r.id === req.id).erasure_report.account_anonymised).toBe(true)
})

test('insurer reviews a case: sees the duplicate flag, acknowledges it, records a decision', async ({ page, request }) => {
  const f = await newFarmer(request, 'Claim Farmer')
  const mk = async (id: string) => (await (await request.post(`/api/v1/farms/${f.farm.id}/animals`, { headers: f.h, data: { local_id: id, species: 'cattle' } })).json()).id
  const [a1, a2] = [await mk('C1'), await mk('C2')]
  const orgs = await (await request.get('/api/v1/organisations', { headers: f.h })).json()
  const insurerOrg = orgs.find((o: { kind: string }) => o.kind === 'insurer')
  expect((await request.post(`/api/v1/farms/${f.farm.id}/grants`, { headers: f.h, data: { organisation_id: insurerOrg.id, can_view_profile: true, can_view_media: true, can_review_insurance: true } })).status()).toBe(201)
  const kase = await (await request.post('/api/v1/insurance/cases', { headers: f.h, data: { animal_id: a1, case_type: 'death_claim', description: 'e2e synthetic claim' } })).json()
  const video = readFileSync(VIDEO)
  await uploadAndSubmit(request, f.h, { animal_id: a2, purpose: 'mobility' }, video)
  await uploadAndSubmit(request, f.h, { animal_id: a1, purpose: 'insurance', insurance_case_id: kase.id }, video)

  await uiLogin(page, INSURER)
  await page.goto('/staff/cases')
  await page.getByText(kase.reference).click()
  await expect(page.getByText('Same file submitted again').or(page.getByText('Same file used for another animal')).first()).toBeVisible()
  // A flag is a review aid: the case is still undecided.
  await expect(page.getByText(/Submitted|Under review/).first()).toBeVisible()
  const flag = page.locator('div.rounded-xl.border-l-4').filter({ has: page.getByRole('button', { name: 'Acknowledge' }) }).first()
  await flag.getByLabel('Reviewer note (required)').fill('Same synthetic test video on purpose (e2e)')
  await flag.getByRole('button', { name: 'Acknowledge' }).click()
  await expect(page.getByText('Same synthetic test video on purpose (e2e)').first()).toBeVisible()

  await page.getByRole('button', { name: 'Record decision' }).click()
  await page.getByLabel('Decision').selectOption('needs_more_information')
  await page.getByLabel('Reason (required)').fill('Need a clear ear-tag photo (e2e)')
  await page.getByRole('button', { name: 'Submit' }).click()
  await expect(page.getByText('Need a clear ear-tag photo (e2e)').first()).toBeVisible()
  const detail = await (await request.get(`/api/v1/insurance/cases/${kase.id}`, { headers: await apiLogin(request, INSURER) })).json()
  expect(detail.flags.some((x: { status: string }) => x.status === 'acknowledged')).toBe(true)
})

test('platform admin verifies the audit chain and re-queues a failed job', async ({ page, request }) => {
  const f = await newFarmer(request, 'Job Farmer')
  const a = (await (await request.post(`/api/v1/farms/${f.farm.id}/animals`, { headers: f.h, data: { local_id: 'J1', species: 'buffalo' } })).json()).id
  // Valid MP4 magic bytes, garbage body: accepted by the API, rejected by the media sandbox → permanent failure.
  const junk = Buffer.concat([Buffer.from([0, 0, 0, 0x18]), Buffer.from('ftypmp42'), Buffer.alloc(20_000, 7)])
  const recId = await uploadAndSubmit(request, f.h, { animal_id: a, purpose: 'mobility' }, junk, 'video/mp4')
  const rec = await (await request.get(`/api/v1/recordings/${recId}`, { headers: f.h })).json()
  expect(rec.status).toBe('FAILED')
  expect(rec.status_detail).toMatch(/video_unreadable/)

  await uiLogin(page, ADMIN)
  await page.goto('/staff/audit')
  await page.getByRole('button', { name: 'Verify chain' }).click()
  await expect(page.getByText(/Audit chain verified: \d+ events, no modifications detected/)).toBeVisible()

  await page.goto('/staff/jobs')
  const jobCard = page.locator('div', { hasText: 'video_unreadable' }).filter({ has: page.getByRole('button', { name: 'Re-queue' }) }).last()
  await jobCard.getByRole('button', { name: 'Re-queue' }).click()
  const ah = await apiLogin(request, ADMIN)
  await expect.poll(async () => (await (await request.get('/api/v1/admin/audit?limit=50', { headers: ah })).json())
    .some((e: { action: string }) => e.action === 'job.requeue')).toBe(true)
  // Admin reads are audited too.
  const audit = await (await request.get('/api/v1/admin/audit?limit=200', { headers: ah })).json()
  expect(audit.some((e: { action: string }) => e.action === 'admin.read')).toBe(true)
})

test('negative authorisation: wrong role, wrong organisation, revoked grant', async ({ request }) => {
  const f = await newFarmer(request, 'Authz Farmer')
  const a = (await (await request.post(`/api/v1/farms/${f.farm.id}/animals`, { headers: f.h, data: { local_id: 'Z1', species: 'cattle' } })).json()).id
  const vet = await apiLogin(request, VET)
  const ins = await apiLogin(request, INSURER)
  // not shared with anyone yet
  expect((await request.get(`/api/v1/farms/${f.farm.id}`, { headers: vet })).status()).toBe(404)
  expect((await request.get(`/api/v1/animals/${a}`, { headers: ins })).status()).toBe(404)
  // roles
  expect((await request.get('/api/v1/admin/privacy/requests', { headers: f.h })).status()).toBe(403)
  expect((await request.get('/api/v1/admin/jobs', { headers: ins })).status()).toBe(403)
  expect((await request.get('/api/v1/admin/audit', { headers: vet })).status()).toBe(403)
  // share profile only with the insurer, then revoke
  const orgs = await (await request.get('/api/v1/organisations', { headers: f.h })).json()
  const insurerOrg = orgs.find((o: { kind: string }) => o.kind === 'insurer')
  const g = await (await request.post(`/api/v1/farms/${f.farm.id}/grants`, { headers: f.h, data: { organisation_id: insurerOrg.id, can_view_profile: true } })).json()
  expect((await request.get(`/api/v1/animals/${a}`, { headers: ins })).status()).toBe(200)
  expect((await request.get(`/api/v1/animals/${a}/observations`, { headers: ins })).status()).toBe(404)  // no health scope
  expect((await request.delete(`/api/v1/farms/${f.farm.id}/grants/${g.id}`, { headers: f.h })).status()).toBe(204)
  expect((await request.get(`/api/v1/animals/${a}`, { headers: ins })).status()).toBe(404)
  // staff cannot write farm data even with access
  expect((await request.post(`/api/v1/farms/${f.farm.id}/animals`, { headers: ins, data: { local_id: 'X', species: 'cattle' } })).status()).toBe(404)
})
