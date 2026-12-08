/**
 * Full-stack model journeys with REAL cattle media through the phone UI, the API, the RQ worker and the media
 * sandbox (ONNX models). Needs: API + worker + dev server (docs/TEST_PLAN.md), model files installed
 * (`python -m app.cli models-verify` all ok), and MC_E2E_MEDIA_DIR pointing at the sample media retrieved with
 * docs/submission/SAMPLE_MEDIA.md. Without MC_E2E_MEDIA_DIR every journey is skipped (never silently passed).
 */
import path from 'node:path'
import { expect, test, type APIRequestContext, type Locator, type Page } from '@playwright/test'

const DIR = process.env.MC_E2E_MEDIA_DIR
const media = (f: string) => path.join(DIR ?? '', f)
const STAFF = { vet: '9000000002', insurer: '9000000003' }
const PASS = process.env.MC_DEMO_PASSWORD ?? ''  // the password given to seed-demo on the disposable stack
const phone = () => '96' + String(Math.floor(Math.random() * 1e8)).padStart(8, '0')
type Farmer = { h: Record<string, string>; token: string; farm: { id: string }; userId: string }

test.skip(!DIR, 'Skipped: set MC_E2E_MEDIA_DIR to the directory of real sample media (docs/submission/SAMPLE_MEDIA.md).')
test.setTimeout(600_000)

async function newFarmer(request: APIRequestContext, name: string): Promise<Farmer> {
  const reg = await request.post('/api/v1/auth/register', { data: { phone: phone(), full_name: name, password: 'model-e2e-pass', consent_data_storage: true, preferred_language: 'en' } })
  expect(reg.status()).toBe(201)
  const body = await reg.json(); const h = { Authorization: `Bearer ${body.access_token}` }
  const farm = await (await request.post('/api/v1/farms', { headers: h, data: { name: `${name} farm`, village: 'Testpatti' } })).json()
  return { h, token: body.access_token, farm, userId: body.user.id }
}
async function animal(request: APIRequestContext, f: Farmer, localId: string) {
  const r = await request.post(`/api/v1/farms/${f.farm.id}/animals`, { headers: f.h, data: { local_id: localId, name: `Cow ${localId}`, species: 'cattle' } })
  expect(r.status()).toBe(201); return r.json()
}
async function orgId(request: APIRequestContext, f: Farmer, kind: string) {
  return (await (await request.get('/api/v1/organisations', { headers: f.h })).json()).find((o: { kind: string }) => o.kind === kind).id
}
async function staffToken(request: APIRequestContext, p: string) {
  return (await (await request.post('/api/v1/auth/login', { data: { phone: p, password: PASS } })).json()).access_token as string
}
async function useToken(page: Page, token: string) {
  await page.goto('/'); await page.evaluate((x) => { localStorage.setItem('mc.token', x); localStorage.setItem('mc.lang', 'en') }, token)
}
/** Record through the phone UI; returns the model-run cards once the worker has written every model result. */
async function record(page: Page, animalId: string, purpose: RegExp, files: string[], opts: { mode?: string; caseId?: string } = {}) {
  await page.goto(`/record?animal=${animalId}${opts.caseId ? `&case=${opts.caseId}` : ''}`)
  await page.getByRole('button', { name: purpose }).click()
  if (opts.mode) await page.getByRole('button', { name: opts.mode }).click()
  await page.locator('input[type=file][multiple]').setInputFiles(files.map(media))
  await page.getByRole('button', { name: /Send recording/ }).click()
  await expect(page).toHaveURL(/\/recordings\/[0-9a-f-]+$/, { timeout: 60_000 })
  const cards = page.getByTestId('model-run-card')
  await expect(cards).toHaveCount(files.length, { timeout: 300_000 })
  return { cards, recordingId: page.url().split('/').pop()! }
}
async function expectCommonFields(card: Locator, task: string) {
  await expect(card.getByText(new RegExp(`maaducare-${task} · 1\\.0\\.0`))).toBeVisible()
  await expect(card.getByText(/What to do next:/)).toBeVisible()
  await expect(card.getByText('Model output is decision support only and does not decide a claim or diagnose disease.')).toBeVisible()
}

