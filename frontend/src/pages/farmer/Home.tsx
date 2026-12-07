import { useQuery, useQueryClient } from '@tanstack/react-query'
import { CloudUpload, HeartPulse, SunMedium, Video } from 'lucide-react'
import { useEffect, useState } from 'react'
import { Link, useNavigate } from 'react-router-dom'
import { api } from '../../api/client'
import { ACTIVE_STATES, type Environment, type Recording } from '../../api/types'
import { SectionTitle } from '../../components/Layout'
import { Button, Card, Empty, ErrorNotice, RiskBadge, Spinner } from '../../components/ui'
import { useAuth } from '../../lib/auth'
import { drafts, type Draft } from '../../lib/drafts'
import { fmtDateTime } from '../../lib/format'
import { resumeNow, subscribeUploads } from '../../lib/uploadManager'
import { useI18n } from '../../i18n'
import { useAnimals } from './Animals'
import { useFarms } from './Farms'

function PendingDrafts() {
  const { t, lang } = useI18n()
  const nav = useNavigate()
  const qc = useQueryClient()
  const [list, setList] = useState<Draft[]>([])
  const [busy, setBusy] = useState<string | null>(null)
  const [pct, setPct] = useState(0)
  const [progressById, setProgressById] = useState<Record<string, number>>({})
  const [err, setErr] = useState<unknown>(null)
  const { user } = useAuth()
  const load = () => (user ? drafts.forUser(user.id) : Promise.resolve([])).then(setList).catch(() => setList([]))
  // eslint-disable-next-line react-hooks/exhaustive-deps
  useEffect(() => {
    void load()
    return subscribeUploads((id, view) => {
      if (view.progress) setProgressById((current) => ({ ...current, [id]: view.progress!.overallPct }))
      if (!view.running && !view.progress) setProgressById((current) => { const next = { ...current }; delete next[id]; return next })
      void load()
    })
  }, [user?.id])
  if (!list.length) return null
  const resume = async (d: Draft, bypassRetryAt = false) => {
    setBusy(d.id); setErr(null)
    try {
      const rec = await resumeNow(d.id, { bypassRetryAt, onProgress: (p) => setPct(p.overallPct) })
      qc.invalidateQueries({ queryKey: ['recordings'] })
      nav(`/recordings/${rec.id}`)
    } catch (e) { setErr(e) } finally { setBusy(null); void load() }
  }
  return (
    <Card className="border-turmeric-500/50 bg-turmeric-100/40">
      <h2 className="mb-2 flex items-center gap-2 font-bold"><CloudUpload className="size-5" />{t('home.pending_drafts')}</h2>
      {list.map((d) => (
        <div key={d.id} aria-live="polite" className="flex items-center justify-between gap-2 border-t border-line py-2 first:border-0">
          <div className="text-sm"><b>{d.animalLabel}</b> · {t(`record.purpose.${d.purpose}`)}<div className="text-xs text-muted">{fmtDateTime(d.updatedAt, lang)} · {d.files.length}</div>{progressById[d.id] !== undefined && <div role="status" aria-live="polite" className="text-xs">{t('home.uploading', { pct: progressById[d.id] })}</div>}{d.state && <div className="text-xs" role="status">{t(d.state === 'blocked' ? 'upload.blocked' : d.state === 'auth_required' ? 'upload.auth_required' : d.state === 'rejected' ? 'upload.file_rejected' : 'upload.paused')}</div>}{d.state === 'blocked' && d.error && <code className="block text-xs">{d.error}</code>}{d.state === 'paused' && d.retryAt && <div className="text-xs text-muted">{t('upload.next_retry', { time: fmtDateTime(new Date(d.retryAt).toISOString(), lang) })}</div>}{d.files.filter((f) => f.error).map((f, i) => { const reasonKey = `upload.reason.${f.error}`; return <div key={i} className="text-xs text-clay-700">{t(reasonKey) === reasonKey ? t('upload.file_rejected') : t(reasonKey)} <Button variant="ghost" onClick={() => { d.files = d.files.filter((x) => x !== f); d.state = undefined; d.error = undefined; void drafts.save(d).then(load) }}>{t('record.remove')}</Button></div> })}</div>
          <div className="flex gap-1">
            <Button onClick={() => resume(d, d.state === 'paused')} loading={busy === d.id} disabled={d.state === 'blocked' || d.state === 'auth_required'}>{busy === d.id ? `${pct}%` : d.state === 'paused' ? t('upload.retry_now') : t('home.resume')}</Button>
            <Button variant="ghost" onClick={() => window.confirm(t('home.discard_confirm')) && drafts.remove(d.id).then(load)} disabled={!!busy}>{t('home.discard')}</Button>
          </div>
        </div>
      ))}
      {err != null && <ErrorNotice error={err} />}
      <p className="mt-2 text-xs text-muted">{t('home.drafts_note')}</p>
    </Card>
  )
}

