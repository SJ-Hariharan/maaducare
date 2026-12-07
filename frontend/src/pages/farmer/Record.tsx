import { useQueryClient } from '@tanstack/react-query'
import clsx from 'clsx'
import { Camera, Footprints, HeartPulse, ImagePlus, ScanFace, ShieldCheck, Trash2, Upload, Scale } from 'lucide-react'
import { useEffect, useMemo, useRef, useState } from 'react'
import { useNavigate, useSearchParams } from 'react-router-dom'
import type { ApiError } from '../../api/client'
import type { EvidenceRole, ObservationFields, RecordingPurpose } from '../../api/types'
import { CameraRecorder, liveCameraSupported } from '../../components/CameraRecorder'
import { ObservationForm } from '../../components/ObservationForm'
import { Button, Card, Empty, ErrorNotice, Notice, PageHeader, Select, Spinner } from '../../components/ui'
import { fmtBytes } from '../../lib/format'
import { drafts, newDraftId, type Draft, type DraftFile } from '../../lib/drafts'
import { type SubmitProgress } from '../../lib/submitDraft'
import { resumeNow, subscribeUploads } from '../../lib/uploadManager'
import { useI18n } from '../../i18n'
import { useAuth } from '../../lib/auth'
import { isDuplicate, prepareMedia } from '../../lib/mediaPrecheck'
import { AnimalRow, useAnimals } from './Animals'

const PURPOSES: { id: RecordingPurpose; icon: typeof Camera; media: ('video' | 'image')[] }[] = [
  { id: 'mobility', icon: Footprints, media: ['video'] },
  { id: 'body_condition', icon: Scale, media: ['image'] },
  { id: 'health', icon: HeartPulse, media: ['video', 'image'] },
  { id: 'identity', icon: ScanFace, media: ['image'] },
  { id: 'insurance', icon: ShieldCheck, media: ['image', 'video'] },
]
const PHOTO_ROLES: EvidenceRole[] = ['registration_photo', 'muzzle_photo', 'coat_photo', 'ear_tag_photo', 'incident_photo', 'other']
const MAX_GALLERY_SECONDS = 60

function videoDuration(blob: Blob): Promise<number | null> {
  return new Promise((resolve) => {
    const v = document.createElement('video')
    v.preload = 'metadata'
    const url = URL.createObjectURL(blob)
    v.onloadedmetadata = () => {
      URL.revokeObjectURL(url)
      resolve(Number.isFinite(v.duration) ? v.duration : null)
    }
    v.onerror = () => resolve(null)
    v.src = url
  })
}

function FilePreview({ f, onRemove, onRole }: { f: DraftFile; onRemove: () => void; onRole: (r: EvidenceRole) => void }) {
  const { t } = useI18n()
  const url = useMemo(() => URL.createObjectURL(f.blob), [f.blob])
  useEffect(() => () => URL.revokeObjectURL(url), [url])
  return (
    <Card className="p-2">
      {f.error && (() => { const key = `upload.reason.${f.error}`; return <Notice tone="warn">{t(key) === key ? t('upload.file_rejected') : t(key)}</Notice> })()}
      {f.kind === 'video'
        ? <video src={url} controls playsInline className="aspect-video w-full rounded-xl bg-ink" />
        : <img src={url} alt="" className="max-h-64 w-full rounded-xl object-contain bg-paper" />}
      <div className="mt-2 flex items-center gap-2">
        {f.kind === 'image' ? (
          <Select aria-label={t('record.photo_role')} value={f.evidence_role ?? 'other'} onChange={(e) => onRole(e.target.value as EvidenceRole)} className="min-h-10 flex-1 text-sm">
            {PHOTO_ROLES.map((r) => <option key={r} value={r}>{t(`role.${r}`)}</option>)}
          </Select>
        ) : (
          <span className="flex-1 text-sm text-muted">{t('role.video')} · {fmtBytes(f.blob.size)}</span>
        )}
        <Button type="button" size="md" variant="ghost" icon={Trash2} onClick={onRemove}>{t('record.remove')}</Button>
      </div>
    </Card>
  )
}

