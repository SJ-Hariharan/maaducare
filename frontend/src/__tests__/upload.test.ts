import { afterEach, describe, expect, it, vi } from 'vitest'
import { CHUNK_BYTES, uploadBlob } from '../api/upload'

/** Fake server that drops some requests and keeps the true byte count, like the real API. */
function fakeServer(opts: { failEvery?: number; initialBytes?: number }) {
  let received = opts.initialBytes ?? 0
  let calls = 0
  const store: number[] = []
  const fetchMock = vi.fn(async (url: string, init?: RequestInit) => {
    calls++
    const u = new URL(url, 'http://x')
    const json = (b: unknown, status = 200) => new Response(JSON.stringify(b), { status, headers: { 'Content-Type': 'application/json' } })
    if (u.pathname.endsWith('/upload')) return json({ upload_status: 'uploading', bytes_received: received })
    if (u.pathname.endsWith('/complete')) return json({ upload_status: 'stored', bytes_received: received, sha256: 'x' })
    if (opts.failEvery && calls % opts.failEvery === 0) throw new TypeError('network down')
    const offset = Number(u.searchParams.get('offset'))
    if (offset !== received) return json({ detail: `offset_mismatch:${received}` }, 409)
    const size = (init!.body as Blob).size
    received += size
    store.push(size)
    return json({ upload_status: 'uploading', bytes_received: received })
  })
  return { fetchMock, get received() { return received } }
}

afterEach(() => vi.unstubAllGlobals())

describe('resumable uploader', () => {
  it('uploads in chunks and completes', async () => {
    const s = fakeServer({})
    vi.stubGlobal('fetch', s.fetchMock)
    const blob = new Blob([new Uint8Array(CHUNK_BYTES * 2 + 100)])
    const res = await uploadBlob('m1', blob, () => {})
    expect(res.upload_status).toBe('stored')
    expect(s.received).toBe(blob.size)
  })
  it('resumes from the server byte count after a reload', async () => {
    const s = fakeServer({ initialBytes: CHUNK_BYTES })
    vi.stubGlobal('fetch', s.fetchMock)
    const blob = new Blob([new Uint8Array(CHUNK_BYTES * 2)])
    const seen: number[] = []
    await uploadBlob('m1', blob, (p) => seen.push(p.sent))
    expect(seen[0]).toBe(CHUNK_BYTES) // did not resend the first chunk
    expect(s.received).toBe(blob.size)
  })
  it('retries dropped chunks with backoff', async () => {
    vi.useFakeTimers()
    const s = fakeServer({ failEvery: 3 })
    vi.stubGlobal('fetch', s.fetchMock)
    const blob = new Blob([new Uint8Array(CHUNK_BYTES * 3)])
    const states: string[] = []
    const p = uploadBlob('m1', blob, (x) => states.push(x.state))
    await vi.runAllTimersAsync()
    await p
    vi.useRealTimers()
    expect(states).toContain('retrying')
    expect(s.received).toBe(blob.size)
  })
})
