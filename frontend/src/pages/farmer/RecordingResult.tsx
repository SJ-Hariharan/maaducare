import { useQuery, useQueryClient } from '@tanstack/react-query'
import { useEffect, useState } from 'react'
import clsx from 'clsx'
import { CheckCircle2, CircleSlash, FlaskConical, History, RotateCcw, TriangleAlert, XCircle } from 'lucide-react'
import { Link, useParams } from 'react-router-dom'
import { api, ApiError, getRecordingModelRuns } from '../../api/client'
import { ACTIVE_STATES, type AnalysisResult, type Animal, type ModelRunOut, type Recording, type Triage } from '../../api/types'
import { StatusTracker } from '../../components/StatusTracker'
import { Button, Card, ErrorNotice, Notice, PageHeader, Spinner } from '../../components/ui'
import { fmtDateTime } from '../../lib/format'
import { useI18n } from '../../i18n'
import { ModelRunCard } from '../../components/ModelRunCard'
import { useAuth } from '../../lib/auth'

export const retryRecordingProcessing = (id: string) => api(`/recordings/${id}/retry`, { method: 'POST' })

export function useRecording(id: string) {
  const qc = useQueryClient()
  const q = useQuery({
    queryKey: ['recording', id],
    queryFn: () => api<Recording>(`/recordings/${id}`),
    refetchInterval: (q) => (q.state.data && ACTIVE_STATES.includes(q.state.data.status) ? 3000 : false),
  })
  const status = q.data?.status
  const animalId = q.data?.animal_id
  useEffect(() => {
    if (status && animalId && !ACTIVE_STATES.includes(status)) {
      for (const key of [['timeline', animalId], ['animal', animalId], ['animals'], ['recordings'], ['unread']]) {
        void qc.invalidateQueries({ queryKey: key })
      }
    }
  }, [status, animalId, qc])
  return q
}

// Model tasks render as ModelRunCards (with version, quality, uncertainty); not repeated as generic modules.
const MODEL_TASKS = ['lameness', 'bcs', 'muzzle_embed']
const ORDER = ['triage', 'recording_suitability', 'media_quality', 'evidence_integrity', 'animal_presence', 'gait_screening']
const STATUS_ICON = {
  ok: [CheckCircle2, 'text-leaf-700'], warning: [TriangleAlert, 'text-turmeric-700'], inconclusive: [TriangleAlert, 'text-clay-700'],
  not_run: [CircleSlash, 'text-muted'], error: [XCircle, 'text-clay-700'],
} as const

export function TriageCard({ triage }: { triage: Pick<Triage, 'level' | 'fired_rules' | 'recommendations' | 'limitations' | 'engine_version' | 'inputs_used'> & { created_at?: string } }) {
  const { t, lang } = useI18n()
  const tone = triage.level === 'urgent' ? 'border-clay-600 bg-clay-100' : triage.level === 'contact_vet' ? 'border-turmeric-500 bg-turmeric-100' : 'border-leaf-600/40 bg-leaf-50'
  return (
    <div className={clsx('rounded-2xl border-2 p-4', tone)}>
      <p className="text-xs font-semibold uppercase tracking-wide text-muted">{t('module.triage')}</p>
      <h2 className="text-lg font-extrabold leading-snug">{t(`triage.${triage.level}`)}</h2>
      <p className="mt-1 text-sm">{t(`triage.${triage.level}.sub`)}</p>
      {triage.fired_rules.length > 0 && (
        <>
          <h3 className="mt-3 text-sm font-bold">{t('triage.why')}</h3>
          <ul className="mt-1 list-disc space-y-0.5 pl-5 text-sm">{triage.fired_rules.map((r) => <li key={r.id}>{t(r.reason_key)} <span className="text-xs text-muted">({r.id})</span></li>)}</ul>
        </>
      )}
      <h3 className="mt-3 text-sm font-bold">{t('result.next_steps')}</h3>
      <ul className="mt-1 list-disc space-y-0.5 pl-5 text-sm">{triage.recommendations.map((r) => <li key={r}>{t(r)}</li>)}</ul>
      <details className="mt-3 text-xs text-muted">
        <summary className="cursor-pointer font-semibold">{t('result.limitations')} · {t('triage.rules', { v: triage.engine_version })}</summary>
        <p className="mt-1">{t('triage.signs_used')}: {Object.entries(triage.inputs_used).map(([k, v]) => `${t(`obs.${k}`)}: ${k === 'temperature_c' ? `${v} °C` : t(`obs.${k}.${v}`)}`).join(' · ') || '—'}</p>
        <ul className="mt-1 list-disc pl-5">{triage.limitations.map((l) => <li key={l}>{t(l)}</li>)}</ul>
        {triage.created_at && <p className="mt-1">{fmtDateTime(triage.created_at, lang)}</p>}
      </details>
    </div>
  )
}

