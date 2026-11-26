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
}

export interface Draft {
  id: string // also used as the server idempotency key (client_ref)
  userId?: string // owner; drafts of other accounts on a shared phone are never shown or resumed
  animalId: string
  animalLabel: string
  purpose: RecordingPurpose
  caseId?: string
  observation?: ObservationFields
  observationId?: string
  consentResearch: boolean
  files: DraftFile[]
  recordingId?: string
  updatedAt: string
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
  save: (d: Draft) => tx('readwrite', (s) => s.put({ ...d, updatedAt: new Date().toISOString() })),
  get: (id: string) => tx<Draft | undefined>('readonly', (s) => s.get(id)),
  all: () => tx<Draft[]>('readonly', (s) => s.getAll()),
  remove: (id: string) => tx('readwrite', (s) => s.delete(id)),
  /** Drafts belonging to this account (drafts saved before ownership was recorded count as the current user's). */
  forUser: async (userId: string) => (await drafts.all()).filter((d) => !d.userId || d.userId === userId),
}

export const newDraftId = () =>
  (crypto.randomUUID?.() ?? `${Date.now()}-${Math.random().toString(16).slice(2)}`).replace(/-/g, '').slice(0, 32)
