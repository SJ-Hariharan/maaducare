import { afterEach, describe, expect, it, vi } from 'vitest'

const mocked = vi.hoisted(() => ({ api: vi.fn(), createSlot: vi.fn(), uploadBlob: vi.fn(), save: vi.fn(), remove: vi.fn() }))
vi.mock('../api/client', () => ({ api: mocked.api, ApiError: class ApiError extends Error { constructor(public status: number, public code: string) { super(code) } } }))
vi.mock('../api/upload', () => ({ createSlot: mocked.createSlot, uploadBlob: mocked.uploadBlob }))
vi.mock('../lib/drafts', () => ({ drafts: { save: mocked.save, remove: mocked.remove } }))

import { submitDraft } from '../lib/submitDraft'

afterEach(() => vi.clearAllMocks())

describe('slot idempotency reference', () => {
  it('sends the same client_file_ref after a lost slot-create response', async () => {
    const d: any = {
      id: 'draft-ref', animalId: 'animal', animalLabel: 'Cow', purpose: 'identity', consentResearch: false,
      files: [{ blob: new Blob(['photo'], { type: 'image/jpeg' }), name: 'photo.jpg', kind: 'image', capture_source: 'gallery', captured_at: new Date().toISOString() }],
      recordingId: 'recording', updatedAt: new Date().toISOString(),
    }
    mocked.createSlot.mockRejectedValueOnce(new Error('response lost')).mockResolvedValue({ id: 'asset' })
    mocked.uploadBlob.mockResolvedValue({ upload_status: 'stored' })
    mocked.api.mockResolvedValue({ id: 'recording' })
    await expect(submitDraft(d, () => {})).rejects.toThrow('response lost')
    const ref = d.files[0].clientFileRef
    expect(ref).toBeTruthy()
    await submitDraft(d, () => {})
    expect(mocked.createSlot.mock.calls[0][3]?.client_file_ref).toBe(ref)
    expect(mocked.createSlot.mock.calls[1][3]?.client_file_ref).toBe(ref)
  })

  it('keeps later files when one media slot is rejected with 422', async () => {
    const rejected = { blob: new Blob(['bad']), name: 'bad.jpg', kind: 'image', capture_source: 'gallery', captured_at: '', clientFileRef: 'bad-ref' }
    const good = { blob: new Blob(['good']), name: 'good.jpg', kind: 'image', capture_source: 'gallery', captured_at: '', clientFileRef: 'good-ref' }
    const d: any = { id: 'd422', animalId: 'a', animalLabel: 'A', purpose: 'identity', consentResearch: false, files: [rejected, good], recordingId: 'r', updatedAt: '' }
    const ApiError = (await import('../api/client')).ApiError
    mocked.createSlot.mockResolvedValueOnce({ id: 'rejected-slot' }).mockResolvedValueOnce({ id: 'good-slot' })
    mocked.uploadBlob.mockRejectedValueOnce(new ApiError(422, 'duplicate_in_recording')).mockResolvedValueOnce({ upload_status: 'stored' })
    await expect(submitDraft(d, () => {})).rejects.toThrow('upload.file_rejected')
    expect(d.files[0].error).toBe('duplicate_in_recording')
    expect(d.files[1].stored).toBe(true)
    expect(mocked.uploadBlob).toHaveBeenCalledTimes(2)
  })

  it('marks a missing stored blob lost and stops before any request', async () => {
    const d: any = { id: 'lost', animalId: 'a', animalLabel: 'A', purpose: 'identity', consentResearch: false, files: [{ name: 'lost.jpg' }], recordingId: undefined, updatedAt: '' }
    await expect(submitDraft(d, () => {})).rejects.toThrow('upload.file_lost')
    expect(d.files[0].lost).toBe(true)
    expect(mocked.api).not.toHaveBeenCalled()
    expect(mocked.createSlot).not.toHaveBeenCalled()
  })
})