export function RecordPage() {
  const { t } = useI18n()
  const nav = useNavigate()
  const qc = useQueryClient()
  const [params, setParams] = useSearchParams()
  const animals = useAnimals()
  const animalId = params.get('animal')
  const purpose = params.get('purpose') as RecordingPurpose | null
  const caseId = params.get('case') ?? undefined
  const animal = animals.data?.find((a) => a.id === animalId)
  const purposeDef = PURPOSES.find((p) => p.id === purpose)

  const [files, setFiles] = useState<DraftFile[]>([])
  const [obs, setObs] = useState<ObservationFields>({})
  const [consentStorage, setConsentStorage] = useState(true)
  const [consentResearch, setConsentResearch] = useState(false)
  const [camError, setCamError] = useState<string | null>(null)
  const [progress, setProgress] = useState<SubmitProgress | null>(null)
  const [submitErr, setSubmitErr] = useState<unknown>(null)
  const [busy, setBusy] = useState(false)
  const [identityMode, setIdentityMode] = useState<'enrol' | 'query'>('enrol')
  const draftRef = useRef<Draft | null>(null)
  const { user } = useAuth()
  const nativeVideo = useRef<HTMLInputElement>(null)
  const nativePhoto = useRef<HTMLInputElement>(null)
  const gallery = useRef<HTMLInputElement>(null)
  const errorRef = useRef<HTMLDivElement>(null)

  useEffect(() => subscribeUploads((id, view) => {
    if (draftRef.current?.id === id && view.progress) setProgress(view.progress)
  }), [])
  useEffect(() => { if (submitErr) errorRef.current?.focus() }, [submitErr])

  const set = (k: string, v: string) => setParams((p) => { p.set(k, v); return p })

  const addBlob = async (blob: Blob, source: 'camera' | 'gallery', name?: string) => {
    const file = blob instanceof File ? blob : new File([blob], name ?? `capture-${Date.now()}.${blob.type.includes('mp4') ? 'mp4' : blob.type.includes('jpeg') ? 'jpg' : 'webm'}`, { type: blob.type, lastModified: Date.now() })
    const prepared = await prepareMedia(file)
    if (prepared.error) return setCamError(t(prepared.error))
    if (await isDuplicate(file, files)) return setCamError(t('upload.duplicate'))
    blob = prepared.blob
    name = prepared.name
    const kind = prepared.kind
    if (kind === 'video' && source === 'gallery') {
      const d = await videoDuration(blob)
      if (d && d > MAX_GALLERY_SECONDS) return setCamError(t('record.gallery_too_long', { s: Math.round(d) }))
    }
    setCamError(null)
    setFiles((fs) => [...fs, {
      blob, kind, capture_source: source, captured_at: new Date(file.lastModified).toISOString(),
      clientFileRef: crypto.randomUUID?.() ?? `${Date.now()}-${Math.random()}`,
      lastModified: file.lastModified,
      sourceName: file.name,
      sourceSize: file.size,
      name: name ?? `${kind}-${Date.now()}`,
      evidence_role: kind === 'image' ? (purpose === 'identity' ? 'muzzle_photo' : purpose === 'insurance' ? 'ear_tag_photo' : 'incident_photo') : 'video',
    }])
  }
  const onPick = (source: 'camera' | 'gallery') => (e: React.ChangeEvent<HTMLInputElement>) => {
    Array.from(e.target.files ?? []).forEach((f) => void addBlob(f, source, f.name))
    e.target.value = ''
  }

  const submit = async () => {
    if (!animal || !purpose) return
    if (!files.length) return setSubmitErr({ code: 'no_files' })
    if (!consentStorage) return setSubmitErr({ code: 'consent_storage_required' })
    setBusy(true)
    setSubmitErr(null)
    const d: Draft = draftRef.current ?? {
      id: newDraftId(), userId: user?.id, animalId: animal.id, animalLabel: animal.name || animal.local_id, purpose, identityMode, caseId,
      observation: obs, consentResearch, files, updatedAt: new Date().toISOString(),
    }
    draftRef.current = d
    try {
      d.files = files
      d.identityMode = identityMode
      await drafts.save(d)
      const rec = await resumeNow(d.id, { onProgress: setProgress })
      qc.invalidateQueries({ queryKey: ['recordings'] })
      nav(`/recordings/${rec.id}`, { replace: true })
    } catch (e) {
      setSubmitErr(e)
      setFiles([...d.files])
    } finally {
      setBusy(false)
    }
  }

  // Step 1: animal
  if (!animalId || !animal) {
    if (animals.isLoading) return <Spinner />
    return (
      <div>
        <PageHeader title={t('record.choose_animal')} />
        {animals.data?.length === 0 && <Empty>{t('animals.empty')}</Empty>}
        <div className="space-y-2">
          {animals.data?.filter((a) => a.status === 'active').map((a) => (
            <div key={a.id} onClickCapture={(e) => { e.preventDefault(); set('animal', a.id) }}>
              <AnimalRow a={a} to="#" />
            </div>
          ))}
        </div>
      </div>
    )
  }
  const label = animal.name || animal.local_id

  // Step 2: purpose
  if (!purposeDef) {
    return (
      <div>
        <PageHeader title={t('record.title', { name: label })} back={`/animals/${animal.id}`} />
        <p className="mb-3 font-semibold">{t('record.purpose')}</p>
        <div className="space-y-2">
          {PURPOSES.map((p) => (
            <button key={p.id} onClick={() => set('purpose', p.id)} className="flex w-full items-center gap-4 rounded-2xl border border-line bg-white p-4 text-left active:bg-leaf-50">
              <span className="flex size-12 items-center justify-center rounded-xl bg-leaf-50 text-leaf-700"><p.icon className="size-6" /></span>
              <span>
                <span className="block font-bold">{t(`record.purpose.${p.id}`)}</span>
                <span className="block text-sm text-muted">{t(`record.purpose.${p.id}.sub`)}</span>
              </span>
            </button>
          ))}
        </div>
      </div>
    )
  }

  const wantsVideo = purposeDef.media.includes('video')
  const wantsPhoto = purposeDef.media.includes('image')
  const guideKeys = [1, 2, 3, 4].map((i) => `record.guide.${purposeDef.id}.${i}`).filter((k) => t(k) !== k)
  const pct = progress?.overallPct ?? 0

  return (
    <div className="space-y-4">
      <PageHeader title={t('record.title', { name: label })} back={`/animals/${animal.id}`} />
      <Card>
        <div className="mb-2 flex items-center gap-2 font-bold"><purposeDef.icon className="size-5 text-leaf-700" />{t(`record.purpose.${purposeDef.id}`)}</div>
        <h2 className="text-sm font-semibold text-muted">{t('record.howto')}</h2>
        <ol className="mt-1 list-decimal space-y-1 pl-5 text-sm">{guideKeys.map((k) => <li key={k}>{t(k)}</li>)}</ol>
        {purposeDef.id === 'mobility' && <MobilityDiagram />}
        {(purposeDef.id === 'identity' || purposeDef.id === 'body_condition') && <CaptureGuideOverlay kind={purposeDef.id} />}
        {purposeDef.id === 'identity' && <div className="mt-3 flex gap-2"><Button type="button" size="md" variant={identityMode === 'enrol' ? 'primary' : 'secondary'} onClick={() => setIdentityMode('enrol')}>{t('record.identity.enrol')}</Button><Button type="button" size="md" variant={identityMode === 'query' ? 'primary' : 'secondary'} onClick={() => setIdentityMode('query')}>{t('record.identity.query')}</Button></div>}
      </Card>

      {!busy && (
        <div className="space-y-2">
          {wantsVideo && liveCameraSupported() && !files.some((f) => f.kind === 'video' && f.capture_source === 'camera') && (
            <CameraRecorder onCapture={(b) => void addBlob(b, 'camera', `recording.${b.type.includes('mp4') ? 'mp4' : 'webm'}`)} onError={(c) => setCamError(t(`err.${c}`))} />
          )}
          <div className="grid grid-cols-2 gap-2">
            {wantsVideo && <Button type="button" variant="secondary" icon={Camera} onClick={() => nativeVideo.current?.click()}>{t('record.open_native')}</Button>}
            {wantsPhoto && <Button type="button" variant={wantsVideo ? 'secondary' : 'primary'} icon={ImagePlus} onClick={() => nativePhoto.current?.click()}>{t('record.take_photo')}</Button>}
            <Button type="button" variant="secondary" icon={Upload} onClick={() => gallery.current?.click()} className={clsx(!(wantsVideo && wantsPhoto) && 'col-span-1')}>{t('record.from_gallery')}</Button>
          </div>
          <input ref={nativeVideo} type="file" accept="video/*" capture="environment" hidden onChange={onPick('camera')} />
          <input ref={nativePhoto} type="file" accept="image/jpeg,image/png,image/webp,image/heic,image/heif,.heic,.heif" capture="environment" hidden onChange={onPick('camera')} />
          <input ref={gallery} type="file" accept={[wantsVideo && 'video/*,.3gp,.3gpp,.mov', wantsPhoto && 'image/jpeg,image/png,image/webp,image/heic,image/heif,.heic,.heif'].filter(Boolean).join(',')} multiple hidden onChange={onPick('gallery')} />
          {camError && <Notice tone="warn">{camError}</Notice>}
        </div>
      )}

      {files.length > 0 && (
        <section>
          <h2 className="mb-2 font-bold">{t('record.preview')}</h2>
          <div className="space-y-2">
            {files.map((f, i) => (
              <FilePreview key={i} f={f}
                onRemove={() => !busy && setFiles(files.filter((_, j) => j !== i))}
                onRole={(r) => setFiles(files.map((x, j) => (j === i ? { ...x, evidence_role: r } : x)))} />
            ))}
          </div>
        </section>
      )}

      {(purposeDef.id === 'health' || purposeDef.id === 'mobility') && !busy && (
        <details className="rounded-2xl border border-line bg-white p-4" open={purposeDef.id === 'health'}>
          <summary className="cursor-pointer font-bold">{t('record.observations')}</summary>
          <p className="mb-3 text-sm text-muted">{t('record.observations_sub')}</p>
          <ObservationForm value={obs} onChange={setObs}
            keys={purposeDef.id === 'mobility' ? ['gait', 'appetite', 'behaviour', 'wounds'] : undefined} />
        </details>
      )}

      <Card className="space-y-3">
        <label className="flex gap-3 text-sm">
          <input type="checkbox" checked={consentStorage} onChange={(e) => setConsentStorage(e.target.checked)} className="mt-1 size-5 accent-leaf-600" disabled={busy} />
          {t('record.consent_storage')}
        </label>
        <label className="flex gap-3 text-sm">
          <input type="checkbox" checked={consentResearch} onChange={(e) => setConsentResearch(e.target.checked)} className="mt-1 size-5 accent-leaf-600" disabled={busy} />
          {t('record.consent_research')}
        </label>
      </Card>

      {busy && progress && (
        <Card>
          <div className="mb-2 flex justify-between text-sm font-semibold">
            <span aria-live="polite" role="status">{progress.upload?.state === 'waiting_network' ? t('record.waiting_network')
              : progress.upload?.state === 'retrying' ? t('record.retrying')
                : progress.upload?.state === 'verifying' ? t('record.verifying') : t('record.uploading', { pct })}</span>
            <span>{progress.fileIndex + 1}/{progress.fileCount}</span>
          </div>
          <div className="h-3 overflow-hidden rounded-full bg-leaf-50" role="progressbar" aria-label={t('record.upload_progress')} aria-valuenow={pct} aria-valuemin={0} aria-valuemax={100}>
            <div className="h-full bg-leaf-600 transition-all" style={{ width: `${pct}%` }} />
          </div>
          <p className="mt-2 text-xs text-muted">{t('record.keep_open')}</p>
        </Card>
      )}
      {submitErr != null && (
        <div ref={errorRef} tabIndex={-1} aria-live="assertive" className="space-y-2">
          {(submitErr as { code?: string }).code === 'no_files' ? <Notice tone="warn">{t('record.no_files')}</Notice> : (submitErr as Error).message === 'draft_storage_full' ? <Notice tone="danger">{t('upload.storage_full')}</Notice> : (submitErr as Error).message === 'upload.file_rejected' ? <Notice tone="warn">{t('upload.file_rejected')}</Notice> : <ErrorNotice error={submitErr} />}
          {draftRef.current && ((submitErr as ApiError).status === 0 || (submitErr as ApiError).status >= 500) && <Notice>{t('record.saved_draft')}</Notice>}
        </div>
      )}
      <Button className="w-full" onClick={submit} loading={busy} disabled={!files.length}>{submitErr && draftRef.current ? t('common.retry') : t('record.submit')}</Button>
    </div>
  )
}

