import { expect, test, type APIRequestContext, type Page } from '@playwright/test'

const DEMO_PASS = process.env.MC_DEMO_PASSWORD ?? ''  // the password given to seed-demo on the disposable stack
const STAFF = { vet: '9000000002', insurer: '9000000003', coop: '9000000004' }
// Unique across parallel workers (Date.now() alone collides within one millisecond).
const phone = () => '95' + String(Math.floor(Math.random() * 1e8)).padStart(8, '0')

async function loginApi(request: APIRequestContext, p: string) {
  const r = await request.post('/api/v1/auth/login', { data: { phone: p, password: DEMO_PASS } })
  expect(r.status()).toBe(200)
  return { Authorization: `Bearer ${(await r.json()).access_token}` }
}

async function farmer(request: APIRequestContext) {
  const p = phone()
  const r = await request.post('/api/v1/auth/register', { data: { phone: p, full_name: 'Workflow Farmer', password: 'staff-e2e-pass', consent_data_storage: true } })
  expect(r.status()).toBe(201)
  const body = await r.json()
  const h = { Authorization: `Bearer ${body.access_token}` }
  const farm = await (await request.post('/api/v1/farms', { headers: h, data: { name: 'Workflow Farm', village: 'Testpatti' } })).json()
  const animal = await (await request.post(`/api/v1/farms/${farm.id}/animals`, { headers: h, data: { local_id: 'WF-1', species: 'cattle' } })).json()
  return { h, farm, animal }
}

async function useToken(page: Page, token: string) {
  await page.goto('/')
  await page.evaluate((t) => { localStorage.setItem('mc.token', t); localStorage.setItem('mc.lang', 'en') }, token)
}

async function uploadEvidencePhoto(request: APIRequestContext, headers: Record<string, string>, animalId: string) {
  const rec = await (await request.post('/api/v1/recordings', { headers, data: {
    animal_id: animalId, purpose: 'identity', consent_storage: true,
  } })).json()
  const photo = Buffer.from('/9j/4AAQSkZJRgABAQAAAQABAAD/2wBDAP//////////////////////////////////////////////////////////////////////////////////////2wBDAf//////////////////////////////////////////////////////////////////////////////////////wAARCAABAAEDASIAAhEBAxEB/8QAFQABAQAAAAAAAAAAAAAAAAAAAAv/xAAUEAEAAAAAAAAAAAAAAAAAAAAA/9oADAMBAAIQAxAAAAH/xAAUEAEAAAAAAAAAAAAAAAAAAAAA/9oACAEBAAEFAqf/xAAUEQEAAAAAAAAAAAAAAAAAAAAA/9oACAEDAQE/AX//xAAUEQEAAAAAAAAAAAAAAAAAAAAA/9oACAECAQE/AX//xAAUEAEAAAAAAAAAAAAAAAAAAAAA/9oACAEBAAY/Al//xAAUEAEAAAAAAAAAAAAAAAAAAAAA/9oACAEBAAE/IX//2Q==', 'base64')
  const slot = await (await request.post(`/api/v1/recordings/${rec.id}/media`, { headers, data: {
    kind: 'image', mime_type: 'image/jpeg', size_bytes: photo.length,
  } })).json()
  expect((await request.put(`/api/v1/media/${slot.id}/chunk?offset=0`, {
    headers: { ...headers, 'Content-Type': 'application/octet-stream' }, data: photo,
  })).status()).toBe(200)
  expect((await request.post(`/api/v1/media/${slot.id}/complete`, { headers })).status()).toBe(200)
  return slot.id as string
}

