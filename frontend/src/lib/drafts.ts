/**
 * Draft store (IndexedDB). Keeps the recorded blobs + form state until the server confirms submission,
 * so an interrupted upload can be resumed after the app/browser is reopened.
 * Limits: browsers may evict IndexedDB under storage pressure, and uploads do not continue while the
 * app is closed. The UI says so; it never promises background delivery.
 */
import type { EvidenceRole, ObservationFields, RecordingPurpose } from '../api/types'

export interface DraftFile {
  blob: Blob
  name: string
  kind: 'video' | 'image'
  capture_source: 'camera' | 'gallery'
  captured_at: string
  evidence_role?: EvidenceRole
  mediaId?: string
  stored?: boolean
  lost?: boolean
  error?: string
  clientFileRef?: string
  lastModified?: number
  sourceName?: string
  sourceSize?: number
}

export interface Draft {
  id: string // also used as the server idempotency key (client_ref)
  userId?: string // owner; drafts of other accounts on a shared phone are never shown or resumed
  animalId: string
  animalLabel: string
  purpose: RecordingPurpose
  identityMode?: 'enrol' | 'query'
  caseId?: string
  observation?: ObservationFields
  observationId?: string
  consentResearch: boolean
  files: DraftFile[]
  recordingId?: string
  updatedAt: string
  state?: 'pending' | 'paused' | 'auth_required' | 'blocked' | 'rejected'
  error?: string
  retryAt?: number
  attemptCount?: number
}

const DB = 'maaducare'
const STORE = 'drafts'

function open(): Promise<IDBDatabase> {
  return new Promise((resolve, reject) => {
    const req = indexedDB.open(DB, 1)
    req.onupgradeneeded = () => req.result.createObjectStore(STORE, { keyPath: 'id' })
    req.onsuccess = () => resolve(req.result)
    req.onerror = () => reject(req.error)
  })
}

async function tx<T>(mode: IDBTransactionMode, fn: (s: IDBObjectStore) => IDBRequest<T>): Promise<T> {
  const db = await open()
  return new Promise((resolve, reject) => {
    const t = db.transaction(STORE, mode)
    const r = fn(t.objectStore(STORE))
    t.oncomplete = () => resolve(r.result)
    t.onerror = () => reject(t.error)
  })
}

export const drafts = {
  save: async (d: Draft) => {
    try { await tx('readwrite', (s) => s.put({ ...d, updatedAt: new Date().toISOString() })) }
    catch (e) {
      if ((e as { name?: string }).name === 'QuotaExceededError') throw new Error('draft_storage_full')
      throw e
    }
    if (!localStorage.getItem('mc.storage.persist.requested')) {
      localStorage.setItem('mc.storage.persist.requested', '1')
      void navigator.storage?.persist?.().catch(() => undefined)
    }
  },
  get: (id: string) => tx<Draft | undefined>('readonly', (s) => s.get(id)),
  all: () => tx<Draft[]>('readonly', (s) => s.getAll()),
  remove: (id: string) => tx('readwrite', (s) => s.delete(id)),
  patchState: async (id: string, patch: Pick<Draft, 'state' | 'error' | 'retryAt' | 'attemptCount'>) => {
    const db = await open()
    return new Promise<Draft | undefined>((resolve, reject) => {
      const t = db.transaction(STORE, 'readwrite')
      const store = t.objectStore(STORE)
      const req = store.get(id)
      let updated: Draft | undefined
      req.onsuccess = () => {
        if (!req.result) return
        updated = { ...req.result, ...patch, updatedAt: new Date().toISOString() }
        store.put(updated)
      }
      t.oncomplete = () => resolve(updated)
      t.onerror = () => reject(t.error)
    })
  },
  /** Drafts belonging to this account (drafts saved before ownership was recorded count as the current user's). */
  forUser: async (userId: string) => (await drafts.all()).filter((d) => !d.userId || d.userId === userId),
}

export const newDraftId = () =>
  (crypto.randomUUID?.() ?? `${Date.now()}-${Math.random().toString(16).slice(2)}`).replace(/-/g, '').slice(0, 32)