/** Simple inline diagram: phone held side-on, animal walking across the frame. */
function MobilityDiagram() {
  const { t } = useI18n()
  return (
    <svg viewBox="0 0 320 110" className="mt-3 w-full" role="img" aria-label={t('record.side_view_diagram')}>
      <rect x="0" y="92" width="320" height="4" fill="#dcdccf" />
      <g fill="#2f6b3a">
        <rect x="150" y="40" width="90" height="32" rx="12" />
        <rect x="232" y="30" width="26" height="20" rx="6" />
        <rect x="158" y="70" width="8" height="22" /><rect x="176" y="70" width="8" height="22" />
        <rect x="214" y="70" width="8" height="22" /><rect x="228" y="70" width="8" height="22" />
      </g>
      <path d="M140 56 h-40" stroke="#d99a1e" strokeWidth="3" markerEnd="url(#a)" />
      <defs><marker id="a" markerWidth="8" markerHeight="8" refX="4" refY="4" orient="auto"><path d="M0,0 L8,4 L0,8z" fill="#d99a1e" /></marker></defs>
      <rect x="22" y="44" width="34" height="22" rx="4" fill="none" stroke="#1c2b20" strokeWidth="3" />
      <text x="16" y="84" fontSize="10" fill="#5d6b60">4–6 m</text>
    </svg>
  )
}

