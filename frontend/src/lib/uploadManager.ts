import type { Recording } from '../api/types'
import { drafts, type Draft } from './drafts'
import { submitDraft, type SubmitProgress } from './submitDraft'

export interface UploadView { progress?: SubmitProgress; running: boolean; error?: string }
type Listener = (id: string, view: UploadView) => void
const listeners = new Set<Listener>()
const flights = new Map<string, Promise<Recording>>()
const views = new Map<string, UploadView>()
let autoStop: (() => void) | undefined
const notify = (id: string, view: UploadView) => { views.set(id, view); listeners.forEach((fn) => fn(id, view)) }
export const subscribeUploads = (listener: Listener) => { listeners.add(listener); return () => { listeners.delete(listener) } }
export const uploadView = (id: string) => views.get(id) ?? { running: false }

function transient(error: unknown): boolean {
  const status = (error as { status?: number }).status
  return status === 0 || status === 408 || status === 429 || (status !== undefined && status >= 500)
}
function retryDelay(attempt: number) {
  return [30_000, 60_000, 120_000, 300_000][Math.min(Math.max(attempt - 1, 0), 3)]
}
async function persistFailure(id: string, error: unknown) {
  if ((error as Error).message === 'upload.already_running') return
  const latest = await drafts.get(id)
  if (!latest) return
  if (latest.state === 'rejected') return
  if ((error as Error).message === 'upload.file_rejected') return drafts.patchState(id, { state: 'rejected', error: latest.files.find((f) => f.error)?.error ?? 'upload.file_rejected', retryAt: undefined, attemptCount: latest.attemptCount ?? 0 })
  const status = (error as { status?: number }).status
  const attemptCount = (latest.attemptCount ?? 0) + 1
  if (status === 401) return drafts.patchState(id, { state: 'auth_required', error: (error as Error).message, retryAt: undefined, attemptCount })
  if (status === 403 || status === 404) return drafts.patchState(id, { state: 'blocked', error: (error as Error).message, retryAt: undefined, attemptCount })
  if (transient(error)) return drafts.patchState(id, { state: 'paused', error: (error as Error).message, retryAt: Date.now() + retryDelay(attemptCount), attemptCount })
  return drafts.patchState(id, { state: 'blocked', error: (error as Error).message, retryAt: undefined, attemptCount })
}

/** The only entry point for automatic, Home, and in-progress Record uploads. */
export function resumeNow(id: string, options: { bypassRetryAt?: boolean; onProgress?: (p: SubmitProgress) => void } = {}): Promise<Recording> {
  const existing = flights.get(id)
  if (existing) return existing
  const task = (async () => {
    const d = await drafts.get(id)
    if (!d) throw new Error('upload.draft_missing')
    if (!options.bypassRetryAt && d.retryAt && d.retryAt > Date.now()) throw new Error('upload.retry_not_due')
    notify(id, { running: true })
    const key = `mc.upload.lease.${id}`
    const run = async () => {
      const lease = localStorage.getItem(key)
      if (lease && Number(lease.split(':')[0]) > Date.now()) throw new Error('upload.already_running')
      localStorage.setItem(key, `${Date.now() + 120000}:${crypto.randomUUID?.() ?? Math.random()}`)
      try { return await submitDraft(d, (p) => { options.onProgress?.(p); notify(id, { running: true, progress: p }) }) }
      finally { localStorage.removeItem(key) }
    }
    try {
      const locks = navigator.locks
      const rec = locks
        ? await locks.request(`mc-upload-${id}`, { ifAvailable: true }, (lock) => lock ? run() : Promise.reject(new Error('upload.already_running')))
        : await run()
      views.delete(id)
      notify(id, { running: false })
      return rec
    } catch (error) {
      if ((error as Error).message !== 'upload.already_running') await persistFailure(id, error).catch(() => undefined)
      notify(id, { running: false, error: (error as Error).message })
      throw error
    }
  })().finally(() => flights.delete(id))
  flights.set(id, task)
  return task
}

const userFlights = new Map<string, Promise<void>>()
function resumeUser(userId: string, active: () => boolean, bypassRetryAt = false): Promise<void> {
  const existing = userFlights.get(userId)
  if (existing) return existing
  const task = resumeUserDrafts(userId, active, bypassRetryAt).finally(() => userFlights.delete(userId))
  userFlights.set(userId, task)
  return task
}
async function resumeUserDrafts(userId: string, active: () => boolean, bypassRetryAt: boolean) {
  for (const d of await drafts.forUser(userId).catch(() => [] as Draft[])) {
    if (!active()) return
    if (d.state === 'blocked' || d.state === 'auth_required' || !bypassRetryAt && d.retryAt && d.retryAt > Date.now()) continue
    try { await resumeNow(d.id, { bypassRetryAt }) } catch { /* state and retry schedule are persisted by resumeNow */ }
  }
}

export function startAutoResume(userId: string) {
  autoStop?.()
  let active = true
  const run = (bypass = false) => { if (document.visibilityState === 'visible') void resumeUser(userId, () => active, bypass) }
  const onOnline = () => run(true)
  const onVisible = () => run(true)
  void (async () => {
    const owned = await drafts.forUser(userId).catch(() => [] as Draft[])
    for (const d of owned) if (d.state === 'auth_required') await drafts.patchState(d.id, { state: 'pending', error: undefined, retryAt: undefined, attemptCount: d.attemptCount ?? 0 })
    await resumeUser(userId, () => active)
  })()
  window.addEventListener('online', onOnline)
  document.addEventListener('visibilitychange', onVisible)
  const timer = window.setInterval(run, 5000)
  autoStop = () => { active = false; clearInterval(timer); window.removeEventListener('online', onOnline); document.removeEventListener('visibilitychange', onVisible); autoStop = undefined }
  return autoStop
}

