import { api } from '../api/client'
import type { Observation, Recording } from '../api/types'
import { createSlot, uploadBlob, type UploadProgress } from '../api/upload'
import { hasObservation } from '../components/ObservationForm'
import { drafts, type Draft } from './drafts'

export interface SubmitProgress {
  fileIndex: number
  fileCount: number
  upload?: UploadProgress
  overallPct: number
}

/**
 * Idempotent, resumable submission. Every server-side step stores its id in the draft before moving on,
 * so calling this again after a crash/reload continues where it stopped (server-side create is
 * idempotent on client_ref, uploads resume from the server's byte count, submit is idempotent).
 */
export async function submitDraft(d: Draft, onProgress: (p: SubmitProgress) => void, signal?: AbortSignal): Promise<Recording> {
  await drafts.save(d)
  if (!d.observationId && hasObservation(d.observation)) {
    const o = await api<Observation>(`/animals/${d.animalId}/observations`, { method: 'POST', body: d.observation, signal })
    d.observationId = o.id
    await drafts.save(d)
  }
  if (!d.recordingId) {
    const r = await api<Recording>('/recordings', {
      method: 'POST',
      signal,
      body: {
        animal_id: d.animalId, purpose: d.purpose, consent_storage: true, consent_research: d.consentResearch,
        observation_id: d.observationId ?? null, insurance_case_id: d.caseId ?? null, client_ref: d.id,
      },
    })
    d.recordingId = r.id
    await drafts.save(d)
  }
  const totalBytes = d.files.reduce((s, f) => s + f.blob.size, 0) || 1
  let doneBytes = d.files.filter((f) => f.stored).reduce((s, f) => s + f.blob.size, 0)
  for (let i = 0; i < d.files.length; i++) {
    const f = d.files[i]
    if (f.stored) continue
    if (!f.mediaId) {
      const slot = await createSlot(d.recordingId, f.blob, f.name, {
        kind: f.kind, capture_source: f.capture_source, captured_at: f.captured_at, evidence_role: f.evidence_role,
      })
      f.mediaId = slot.id
      await drafts.save(d)
    }
    await uploadBlob(f.mediaId, f.blob, (u) => {
      onProgress({ fileIndex: i, fileCount: d.files.length, upload: u, overallPct: Math.round(((doneBytes + u.sent) / totalBytes) * 100) })
    }, signal)
    f.stored = true
    doneBytes += f.blob.size
    await drafts.save(d)
  }
  const rec = await api<Recording>(`/recordings/${d.recordingId}/submit`, { method: 'POST', signal })
  await drafts.remove(d.id)
  return rec
}