function CaptureGuideOverlay({ kind }: { kind: 'identity' | 'body_condition' }) {
  const { t } = useI18n()
  return <div className="mt-3 flex justify-center" aria-label={t(kind === 'identity' ? 'record.guide.identity.1' : 'record.guide.body_condition.1')}>
    <svg viewBox="0 0 220 130" className="h-28 w-56 rounded-xl border-2 border-dashed border-leaf-700 bg-paper" role="img" aria-hidden="true">
      {kind === 'identity' ? <><circle cx="110" cy="66" r="43" fill="none" stroke="#2f6b3a" strokeWidth="3"/><ellipse cx="94" cy="70" rx="6" ry="9" fill="#1c2b20"/><ellipse cx="126" cy="70" rx="6" ry="9" fill="#1c2b20"/><path d="M68 20h20M68 20v20M152 20h-20M152 20v20M68 112h20M68 112V92M152 112h-20M152 112V92" fill="none" stroke="#d99a1e" strokeWidth="3"/></>
        : <><path d="M45 48 Q72 26 91 42 L110 58 L129 42 Q148 26 175 48 L163 96 Q145 110 110 111 Q75 110 57 96Z" fill="#d8ead8" stroke="#2f6b3a" strokeWidth="3"/><path d="M45 48L28 34M175 48l17-14M110 58v45" fill="none" stroke="#1c2b20" strokeWidth="3"/><path d="M26 22h168" stroke="#d99a1e" strokeWidth="3" strokeDasharray="5 4"/></>}
    </svg>
  </div>
}
