import { ApiError, api } from './client'
import type { EvidenceRole, Media } from './types'

/** Small chunks: on a weak 2G/3G link a failed chunk costs little to resend. */
export const CHUNK_BYTES = 512 * 1024
const MAX_TRIES = 6

export interface UploadProgress {
  sent: number
  total: number
  state: 'uploading' | 'waiting_network' | 'retrying' | 'verifying' | 'done'
}

const sleep = (ms: number, signal?: AbortSignal) =>
  new Promise<void>((resolve, reject) => {
    const t = setTimeout(resolve, ms)
    signal?.addEventListener('abort', () => {
      clearTimeout(t)
      reject(new DOMException('aborted', 'AbortError'))
    })
  })

const waitOnline = (signal?: AbortSignal) =>
  navigator.onLine
    ? Promise.resolve()
    : new Promise<void>((resolve, reject) => {
        const on = () => {
          window.removeEventListener('online', on)
          resolve()
        }
        window.addEventListener('online', on)
        signal?.addEventListener('abort', () => reject(new DOMException('aborted', 'AbortError')))
      })

export interface SlotMeta {
  kind: 'video' | 'image'
  capture_source: 'camera' | 'gallery'
  captured_at?: string
  evidence_role?: EvidenceRole
  latitude?: number
  longitude?: number
  client_file_ref?: string
}

export async function createSlot(recordingId: string, file: Blob, name: string, meta: SlotMeta): Promise<Media> {
  return api<Media>(`/recordings/${recordingId}/media`, {
    method: 'POST',
    body: { mime_type: file.type || 'application/octet-stream', size_bytes: file.size, filename: name, ...meta },
  })
}

/**
 * Resumable upload: asks the server how many bytes it already has, then sends the rest in chunks.
 * Survives dropped connections (waits for `online`, exponential backoff) and page reloads (the blob is
 * kept in IndexedDB by the draft store and the server keeps the partial file).
 */
export async function uploadBlob(
  mediaId: string,
  file: Blob,
  onProgress: (p: UploadProgress) => void,
  signal?: AbortSignal,
): Promise<Media> {
  const status = await api<Media>(`/media/${mediaId}/upload`, { signal })
  if (status.upload_status === 'stored') return status
  let offset = status.bytes_received
  const total = file.size
  onProgress({ sent: offset, total, state: 'uploading' })
  while (offset < total) {
    const chunk = file.slice(offset, Math.min(offset + CHUNK_BYTES, total))
    let tries = 0
    for (;;) {
      try {
        await waitOnline(signal)
        const m = await api<Media>(`/media/${mediaId}/chunk?offset=${offset}`, { method: 'PUT', raw: chunk, signal })
        offset = m.bytes_received
        onProgress({ sent: offset, total, state: 'uploading' })
        break
      } catch (e) {
        if ((e as Error).name === 'AbortError') throw e
        const err = e as ApiError
        if (err.status === 409 && err.code.startsWith('offset_mismatch:')) {
          offset = Number(err.code.split(':')[1]) // server tells us where to resume
          break
        }
        if (err.status && err.status < 500 && err.status !== 408 && err.status !== 429) throw err
        tries += 1
        if (tries >= MAX_TRIES) throw err
        onProgress({ sent: offset, total, state: navigator.onLine ? 'retrying' : 'waiting_network' })
        await sleep(Math.min(30000, 1000 * 2 ** tries), signal)
      }
    }
  }
  onProgress({ sent: total, total, state: 'verifying' })
  const done = await api<Media>(`/media/${mediaId}/complete`, { method: 'POST', signal })
  onProgress({ sent: total, total, state: 'done' })
  return done
}
