import { describe, expect, it, vi } from 'vitest'
import { isDuplicate, MEDIA_LIMITS, prepareMedia } from '../lib/mediaPrecheck'

describe('media preflight', () => {
  it('rejects empty and oversized files before upload', async () => {
    expect((await prepareMedia(new File([], 'photo.jpg', { type: 'image/jpeg' }))).error).toBe('upload.empty')
    const huge = new File([new Uint8Array(MEDIA_LIMITS.image + 1)], 'photo.jpg', { type: 'image/jpeg' })
    expect((await prepareMedia(huge)).error).toBe('upload.image_too_large')
  })
  it('rejects unsupported extensions and detects duplicate selection', async () => {
    expect((await prepareMedia(new File(['x'], 'thing.exe'))).error).toBe('upload.unsupported')
    const f = new File(['same'], 'photo.jpg', { type: 'image/jpeg', lastModified: 10 })
    expect(await isDuplicate(f, [{ name: f.name, blob: f }])).toBe(true)
  })
  it('infers backend MIME types from supported extensions when browsers return an empty type', async () => {
    const mov = await prepareMedia(new File(['video'], 'clip.mov', { type: '' }))
    const photo = await prepareMedia(new File(['photo'], 'photo.jpg', { type: '' }))
    expect(mov.blob.type).toBe('video/quicktime')
    expect(photo.blob.type).toBe('image/jpeg')
  })
  it('converts decodable HEIC to JPEG and guides when decoding fails', async () => {
    vi.stubGlobal('createImageBitmap', vi.fn(async () => ({ width: 10, height: 10, close() {} })))
    vi.spyOn(HTMLCanvasElement.prototype, 'getContext').mockReturnValue({ drawImage: vi.fn() } as unknown as CanvasRenderingContext2D)
    vi.spyOn(HTMLCanvasElement.prototype, 'toBlob').mockImplementation((cb) => cb(new Blob(['jpeg'], { type: 'image/jpeg' })))
    expect((await prepareMedia(new File(['heic'], 'a.heic'))).blob.type).toBe('image/jpeg')
    vi.stubGlobal('createImageBitmap', vi.fn(async () => { throw new Error('no decoder') }))
    expect((await prepareMedia(new File(['heic'], 'b.heic'))).error).toBe('upload.heic_help')
    vi.restoreAllMocks()
  })
})