function HeatSummary({ farmId }: { farmId: string }) {
  const { t } = useI18n()
  const { data } = useQuery({ queryKey: ['env', farmId], queryFn: () => api<Environment>(`/farms/${farmId}/environment`) })
  const worst = data?.alerts.reduce<typeof data.alerts[number] | null>((w, a) => (!w || a.peak_thi > w.peak_thi ? a : w), null)
  return (
    <Link to="/environment" className="flex items-center gap-3 rounded-2xl border border-line bg-white p-3">
      <SunMedium className="size-8 text-turmeric-500" aria-hidden />
      <div className="flex-1">
        <div className="text-sm font-semibold">{t('home.heat_today')}</div>
        {worst ? <div className="text-xs text-muted">THI {worst.peak_thi} · {t(`heat.group.${worst.species_group}`)}</div> : <div className="text-xs text-muted">{t('heat.no_data')}</div>}
      </div>
      {worst && <RiskBadge level={worst.peak_level} />}
    </Link>
  )
}

export function HomePage() {
  const { t, lang } = useI18n()
  const { user } = useAuth()
  const farms = useFarms()
  const animals = useAnimals()
  const recs = useQuery({
    queryKey: ['recordings'],
    queryFn: () => api<Recording[]>('/recordings?limit=8'),
    refetchInterval: (q) => (q.state.data?.some((r) => ACTIVE_STATES.includes(r.status)) ? 4000 : false),
  })
  if (farms.isLoading) return <Spinner />
  if (farms.data?.length === 0) {
    return <Empty action={<Link to="/farms/new?first=1"><Button>{t('farm.add')}</Button></Link>}>{t('home.add_farm_first')}</Empty>
  }
  const attention = animals.data?.filter((a) => a.latest_triage_level && a.latest_triage_level !== 'monitor') ?? []
  return (
    <div className="space-y-4">
      <h1 className="text-xl font-bold">{t('home.greeting', { name: user?.full_name.split(' ')[0] })}</h1>
      <PendingDrafts />
      <Link to="/record" className="flex items-center gap-4 rounded-2xl bg-leaf-600 p-5 text-white shadow-sm active:bg-leaf-700">
        <span className="flex size-14 items-center justify-center rounded-2xl bg-white/15"><Video className="size-8" /></span>
        <span><span className="block text-lg font-extrabold">{t('home.quick_record')}</span><span className="block text-sm text-white/85">{t('home.quick_record_sub')}</span></span>
      </Link>
      <div className="grid grid-cols-2 gap-3">
        <Link to="/health-check" className="rounded-2xl border border-line bg-white p-3">
          <HeartPulse className="mb-1 size-7 text-clay-600" />
          <div className="font-semibold">{t('home.health_check')}</div>
          <div className="text-xs text-muted">{t('home.health_check_sub')}</div>
        </Link>
        {farms.data?.[0] && <HeatSummary farmId={farms.data[0].id} />}
      </div>
      {attention.length > 0 && (
        <>
          <SectionTitle>{t('home.need_attention')}</SectionTitle>
          {attention.map((a) => (
            <Link key={a.id} to={`/animals/${a.id}`} className="flex items-center justify-between rounded-2xl border border-line bg-white p-3">
              <span className="font-semibold">{a.name || a.local_id}</span>
              <span className="text-sm text-clay-700">{t(`triage.${a.latest_triage_level}`)}</span>
            </Link>
          ))}
        </>
      )}
      <SectionTitle>{t('home.recent')}</SectionTitle>
      {recs.isLoading && <Spinner />}
      {recs.data?.length === 0 && <Empty icon={Video}>{t('home.no_recordings')}</Empty>}
      <div className="space-y-2">
        {recs.data?.map((r) => (
          <Link key={r.id} to={`/recordings/${r.id}`} className="flex items-center gap-3 rounded-2xl border border-line bg-white p-3">
            {r.media[0]?.thumb_url ? <img src={r.media[0].thumb_url} alt="" className="size-12 rounded-lg object-cover" /> : <div className="size-12 rounded-lg bg-leaf-50" />}
            <div className="min-w-0 flex-1">
              <div className="truncate font-semibold">{r.animal_name} · {t(`record.purpose.${r.purpose}`)}</div>
              <div className="text-xs text-muted">{fmtDateTime(r.created_at, lang)}</div>
            </div>
            <span className={`text-right text-xs font-semibold ${r.status === 'COMPLETED' ? 'text-leaf-700' : r.status === 'FAILED' || r.status === 'INCONCLUSIVE' ? 'text-clay-700' : 'text-turmeric-700'}`}>{t(`status.${r.status}`)}</span>
          </Link>
        ))}
      </div>
    </div>
  )
}
