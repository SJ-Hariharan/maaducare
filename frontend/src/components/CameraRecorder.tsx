import { Camera, Circle, Square } from 'lucide-react'
import { useEffect, useRef, useState } from 'react'
import { useI18n } from '../i18n'
import { Button, Notice } from './ui'

const MAX_SECONDS = 10
const MIN_SECONDS = 3

/** Pick the first container/codec this browser can record. Safari records MP4/H.264, Chrome/Android WebM. */
export function pickMimeType(): string | undefined {
  if (typeof MediaRecorder === 'undefined') return undefined
  const candidates = ['video/mp4;codecs=avc1', 'video/mp4', 'video/webm;codecs=vp9', 'video/webm;codecs=vp8', 'video/webm']
  return candidates.find((c) => MediaRecorder.isTypeSupported?.(c))
}

export function liveCameraSupported() {
  return !!navigator.mediaDevices?.getUserMedia && typeof MediaRecorder !== 'undefined'
}

/**
 * In-app rear-camera recorder with a 10-second auto-stop. Callers must also offer the native-camera
 * and gallery inputs as fallbacks (permissions differ across Android/iOS browsers).
 */
export function CameraRecorder({ onCapture, onError }: { onCapture: (blob: Blob) => void; onError: (code: string) => void }) {
  const { t } = useI18n()
  const videoRef = useRef<HTMLVideoElement>(null)
  const streamRef = useRef<MediaStream | null>(null)
  const recRef = useRef<MediaRecorder | null>(null)
  const [state, setState] = useState<'idle' | 'starting' | 'ready' | 'recording'>('idle')
  const [secs, setSecs] = useState(0)

  const stopStream = () => {
    streamRef.current?.getTracks().forEach((tr) => tr.stop())
    streamRef.current = null
  }
  useEffect(() => stopStream, [])

  useEffect(() => {
    const stopOnHide = () => { if (document.visibilityState === 'hidden' && recRef.current?.state === 'recording') recRef.current.stop() }
    document.addEventListener('visibilitychange', stopOnHide)
    return () => document.removeEventListener('visibilitychange', stopOnHide)
  }, [])

  useEffect(() => {
    if (state !== 'recording') return
    const started = Date.now()
    const id = setInterval(() => {
      const s = Math.floor((Date.now() - started) / 1000)
      setSecs(s)
      if (s >= MAX_SECONDS) recRef.current?.state === 'recording' && recRef.current.stop()
    }, 200)
    return () => clearInterval(id)
  }, [state])

  const start = async () => {
    if (!liveCameraSupported()) return onError('camera_unavailable')
    setState('starting')
    try {
      const constraints: MediaStreamConstraints = {
        video: { facingMode: { ideal: 'environment' }, width: { ideal: 1280 }, height: { ideal: 720 }, frameRate: { ideal: 24 } },
        audio: false,
      }
      let stream: MediaStream
      try { stream = await navigator.mediaDevices.getUserMedia(constraints) }
      catch (e) {
        if ((e as DOMException).name !== 'OverconstrainedError') throw e
        stream = await navigator.mediaDevices.getUserMedia({ video: true, audio: false })
      }
      streamRef.current = stream
      stream.getVideoTracks().forEach((track) => { track.onended = () => { if (recRef.current?.state === 'recording') recRef.current.stop(); else { stopStream(); setState('idle') } } })
      if (videoRef.current) {
        videoRef.current.srcObject = stream
        await videoRef.current.play().catch(() => {})
      }
      setState('ready')
    } catch (e) {
      setState('idle')
      onError((e as DOMException).name === 'NotAllowedError' ? 'camera_denied' : (e as DOMException).name === 'NotReadableError' ? 'camera_in_use' : 'camera_unavailable')
    }
  }

  const record = () => {
    const stream = streamRef.current
    if (!stream) return
    const mimeType = pickMimeType()
    const chunks: BlobPart[] = []
    let rec: MediaRecorder
    try { rec = new MediaRecorder(stream, { ...(mimeType ? { mimeType } : {}), videoBitsPerSecond: 1_500_000 }) }
    catch { rec = new MediaRecorder(stream) }
    rec.ondataavailable = (e) => e.data.size && chunks.push(e.data)
    rec.onstop = () => {
      const blob = new Blob(chunks, { type: (rec.mimeType || mimeType || 'video/webm').split(';')[0] })
      stopStream()
      setState('idle')
      onCapture(blob)
    }
    recRef.current = rec
    rec.start(1000)
    setSecs(0)
    setState('recording')
  }

  const stop = () => {
    if (secs < MIN_SECONDS) return
    recRef.current?.stop()
  }

  return (
    <div className="space-y-3">
      <div className={`relative overflow-hidden rounded-2xl bg-ink ${state === 'idle' ? 'hidden' : ''}`}>
        <video ref={videoRef} muted playsInline autoPlay className="aspect-video w-full object-cover" />
        {state === 'recording' && (
          <div className="absolute left-3 top-3 flex items-center gap-2 rounded-full bg-clay-600 px-3 py-1 text-sm font-bold text-white">
            <Circle className="size-3 animate-pulse fill-white" /> {t('record.recording', { s: secs })} / {MAX_SECONDS}
          </div>
        )}
        {/* framing guide for side-view walking videos */}
        <div className="pointer-events-none absolute inset-x-[8%] inset-y-[18%] rounded-xl border-2 border-dashed border-white/60" />
      </div>
      {state === 'idle' && <Button type="button" icon={Camera} onClick={start} className="w-full">{t('record.start_camera')}</Button>}
      {state === 'starting' && <Button type="button" loading className="w-full">{t('record.start_camera')}</Button>}
      {state === 'ready' && <Button type="button" icon={Circle} variant="danger" onClick={record} className="w-full">{t('record.rec')}</Button>}
      {state === 'recording' && (
        <>
          <Button type="button" icon={Square} variant="secondary" onClick={stop} disabled={secs < MIN_SECONDS} className="w-full">{t('record.stop')}</Button>
          <Notice>{secs < MIN_SECONDS ? t('record.min_length') : t('record.max_auto_stop')}</Notice>
        </>
      )}
    </div>
  )
}
