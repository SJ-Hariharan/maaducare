import { expect, test, type APIRequestContext, type Page } from '@playwright/test'

const STAFF = { vet: '9000000002', insurer: '9000000003' }
const PASS = 'demo-pass-2026'
const phone = () => '96' + String(Math.floor(Math.random() * 1e8)).padStart(8, '0')
async function farmer(request: APIRequestContext) {
  const reg = await request.post('/api/v1/auth/register', { data: { phone: phone(), full_name: 'Model Journey', password: 'model-e2e-pass', consent_data_storage: true } })
  const tok = await reg.json(); const h = { Authorization: `Bearer ${tok.access_token}` }
  const farm = await (await request.post('/api/v1/farms', { headers: h, data: { name: 'Model Farm' } })).json()
  const animal = await (await request.post(`/api/v1/farms/${farm.id}/animals`, { headers: h, data: { local_id: 'M-1', species: 'cattle' } })).json()
  return { h, farm, animal }
}
async function token(page: Page, access: string) { await page.goto('/'); await page.evaluate((x) => { localStorage.setItem('mc.token', x); localStorage.setItem('mc.lang', 'en') }, access) }
async function upload(page: Page, animalId: string, purposeLabel: string, fileEnv: string, mode?: string) {
  const file = process.env[fileEnv]
  test.skip(!file, `Skipped: set ${fileEnv} to a decodable cattle media file to run this model journey.`)
  await page.goto(`/record?animal=${animalId}`)
  await page.getByRole('button', { name: new RegExp(purposeLabel) }).click()
  if (mode) await page.getByRole('button', { name: mode }).click()
  await page.locator('input[type=file][multiple]').setInputFiles(file!)
  await page.getByRole('button', { name: /Send recording/ }).click()
  await expect(page).toHaveURL(/recordings\//, { timeout: 30_000 })
  await expect(page.getByText(/Model results/)).toBeVisible({ timeout: 180_000 })
}
async function login(request: APIRequestContext, phoneNo: string) { return (await request.post('/api/v1/auth/login', { data: { phone: phoneNo, password: PASS } })).json() }

test('journey 1: walking video, lameness result, vet correction', async ({ page, request }) => {
  test.skip(!process.env.MC_E2E_LAMENESS_VIDEO, 'Skipped: set MC_E2E_LAMENESS_VIDEO to run the lameness journey.')
  const f = await farmer(request); const orgs=await (await request.get('/api/v1/organisations',{headers:f.h})).json(); const vetOrg=orgs.find((o:{kind:string})=>o.kind==='veterinary')
  await request.post(`/api/v1/farms/${f.farm.id}/grants`,{headers:f.h,data:{organisation_id:vetOrg.id,can_view_profile:true,can_view_health:true,can_view_media:true,can_add_health_records:true}})
  await token(page, f.h.Authorization.slice(7))
  await upload(page, f.animal.id, 'Walking', 'MC_E2E_LAMENESS_VIDEO')
  await expect(page.getByText(/UBC 1–5/)).toBeVisible()
  const vet = await login(request, STAFF.vet); await token(page, vet.access_token); await page.reload()
  await expect(page.getByText(/Corrected value/).first()).toBeVisible()
})

test('journey 2: muzzle enrol then query and human candidate decision', async ({ page, request }) => {
  test.skip(!process.env.MC_E2E_MUZZLE_ENROL || !process.env.MC_E2E_MUZZLE_QUERY, 'Skipped: set MC_E2E_MUZZLE_ENROL and MC_E2E_MUZZLE_QUERY to run the identity journey.')
  const f = await farmer(request); await token(page, f.h.Authorization.slice(7))
  await upload(page, f.animal.id, 'Identity', 'MC_E2E_MUZZLE_ENROL', 'Enrol this animal')
  await page.goto(`/record?animal=${f.animal.id}`); await page.getByRole('button', { name: /Identity/ }).click(); await page.getByRole('button', { name: 'Find a match' }).click()
  await page.locator('input[type=file][multiple]').setInputFiles(process.env.MC_E2E_MUZZLE_QUERY!)
  await page.getByRole('button', { name: /Send recording/ }).click(); await expect(page).toHaveURL(/recordings\//, { timeout: 30_000 })
  await expect(page.getByText(/Similarity \(not a probability\)/)).toBeVisible({ timeout: 180_000 })
  await page.getByLabel('Note').fill('Checked in person'); await page.getByRole('button', { name: 'Confirm' }).click()
})

test('journey 3: body condition photo and BCS result', async ({ page, request }) => {
  test.skip(!process.env.MC_E2E_BCS_PHOTO, 'Skipped: set MC_E2E_BCS_PHOTO to run the body condition journey.')
  const f = await farmer(request); await token(page, f.h.Authorization.slice(7)); await upload(page, f.animal.id, 'Body condition', 'MC_E2E_BCS_PHOTO')
  await expect(page.getByText(/Ferguson 5-point/)).toBeVisible()
})

test('journey 4: insurer case shows decision-support-only model section', async ({ page, request }) => {
  test.skip(!process.env.MC_E2E_LAMENESS_VIDEO, 'Skipped: set MC_E2E_LAMENESS_VIDEO to prepare case model output.')
  const f = await farmer(request); const organisations = await (await request.get('/api/v1/organisations', { headers: f.h })).json(); const org=organisations.find((o:{kind:string})=>o.kind==='insurer')
  await request.post(`/api/v1/farms/${f.farm.id}/grants`, { headers:f.h, data:{organisation_id:org.id,can_view_profile:true,can_view_health:true,can_view_media:true,can_review_insurance:true} })
  const kase = await (await request.post('/api/v1/insurance/cases',{headers:f.h,data:{animal_id:f.animal.id,case_type:'enrolment'}})).json()
  await token(page,f.h.Authorization.slice(7)); await upload(page,f.animal.id,'Walking','MC_E2E_LAMENESS_VIDEO')
  const insurer=await login(request,STAFF.insurer); await token(page,insurer.access_token); await page.goto(`/staff/cases/${kase.id}`)
  await expect(page.getByText(/Model outputs \(decision support only\)/)).toBeVisible(); await expect(page.getByText(/never decide an insurance claim/)).toBeVisible()
  await page.getByRole('button',{name:'Video'}).click(); await page.getByLabel('Insurer note').fill('Please provide a recent walking video.')
  await page.getByRole('button',{name:'Submit'}).click(); await expect(page.getByText('Evidence requested')).toBeVisible()
  await token(page,f.h.Authorization.slice(7)); await page.goto(`/record?animal=${f.animal.id}&case=${kase.id}`); await page.getByRole('button',{name:/Insurance/}).click()
  await page.locator('input[type=file][multiple]').setInputFiles(process.env.MC_E2E_LAMENESS_VIDEO!)
  await page.getByRole('button',{name:/Send recording/}).click(); await expect(page).toHaveURL(/recordings\//,{timeout:30_000})
  await token(page,insurer.access_token); await page.goto(`/staff/cases/${kase.id}`)
  await page.getByRole('button',{name:'Record decision'}).click(); await page.getByLabel('Reason').fill('Reviewed all submitted evidence.')
  await page.getByRole('button',{name:'Submit'}).click(); await expect(page.getByText('Verified')).toBeVisible()
  const popup=page.waitForEvent('popup'); await page.getByRole('button',{name:'Export case'}).click(); const report=await popup; await expect(report.locator('body')).toContainText('Model outputs (decision support only)')
})
