import { describe, expect, it, vi } from 'vitest'

const store = vi.hoisted(() => ({ rows: new Map<string, any>() }))
const mocks = vi.hoisted(() => ({ api: vi.fn(), createSlot: vi.fn(), uploadBlob: vi.fn() }))
vi.mock('../lib/drafts', () => ({ drafts: {
  get: async (id: string) => store.rows.get(id),
  save: async (d: any) => { store.rows.set(d.id, { ...d, files: d.files.map((f: any) => ({ ...f })) }) },
  remove: async (id: string) => { store.rows.delete(id) },
  patchState: async (id: string, patch: any) => { const d = store.rows.get(id); const next = { ...d, ...patch }; store.rows.set(id, next); return next },
  forUser: async () => [...store.rows.values()],
} }))
vi.mock('../api/client', () => ({ api: mocks.api, ApiError: class ApiError extends Error { constructor(public status: number, public code: string) { super(code) } } }))
vi.mock('../api/upload', () => ({ createSlot: mocks.createSlot, uploadBlob: mocks.uploadBlob }))

import { resumeNow } from '../lib/uploadManager'

describe('Record and automatic recovery share upload single flight', () => {
  it('creates one slot and uploads a file once for concurrent callers', async () => {
    store.rows.clear(); vi.clearAllMocks()
    store.rows.set('draft-one', { id: 'draft-one', userId: 'farmer', animalId: 'a', animalLabel: 'Cow', purpose: 'identity', consentResearch: false, files: [{ blob: new Blob(['image']), name: 'cow.jpg', kind: 'image', capture_source: 'gallery', captured_at: '', clientFileRef: 'stable-file-ref' }], recordingId: 'record-one', updatedAt: '' })
    let finishUpload!: () => void
    mocks.createSlot.mockResolvedValue({ id: 'media-one' })
    mocks.uploadBlob.mockImplementation(() => new Promise((resolve) => { finishUpload = () => resolve({ upload_status: 'stored' }) }))
    mocks.api.mockResolvedValue({ id: 'record-one' })
    const fromRecord = resumeNow('draft-one')
    const fromAutoResume = resumeNow('draft-one')
    for (let i = 0; i < 20 && !mocks.uploadBlob.mock.calls.length; i++) await new Promise((resolve) => setTimeout(resolve, 0))
    expect(mocks.createSlot).toHaveBeenCalledTimes(1)
    finishUpload()
    await Promise.all([fromRecord, fromAutoResume])
    expect(mocks.uploadBlob).toHaveBeenCalledTimes(1)
    expect(mocks.createSlot.mock.calls[0][3].client_file_ref).toBe('stable-file-ref')
  })
})