test('vet write scope, co-op overview, insurer overview, and immediate revocation', async ({ page, request }) => {
  const f = await farmer(request)
  const orgs = await (await request.get('/api/v1/organisations', { headers: f.h })).json()
  const orgFor = (kind: string) => orgs.find((o: { kind: string }) => o.kind === kind)
  const vetOrg = orgFor('veterinary')
  const coOpOrg = orgFor('cooperative')
  const insurerOrg = orgFor('insurer')
  const grant = async (org: { id: string }, scopes: Record<string, boolean>) => (await request.post(`/api/v1/farms/${f.farm.id}/grants`, { headers: f.h, data: { organisation_id: org.id, ...scopes } })).json()
  const vg = await grant(vetOrg, { can_view_health: true, can_view_media: true, can_add_health_records: true })
  await grant(coOpOrg, { can_view_profile: true, can_view_health: true })
  await grant(insurerOrg, { can_view_profile: true, can_view_media: true, can_review_insurance: true })
  const firstCase = await (await request.post('/api/v1/insurance/cases', { headers: f.h, data: { animal_id: f.animal.id, case_type: 'enrolment', description: 'Synthetic source case' } })).json()
  const kase = await (await request.post('/api/v1/insurance/cases', { headers: f.h, data: { animal_id: f.animal.id, case_type: 'enrolment', description: 'Synthetic staff workflow case' } })).json()
  const photoId = await uploadEvidencePhoto(request, f.h, f.animal.id)
  for (const caseId of [firstCase.id, kase.id]) {
    expect((await request.post(`/api/v1/insurance/cases/${caseId}/evidence`, { headers: f.h, data: {
      media_asset_id: photoId, role: 'registration_photo', note: 'Synthetic test evidence',
    } })).status()).toBe(201)
  }

  const vet = await loginApi(request, STAFF.vet)
  await useToken(page, (vet.Authorization.split(' ')[1]))
  await page.goto(`/staff/animals/${f.animal.id}`)
  await expect(page.getByText('Add veterinary record')).toBeVisible()
  await page.getByLabel('Findings').fill('Follow-up recorded (synthetic)')
  await page.getByRole('button', { name: 'Save' }).click()
  await expect(page.getByText('Done')).toBeVisible()
  const viewGrant = await request.post(`/api/v1/farms/${f.farm.id}/grants`, { headers: f.h, data: { organisation_id: vetOrg.id, can_view_health: true, can_view_media: true } })
  expect(viewGrant.status()).toBe(201)
  expect((await request.post(`/api/v1/animals/${f.animal.id}/vet-records`, { headers: vet, data: { visit_date: '2026-12-01', findings: 'Denied' } })).status()).toBe(404)

  const coop = await loginApi(request, STAFF.coop)
  expect((await (await request.get('/api/v1/institution/overview', { headers: coop })).json()).sections).toContain('health')
  const insurer = await loginApi(request, STAFF.insurer)
  expect((await (await request.get('/api/v1/institution/overview', { headers: insurer })).json()).sections).toEqual(['insurance'])
  await useToken(page, insurer.Authorization.slice('Bearer '.length))
  await page.goto('/staff/cases')
  await page.getByText(kase.reference).click()
  await expect(page.locator('img').first()).toBeVisible()
  const flag = page.locator('div.rounded-xl.border-l-4').filter({ has: page.getByRole('button', { name: 'Acknowledge' }) }).first()
  await expect(flag).toBeVisible()
  await flag.getByLabel('Reviewer note (required)').fill('Reviewed matching synthetic video')
  await flag.getByRole('button', { name: 'Acknowledge' }).click()
  await expect(page.getByText('Reviewed matching synthetic video')).toBeVisible()
  await page.getByRole('button', { name: 'Request more evidence' }).click()
  await page.getByRole('button', { name: /Video/ }).click()
  await page.getByLabel('Note', { exact: true }).fill('Please upload an additional clear recording')
  await page.getByRole('button', { name: 'Submit' }).click()
  await expect(page.getByText('Please upload an additional clear recording').first()).toBeVisible()
  await page.getByRole('button', { name: 'Record decision' }).click()
  await page.getByLabel('Reason (required)').fill('Synthetic review completed')
  await page.getByRole('button', { name: 'Submit' }).click()
  await expect(page.getByText('Synthetic review completed').first()).toBeVisible()

  await request.delete(`/api/v1/farms/${f.farm.id}/grants/${(await viewGrant.json()).id}`, { headers: f.h })
  await useToken(page, vet.Authorization.slice('Bearer '.length))
  await page.goto(`/staff/animals/${f.animal.id}`)
  await expect(page.getByText(/no longer shared with your organisation/i)).toBeVisible()
})