test('journey 1: walking video → lameness result → farmer history → vet correction; bad videos abstain', async ({ page, request }) => {
  const f = await newFarmer(request, 'Lameness Journey'); const cow = await animal(request, f, 'L-1')
  await request.post(`/api/v1/farms/${f.farm.id}/grants`, { headers: f.h, data: { organisation_id: await orgId(request, f, 'veterinary'), can_view_profile: true, can_view_health: true, can_view_media: true, can_add_health_records: true } })
  await useToken(page, f.token)

  const { cards } = await record(page, cow.id, /Walking video/, ['walk_ubc_5087.mp4'])
  const card = cards.first()
  await expect(card.getByText('Result available')).toBeVisible()
  await expectCommonFields(card, 'lameness-gait')
  await expect(card.getByText('Input quality: Accepted')).toBeVisible()
  await expect(card.getByText(/^\d\.\d+ \/ 5$/)).toBeVisible()                        // measured output
  await expect(card.getByText(/UBC.*(No concern|Possible concern|Likely lame)/)).toBeVisible() // scale + category
  await expect(card.getByText(/^80%: /)).toBeVisible()                                   // uncertainty
  const score = Number((await card.getByText(/^\d\.\d+ \/ 5$/).innerText()).split(' ')[0])
  expect(score).toBeGreaterThanOrEqual(1); expect(score).toBeLessThanOrEqual(5)

  // Farmer history shows the result.
  await page.goto(`/animals/${cow.id}`)
  await expect(page.getByTestId('model-run-card').first().getByText(/^\d\.\d+ \/ 5$/)).toBeVisible()

  // Wrong inputs must abstain with a reason, never score: two cows side by side; camera rotated; cow leaving frame.
  for (const [file, reason] of [['neg_two_cows.mp4', 'More than one animal is visible.'], ['neg_rotated.mp4', 'No animal was found.'], ['neg_cow_leaving.mp4', 'The animal is not walking.']] as const) {
    const neg = (await record(page, cow.id, /Walking video/, [file])).cards.first()
    await expect(neg.getByText('Needs a new recording')).toBeVisible()
    await expect(neg.getByText(new RegExp(reason.replace('.', '\\.')))).toBeVisible()
    await expect(neg.getByText(/^\d\.\d+ \/ 5$/)).toHaveCount(0)
  }

  // The authorised vet corrects the model result on the staff animal page.
  await useToken(page, await staffToken(request, STAFF.vet))
  await page.goto(`/staff/animals/${cow.id}`)
  const vetCard = page.getByTestId('model-run-card').filter({ hasText: /\d\.\d+ \/ 5/ }).first()
  await vetCard.getByLabel('Corrected value').selectOption({ label: 'Likely lame' })
  await vetCard.getByLabel('Note').fill('Observed arched back and short strides on farm visit')
  await vetCard.getByRole('button', { name: 'Save correction' }).click()
  await expect(vetCard.getByText('Vet-corrected: Likely lame')).toBeVisible()

  // Farmer sees the vet correction; the model output itself is unchanged.
  await useToken(page, f.token); await page.goto(`/animals/${cow.id}`)
  const farmerCard = page.getByTestId('model-run-card').filter({ hasText: /\d\.\d+ \/ 5/ }).first()
  await expect(farmerCard.getByText('Vet-corrected: Likely lame')).toBeVisible()
  await expect(farmerCard.getByText(`${score} / 5`)).toBeVisible()
  await expect(farmerCard.getByRole('button', { name: 'Save correction' })).toHaveCount(0) // farmers cannot correct
})

