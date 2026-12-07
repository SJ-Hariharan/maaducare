/** Mirrors backend/app/core/config.py max_image_bytes (15 MiB) and max_video_bytes (80 MiB). */
export const MEDIA_LIMITS = { image: 15 * 1024 * 1024, video: 80 * 1024 * 1024 } as const
const IMAGE_EXT = /\.(jpe?g|png|webp|heic|heif)$/i
const VIDEO_EXT = /\.(mp4|webm|mov|qt|3gp|3gpp)$/i
const MIME_BY_EXT: Record<string, string> = {
  '.jpg': 'image/jpeg', '.jpeg': 'image/jpeg', '.png': 'image/png', '.webp': 'image/webp',
  '.mp4': 'video/mp4', '.webm': 'video/webm', '.mov': 'video/quicktime', '.qt': 'video/quicktime', '.3gp': 'video/3gpp', '.3gpp': 'video/3gpp',
}

export async function prepareMedia(file: File): Promise<{ blob: Blob; kind: 'image' | 'video'; name: string; error?: string }> {
  const ext = file.name.toLowerCase().match(/\.[^.]+$/)?.[0] ?? ''
  const type = file.type.toLowerCase()
  const heic = /\.(heic|heif)$/.test(ext) || /image\/(heic|heif)/.test(type)
  const image = type.startsWith('image/') || IMAGE_EXT.test(file.name)
  const video = type.startsWith('video/') || VIDEO_EXT.test(file.name)
  const kind = image ? 'image' : 'video'
  if (!image && !video) return { blob: file, kind, name: file.name, error: 'upload.unsupported' }
  if (!file.size) return { blob: file, kind, name: file.name, error: 'upload.empty' }
  if (file.size > MEDIA_LIMITS[kind]) return { blob: file, kind, name: file.name, error: kind === 'image' ? 'upload.image_too_large' : 'upload.video_too_large' }
  if (heic) {
    try {
      if (typeof createImageBitmap !== 'function') throw new Error('decode')
      const bitmap = await createImageBitmap(file)
      const scale = Math.min(1, 2560 / Math.max(bitmap.width, bitmap.height))
      const canvas = document.createElement('canvas')
      canvas.width = Math.round(bitmap.width * scale); canvas.height = Math.round(bitmap.height * scale)
      canvas.getContext('2d')!.drawImage(bitmap, 0, 0, canvas.width, canvas.height)
      bitmap.close()
      const blob = await new Promise<Blob>((resolve, reject) => canvas.toBlob((b) => b ? resolve(b) : reject(new Error('decode')), 'image/jpeg', 0.85))
      if (blob.size > MEDIA_LIMITS.image) return { blob, kind: 'image', name: file.name.replace(/\.(heic|heif)$/i, '.jpg'), error: 'upload.image_too_large' }
      return { blob, kind: 'image', name: file.name.replace(/\.(heic|heif)$/i, '.jpg') }
    } catch { return { blob: file, kind: 'image', name: file.name, error: 'upload.heic_help' } }
  }
  if (image ? !(/image\/(jpeg|png|webp)/.test(type) || /\.(jpe?g|png|webp)$/i.test(file.name)) : !(/video\/(mp4|webm|quicktime|3gpp)/.test(type) || VIDEO_EXT.test(file.name)))
    return { blob: file, kind, name: file.name, error: 'upload.unsupported' }
  const allowedType = image ? /image\/(jpeg|png|webp)/.test(type) : /video\/(mp4|webm|quicktime|3gpp)/.test(type)
  const blob = allowedType ? file : new Blob([file], { type: MIME_BY_EXT[ext] })
  return { blob, kind, name: file.name }
}

export async function isDuplicate(file: File, files: { name: string; blob: Blob; hash?: string; lastModified?: number; sourceName?: string; sourceSize?: number }[]): Promise<boolean> {
  if (files.some((f) => (f.sourceName ?? f.name) === file.name && (f.sourceSize ?? f.blob.size) === file.size && (f.lastModified ?? (f.blob as File).lastModified) === file.lastModified)) return true
  if (file.size > 20 * 1024 * 1024 || !crypto.subtle) return false
  const hash = Array.from(new Uint8Array(await crypto.subtle.digest('SHA-256', await file.arrayBuffer()))).map((b) => b.toString(16).padStart(2, '0')).join('')
  for (const f of files) {
    if (f.hash === hash) return true
    if (f.blob.size <= 20 * 1024 * 1024 && await crypto.subtle.digest('SHA-256', await f.blob.arrayBuffer()).then((x) => Array.from(new Uint8Array(x)).map((b) => b.toString(16).padStart(2, '0')).join('') === hash)) return true
  }
  return false
}