function ModuleCard({ r }: { r: AnalysisResult }) {
  const { t } = useI18n()
  const [Icon, color] = STATUS_ICON[r.status]
  const d = r.details
  return (
    <Card>
      <div className="flex items-start gap-3">
        <Icon className={clsx('mt-0.5 size-5 shrink-0', color)} aria-hidden />
        <div className="min-w-0 flex-1">
          <div className="flex flex-wrap items-center gap-2">
            <h3 className="font-bold">{t(`module.${r.module}`)}</h3>
            {r.classification === 'experimental' && <span className="inline-flex items-center gap-1 rounded bg-sky-100 px-1.5 py-0.5 text-[11px] font-semibold text-sky-700"><FlaskConical className="size-3" />{t('result.experimental')}</span>}
            {r.status === 'not_run' && <span className="text-xs text-muted">{t('result.not_run')}</span>}
          </div>
          <p className="text-sm">{t(r.summary)}</p>
          {r.module === 'media_quality' && (
            <p className="mt-1 text-xs text-muted">
              {d.usable_frames}/{d.frames_analysed} · {d.duration_s ? `${d.duration_s}s · ` : ''}{d.width}×{d.height}
              {Object.keys(d.issue_counts ?? {}).length > 0 && ` · ${Object.entries(d.issue_counts).map(([k, n]) => `${t(`issue.${k}`)} ×${n}`).join(', ')}`}
            </p>
          )}
          {r.module === 'recording_suitability' && (
            <ul className="mt-1 space-y-0.5 text-xs">
              {(d.checks as { id: string; passed: boolean; value: unknown }[]).map((c) => (
                <li key={c.id} className={c.passed ? 'text-leaf-700' : 'text-clay-700'}>{c.passed ? '✓' : '✗'} {t(`check.${c.id}`)} <span className="text-muted">({String(c.value)})</span></li>
              ))}
            </ul>
          )}
          {r.module === 'evidence_integrity' && d.sha256 && (
            <details className="mt-1 text-xs text-muted"><summary className="cursor-pointer">{t('result.fingerprint')}</summary>
              {Object.values(d.sha256 as Record<string, string>).map((h) => <code key={h} className="block break-all">{h}</code>)}
            </details>
          )}
          {r.limitations.length > 0 && (
            <details className="mt-1 text-xs text-muted"><summary className="cursor-pointer">{t('result.limitations')}</summary>
              <ul className="list-disc pl-5">{r.limitations.map((l) => <li key={l}>{t(l)}</li>)}</ul>
              <p>{r.module_version}</p>
            </details>
          )}
        </div>
      </div>
    </Card>
  )
}