test('journey 2: muzzle enrol → duplicate / poor photo → query (changed camera, new animal, no enrolment) → human decision', async ({ page, request }) => {
  const f = await newFarmer(request, 'Identity Journey')
  const enrolled = await animal(request, f, 'M-1'); const unknown = await animal(request, f, 'Q-1')
  await useToken(page, f.token)

  const enrol = await record(page, enrolled.id, /Muzzle photo/, ['muzzle_0600_enrol_1.jpg', 'muzzle_0600_enrol_2.jpg', 'muzzle_0600_enrol_3.jpg'], { mode: 'Enrol this animal' })
  for (const c of await enrol.cards.all()) { await expect(c.getByText('Result available')).toBeVisible(); await expectCommonFields(c, 'muzzle-embed') }
  expect((await (await request.get(`/api/v1/animals/${enrolled.id}/muzzle-templates`, { headers: f.h })).json()).count).toBe(3)

  // Duplicate photo: same bytes are not enrolled again.
  const dup = await record(page, enrolled.id, /Muzzle photo/, ['muzzle_0600_enrol_1.jpg'], { mode: 'Enrol this animal' })
  await expect(dup.cards.first().getByText('This is the same image as an enrolled photo.')).toBeVisible()
  // Poor photos are refused with a reason and nothing is enrolled.
  for (const [file, reason] of [['neg_muzzle_blur.jpg', 'The image is blurry.'], ['neg_muzzle_dark.jpg', 'The image or video is too dark.'], ['neg_side_frame.jpg', 'The muzzle is not centred.']] as const) {
    const bad = await record(page, enrolled.id, /Muzzle photo/, [file], { mode: 'Enrol this animal' })
    await expect(bad.cards.first().getByText('Needs a new recording')).toBeVisible()
    await expect(bad.cards.first().getByText(new RegExp(reason.replace('.', '\\.')))).toBeVisible()
  }
  expect((await (await request.get(`/api/v1/animals/${enrolled.id}/muzzle-templates`, { headers: f.h })).json()).count).toBe(3)

  // Changed camera (DJI vs enrolment DSCF): a candidate for human review, with similarity and threshold shown.
  const q1 = (await record(page, unknown.id, /Muzzle photo/, ['muzzle_0600_query_dji.jpg'], { mode: 'Find a match' })).cards.first()
  await expect(q1.getByText('Candidate for human review')).toBeVisible()
  await expect(q1.getByText('This does not change ownership, animal records, or identifiers.')).toBeVisible()
  await expect(q1.getByText('Cow M-1')).toBeVisible()
  await expect(q1.getByText(/Similarity \(not a probability\): 0\.\d{3} · Above review threshold · review threshold: 0\.530/)).toBeVisible()
  await q1.getByLabel('Note').fill('Compared muzzle ridges in person')
  await q1.getByRole('button', { name: 'Confirm' }).click()
  await expect(q1.getByText(/Human decision recorded: Confirm/)).toBeVisible()

  // A different (new) animal: whatever the model shows, the human rejects; nothing about M-1 changes.
  const q2 = (await record(page, unknown.id, /Muzzle photo/, ['muzzle_newanimal_query.jpg'], { mode: 'Find a match' })).cards.first()
  await expect(q2.getByText('Result available')).toBeVisible()
  const offered = await q2.getByRole('button', { name: 'Reject' }).count()
  if (offered > 0) {
    await q2.getByLabel('Note').fill('Different animal: ear notch and coat do not match')
    await q2.getByRole('button', { name: 'Reject' }).click()
    await expect(q2.getByText(/Human decision recorded: Reject/)).toBeVisible()
  } else {
    await expect(q2.getByText(/No enrolled animal is similar enough to review/)).toBeVisible()
  }
  const m1 = await (await request.get(`/api/v1/animals/${enrolled.id}`, { headers: f.h })).json()
  expect(m1.farm_id).toBe(f.farm.id); expect(m1.local_id).toBe('M-1')

  // No enrolment: another farmer's gallery is empty (enrolments on other farms are never searched).
  const other = await newFarmer(request, 'Empty Gallery'); const oc = await animal(request, other, 'X-1')
  await useToken(page, other.token)
  const q3 = (await record(page, oc.id, /Muzzle photo/, ['muzzle_0600_query_dji.jpg'], { mode: 'Find a match' })).cards.first()
  await expect(q3.getByText('No enrolled animal was found.')).toBeVisible()
  await expect(q3.getByText('Cow M-1')).toHaveCount(0)
})

test('journey 3: body photo → BCS with scale and uncertainty → vet correction; wrong view abstains', async ({ page, request }) => {
  const f = await newFarmer(request, 'BCS Journey'); const cow = await animal(request, f, 'B-1')
  await request.post(`/api/v1/farms/${f.farm.id}/grants`, { headers: f.h, data: { organisation_id: await orgId(request, f, 'veterinary'), can_view_profile: true, can_view_health: true, can_view_media: true, can_add_health_records: true } })
  await useToken(page, f.token)
  const { cards } = await record(page, cow.id, /Body condition photo/, [process.env.MC_E2E_BCS_PHOTO ?? 'bcs_test_mid_11108_bcs3.5.jpg'])
  const card = cards.first()
  await expect(card.getByText('Result available')).toBeVisible()
  await expectCommonFields(card, 'bcs')
  await expect(card.getByText(/^\d\.\d+ \/ 5$/)).toBeVisible()
  await expect(card.getByText(/5-point/)).toBeVisible()
  await expect(card.getByText(/^80%: /)).toBeVisible()
  const neg = (await record(page, cow.id, /Body condition photo/, ['neg_side_frame.jpg'])).cards.first()
  await expect(neg.getByText('Needs a new recording')).toBeVisible()
  await expect(neg.getByText(/The animal is not shown from behind and above\./)).toBeVisible()

  await useToken(page, await staffToken(request, STAFF.vet)); await page.goto(`/staff/animals/${cow.id}`)
  const vetCard = page.getByTestId('model-run-card').filter({ hasText: /\d\.\d+ \/ 5/ }).first()
  await vetCard.getByLabel('Corrected value').selectOption('3.25')
  await vetCard.getByLabel('Note').fill('Palpated loin and tailhead; slightly thinner than estimated')
  await vetCard.getByRole('button', { name: 'Save correction' }).click()
  await expect(vetCard.getByText('Vet-corrected: 3.25')).toBeVisible()
})

