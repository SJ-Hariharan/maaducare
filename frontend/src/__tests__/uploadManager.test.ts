import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

const fakeDrafts = vi.hoisted(() => ({
  records: new Map<string, any>(),
  get: vi.fn(async (id: string) => fakeDrafts.records.get(id)),
  forUser: vi.fn(async (userId: string) => [...fakeDrafts.records.values()].filter((d) => d.userId === userId)),
  patchState: vi.fn(async (id: string, patch: any) => {
    const current = fakeDrafts.records.get(id)
    if (!current) return undefined
    const next = { ...current, ...patch }
    fakeDrafts.records.set(id, next)
    return next
  }),
}))
const submit = vi.hoisted(() => vi.fn())
vi.mock('../lib/drafts', () => ({ drafts: fakeDrafts }))
vi.mock('../lib/submitDraft', () => ({ submitDraft: submit }))

import { resumeNow, startAutoResume } from '../lib/uploadManager'

const draft = (id = 'd1', extra: Record<string, unknown> = {}) => ({ id, userId: 'u1', files: [{ name: 'f', blob: new Blob(['x']), mediaId: 'existing-slot' }], recordingId: 'rec-1', attemptCount: 0, ...extra })
const tick = async () => { await Promise.resolve(); await Promise.resolve(); await new Promise((r) => setTimeout(r, 0)) }

beforeEach(() => { fakeDrafts.records.clear(); localStorage.clear(); vi.clearAllMocks(); vi.useRealTimers() })
afterEach(() => { vi.restoreAllMocks(); vi.useRealTimers() })

describe('upload manager', () => {
  it('single-flights same-tab callers and does not treat a held lock as a failure', async () => {
    fakeDrafts.records.set('d1', draft())
    let finish!: (value: any) => void
    submit.mockImplementation(() => new Promise((resolve) => { finish = resolve }))
    const a = resumeNow('d1')
    const b = resumeNow('d1')
    await tick()
    expect(submit).toHaveBeenCalledTimes(1)
    finish({ id: 'rec-1' }); await Promise.all([a, b])

    fakeDrafts.records.set('d2', draft('d2'))
    localStorage.setItem('mc.upload.lease.d2', `${Date.now() + 60_000}:other-tab`)
    await expect(resumeNow('d2')).rejects.toThrow('upload.already_running')
    expect(fakeDrafts.records.get('d2').state).toBeUndefined()
  })

  it('patches failure state onto the latest stored draft without losing media ids', async () => {
    fakeDrafts.records.set('d1', draft())
    submit.mockImplementation(async () => {
      fakeDrafts.records.set('d1', { ...fakeDrafts.records.get('d1'), recordingId: 'rec-new', files: [{ ...fakeDrafts.records.get('d1').files[0], mediaId: 'slot-new', stored: true }] })
      throw Object.assign(new Error('network_error'), { status: 503 })
    })
    await expect(resumeNow('d1')).rejects.toThrow('network_error')
    const saved = fakeDrafts.records.get('d1')
    expect(saved.files[0].mediaId).toBe('slot-new')
    expect(saved.recordingId).toBe('rec-new')
    expect(saved.state).toBe('paused')
    expect(saved.retryAt).toBeGreaterThan(Date.now())
  })

  it('retries 401 drafts after a new signed-in session starts', async () => {
    fakeDrafts.records.set('d1', draft())
    submit.mockRejectedValueOnce(Object.assign(new Error('not_authenticated'), { status: 401 }))
    await expect(resumeNow('d1')).rejects.toBeTruthy()
    expect(fakeDrafts.records.get('d1').state).toBe('auth_required')
    submit.mockImplementation(async () => { fakeDrafts.records.delete('d1'); return { id: 'rec-1' } })
    const stop = startAutoResume('u1')
    await tick(); await tick(); stop()
    expect(submit).toHaveBeenCalledTimes(2) // the initial expired-session attempt plus the later signed-in resume
    expect(fakeDrafts.records.has('d1')).toBe(false)
  })

  it.each([403, 404, 400])('marks permanent HTTP %s failures blocked with the server code', async (status) => {
    fakeDrafts.records.set('d1', draft())
    submit.mockRejectedValue(Object.assign(new Error('animal_not_found'), { status }))
    await expect(resumeNow('d1')).rejects.toBeTruthy()
    expect(fakeDrafts.records.get('d1').state).toBe('blocked')
    expect(fakeDrafts.records.get('d1').error).toBe('animal_not_found')
  })

  it('caps backoff and retry-now bypasses the due time', async () => {
    vi.useFakeTimers(); vi.setSystemTime(1_000_000)
    fakeDrafts.records.set('d1', draft('d1', { attemptCount: 3 }))
    submit.mockRejectedValueOnce(Object.assign(new Error('storage_unavailable_retry'), { status: 503 }))
    await expect(resumeNow('d1')).rejects.toBeTruthy()
    expect(fakeDrafts.records.get('d1').retryAt).toBe(Date.now() + 300_000)
    await expect(resumeNow('d1')).rejects.toThrow('upload.retry_not_due')
    vi.setSystemTime(Date.now() + 300_000)
    submit.mockResolvedValueOnce({ id: 'rec-1' })
    await resumeNow('d1')
    fakeDrafts.records.set('d2', draft('d2'))
    submit.mockRejectedValueOnce(Object.assign(new Error('network'), { status: 503 }))
    await expect(resumeNow('d2')).rejects.toBeTruthy()
    submit.mockResolvedValueOnce({ id: 'rec-2' })
    await resumeNow('d2', { bypassRetryAt: true })
    expect(submit).toHaveBeenCalledTimes(4)
    vi.useRealTimers()
  })

  it('resumes after online and visibility events', async () => {
    fakeDrafts.records.set('d1', draft())
    submit.mockResolvedValue({ id: 'rec-1' })
    const stop = startAutoResume('u1')
    await tick()
    window.dispatchEvent(new Event('online'))
    document.dispatchEvent(new Event('visibilitychange'))
    await tick(); await tick(); stop()
    expect(submit.mock.calls.length).toBeGreaterThanOrEqual(2)
  })
})