export function RecordingResultPage() {
  const { id = '' } = useParams()
  const { t, lang } = useI18n()
  const { data: rec, isLoading, error, refetch } = useRecording(id)
  const modelRuns = useQuery({ queryKey: ['model-runs-recording', id], queryFn: () => getRecordingModelRuns(id), enabled: !!id, refetchInterval: () => rec && ACTIVE_STATES.includes(rec.status) ? 3000 : false })
  // Polling stops once processing ends; fetch once more on every status change so results written by the final
  // job step are never missed.
  const refetchRuns = modelRuns.refetch
  useEffect(() => { if (rec?.status) void refetchRuns() }, [rec?.status, refetchRuns])
  const auth = useAuth()
  const user = auth?.user
  const correctionAccess = useQuery({ queryKey: ['animal-correction-access', rec?.animal_id], queryFn: () => api<Animal>(`/animals/${rec!.animal_id}`), enabled: !!rec?.animal_id && user?.role === 'vet', retry: false })
  // Hooks must run on every render, before the loading/error early returns below.
  const [retrying, setRetrying] = useState(false)
  const [retryError, setRetryError] = useState('')
  if (isLoading) return <Spinner />
  if (error || !rec) return <ErrorNotice error={error} onRetry={refetch} />
  const active = ACTIVE_STATES.includes(rec.status)
  const results = [...rec.results].sort((a, b) => ORDER.indexOf(a.module) - ORDER.indexOf(b.module))
  const triage = rec.observation?.triage
  const lastJob = rec.jobs[rec.jobs.length - 1]
  const retryProcessing = async () => {
    setRetrying(true); setRetryError('')
    try { await retryRecordingProcessing(rec.id); await refetch() }
    catch (e) { const code = e instanceof ApiError && e.status === 409 ? 'result.retry_not_allowed' : e instanceof ApiError && e.status === 429 ? 'result.retry_rate_limited' : 'result.retry_failed'; setRetryError(code) }
    finally { setRetrying(false) }
  }
  return (
    <div className="space-y-4">
      <PageHeader title={t('result.title')} back={`/animals/${rec.animal_id}`} />
      <p className="-mt-3 text-sm text-muted">{t('result.for', { name: rec.animal_name })} · {t(`record.purpose.${rec.purpose}`)} · {fmtDateTime(rec.created_at, lang)}</p>
      <Card><StatusTracker status={rec.status} detail={rec.status_detail} />
        {lastJob && lastJob.attempts > 1 && <p className="mt-1 text-center text-xs text-muted">{t('result.attempts', { a: lastJob.attempts, m: lastJob.max_attempts })}</p>}
      </Card>
      {rec.status === 'INCONCLUSIVE' && <Notice tone="warn">{t('suitability.retake')}</Notice>}
      {rec.status === 'RETRYABLE' && <Notice tone="warn">{t('result.retryable_explain')}</Notice>}
      {rec.status === 'FAILED' && <Notice tone="danger">{t('result.failed_explain')}</Notice>}
      {rec.retry_allowed && <div className="space-y-2"><Button onClick={retryProcessing} loading={retrying}>{t('result.retry_processing')}</Button>{retryError && <Notice tone="warn">{t(retryError)}</Notice>}</div>}
      {triage && <TriageCard triage={triage} />}
      {modelRuns.data && modelRuns.data.length > 0 && <section className="space-y-2"><h2 className="font-bold">{t('model.section')}</h2>{modelRuns.data.map((r: ModelRunOut) => <ModelRunCard key={r.id} run={r} canCorrect={user?.role === 'vet' && correctionAccess.data?.viewer_can_add_health === true} retryAllowed={rec.retry_allowed} onRetry={retryProcessing} onChanged={() => void modelRuns.refetch()} />)}</section>}
      {rec.media.length > 0 && (
        <div className="grid grid-cols-2 gap-2">
          {rec.media.map((m) => m.kind === 'video'
            ? <video key={m.id} src={m.preview_url ?? m.url ?? undefined} poster={m.thumb_url ?? undefined} controls playsInline className="col-span-2 aspect-video w-full rounded-xl bg-ink" />
            : <img key={m.id} src={m.thumb_url ?? m.url ?? undefined} alt={m.evidence_role ? t(`role.${m.evidence_role}`) : ''} className="aspect-square w-full rounded-xl object-cover" />)}
        </div>
      )}
      {!active && results.length > 0 && (
        <section className="space-y-2">
          <h2 className="font-bold">{t('result.what_we_checked')}</h2>
          {results.filter((r) => r.module !== 'triage' && !MODEL_TASKS.includes(r.module)).map((r) => <ModuleCard key={r.id} r={r} />)}
        </section>
      )}
      {!active && (
        <div className="grid grid-cols-2 gap-2">
          <Link to={`/animals/${rec.animal_id}`}><Button variant="secondary" icon={History} className="w-full">{t('result.open_history')}</Button></Link>
          <Link to={`/record?animal=${rec.animal_id}&purpose=${rec.purpose}`}><Button variant="secondary" icon={RotateCcw} className="w-full">{t('result.record_again')}</Button></Link>
        </div>
      )}
    </div>
  )
}