test('journey 4: insurance case → model output as decision support → evidence request → farmer response → human decision → report', async ({ page, request }) => {
  const f = await newFarmer(request, 'Insurance Journey'); const cow = await animal(request, f, 'I-1')
  await request.post(`/api/v1/farms/${f.farm.id}/grants`, { headers: f.h, data: { organisation_id: await orgId(request, f, 'insurer'), can_view_profile: true, can_view_media: true, can_review_insurance: true } })
  const created = await request.post('/api/v1/insurance/cases', { headers: f.h, data: { animal_id: cow.id, case_type: 'injury_claim', description: 'Cow limping since last week' } })
  expect(created.status()).toBe(201)
  const kase = await created.json()
  await useToken(page, f.token)
  // A walking video recorded for the case and an unrelated private body photo of the same animal.
  await record(page, cow.id, /Walking video/, ['walk_ubc_5087.mp4'], { caseId: kase.id })
  await record(page, cow.id, /Body condition photo/, ['bcs_test_mid_11108_bcs3.5.jpg'])
  // The model result never changes the case status.
  expect((await (await request.get(`/api/v1/insurance/cases/${kase.id}`, { headers: f.h })).json()).status).toBe('open')

  const insurer = await staffToken(request, STAFF.insurer)
  await useToken(page, insurer); await page.goto(`/staff/cases/${kase.id}`)
  await expect(page.getByText('Model outputs (decision support only)')).toBeVisible()
  await expect(page.getByText('Model outputs never decide an insurance claim. A human makes every claim decision.')).toBeVisible()
  const runs = page.getByTestId('model-run-card')
  await expect(runs).toHaveCount(1) // only the case-linked recording; the private body photo is not visible
  await expect(runs.first().getByText(/\d\.\d+ \/ 5/)).toBeVisible()
  await expect(runs.first().getByRole('button', { name: 'Save correction' })).toHaveCount(0)

  await page.getByRole('button', { name: 'Request more evidence' }).click()
  await page.getByRole('button', { name: /Video/ }).click()
  await page.getByLabel('Note', { exact: true }).fill('Please record a second walking video on level ground')
  await page.getByRole('button', { name: 'Submit' }).click()
  await expect(page.getByText('Please record a second walking video on level ground').first()).toBeVisible()

  // Farmer responds from the case page with a new walking video linked to the case.
  await useToken(page, f.token); await page.goto(`/insurance/${kase.id}`)
  await expect(page.getByText('More evidence needed').first()).toBeVisible()
  // The response from the case page is insurance evidence (purpose fixed by the case link): it is stored and
  // checked but runs no model, so the insurer still sees exactly one model output.
  await page.getByRole('link', { name: /Add photos \/ video/ }).click()
  await expect(page.getByText('Insurance evidence').first()).toBeVisible()
  await page.locator('input[type=file][multiple]').setInputFiles(media('walk_ubc_5087.mp4'))
  await page.getByRole('button', { name: /Send recording/ }).click()
  await expect(page).toHaveURL(/\/recordings\/[0-9a-f-]+$/, { timeout: 60_000 })
  await expect(page.getByText('Result ready')).toBeVisible({ timeout: 300_000 })
  const evidence = (await (await request.get(`/api/v1/insurance/cases/${kase.id}`, { headers: { Authorization: `Bearer ${insurer}` } })).json()).evidence
  expect(evidence.length).toBeGreaterThanOrEqual(1)

  await useToken(page, insurer); await page.goto(`/staff/cases/${kase.id}`)
  await expect(page.getByTestId('model-run-card')).toHaveCount(1)
  await page.getByRole('button', { name: 'Record decision' }).click()
  await page.getByLabel('Reason (required)').fill('Reviewed the walking video, the new evidence and the history; decision by a person')
  await page.getByRole('button', { name: 'Submit' }).click()
  await expect(page.getByText('Reviewed the walking video, the new evidence and the history; decision by a person').first()).toBeVisible()

  const report = await request.get(`/api/v1/insurance/cases/${kase.id}/report`, { headers: { Authorization: `Bearer ${insurer}` } })
  expect(report.status()).toBe(200)
  const html = await report.text()
  expect(html).toContain('Model outputs (decision support only)')
  expect(html).toContain('maaducare-lameness-gait')
  expect(html).toContain('Reviewed the walking video, the new evidence and the history; decision by a person')
  expect(html).not.toContain('embedding')
})
