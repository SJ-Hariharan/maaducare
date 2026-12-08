import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { FileText, HeartPulse, ShieldCheck, Video } from 'lucide-react'
import { useState } from 'react'
import { Link, useParams } from 'react-router-dom'
import { api, deleteMuzzleTemplate, getAnimalModelRuns, getMuzzleTemplates, openReport } from '../../api/client'
import type { Animal, Case, ModelRunOut, Policy, Recording, TimelineEvent } from '../../api/types'
import { AnimalAvatar } from '../../components/AnimalAvatar'
import { SectionTitle } from '../../components/Layout'
import { Button, Card, DemoTag, ErrorNotice, Field, Input, Notice, PageHeader, Select, Spinner, TriageBadge } from '../../components/ui'
import { fmtDate, fmtDateTime } from '../../lib/format'
import { useI18n } from '../../i18n'
import { ModelRunCard } from '../../components/ModelRunCard'
import { useAuth } from '../../lib/auth'

export function Timeline({ animalId }: { animalId: string }) {
  const { t, lang } = useI18n()
  const { data, isLoading } = useQuery({
    queryKey: ['timeline', animalId],
    queryFn: () => api<TimelineEvent[]>(`/animals/${animalId}/timeline`),
    refetchOnMount: 'always', // history must reflect recordings/checks done moments ago
  })
  if (isLoading) return <Spinner />
  if (!data?.length) return <p className="text-sm text-muted">{t('timeline.empty')}</p>
  return (
    <ol className="relative space-y-3 border-l-2 border-line pl-4">
      {data.map((e) => {
        const link = e.ref_type === 'recording' ? `/recordings/${e.ref_id}` : e.ref_type === 'model_run' && e.summary.recording_id ? `/recordings/${e.summary.recording_id}` : e.ref_type === 'observation' ? `/observations/${e.ref_id}`
          : e.ref_type === 'insurance_case' ? `/insurance/${e.ref_id}` : null
        const body = (
          <div>
            <div className="flex flex-wrap items-center gap-2 text-sm font-semibold">
              {t(`timeline.${e.event_type}`)}
              {e.summary.triage_level && <TriageBadge level={e.summary.triage_level} />}
              {e.summary.status && <span className="text-xs font-normal text-muted">{t(`status.${e.summary.status}`)}</span>}
              {e.summary.purpose && <span className="text-xs font-normal text-muted">{t(`record.purpose.${e.summary.purpose}`)}</span>}
              {e.summary.task && <span className="text-xs font-normal text-muted">{t(`model.${e.summary.task}`)}</span>}
              {e.summary.model_status && <span className="text-xs font-normal text-muted">{t(`model.status.${e.summary.model_status}`)}</span>}
              {e.summary.score && <span className="text-xs font-normal">BCS {e.summary.score}</span>}
              {e.summary.reference && <span className="text-xs font-normal">{e.summary.reference}</span>}
              {e.summary.to && <span className="text-xs font-normal">{t(`animal.status.${e.summary.to}`)}</span>}
            </div>
            <div className="text-xs text-muted">{fmtDateTime(e.occurred_at, lang)}</div>
          </div>
        )
        return (
          <li key={e.id} className="relative">
            <span className="absolute -left-[23px] top-1.5 size-3 rounded-full border-2 border-white bg-leaf-600" />
            {link ? <Link to={link} className="block hover:underline">{body}</Link> : body}
          </li>
        )
      })}
    </ol>
  )
}

function Policies({ animal }: { animal: Animal }) {
  const { t } = useI18n()
  const qc = useQueryClient()
  const [open, setOpen] = useState(false)
  const [form, setForm] = useState({ insurer_name: '', policy_number: '', sum_insured_inr: '' })
  const { data } = useQuery({ queryKey: ['policies', animal.id], queryFn: () => api<Policy[]>(`/animals/${animal.id}/policies`) })
  const m = useMutation({
    mutationFn: () => api(`/animals/${animal.id}/policies`, { method: 'POST', body: { ...form, sum_insured_inr: form.sum_insured_inr ? Number(form.sum_insured_inr) : null } }),
    onSuccess: () => { setOpen(false); qc.invalidateQueries({ queryKey: ['policies', animal.id] }) },
  })
  return (
    <div className="space-y-2">
      {data?.map((p) => <div key={p.id} className="text-sm">{p.insurer_name} · {p.policy_number}{p.sum_insured_inr ? ` · ₹${p.sum_insured_inr.toLocaleString('en-IN')}` : ''}</div>)}
      {open ? (
        <div className="space-y-2">
          <Field label={t('animal.insurer')}><Input value={form.insurer_name} onChange={(e) => setForm({ ...form, insurer_name: e.target.value })} /></Field>
          <Field label={t('animal.policy_no')}><Input value={form.policy_number} onChange={(e) => setForm({ ...form, policy_number: e.target.value })} /></Field>
          <Field label={t('animal.sum_insured')}><Input inputMode="numeric" value={form.sum_insured_inr} onChange={(e) => setForm({ ...form, sum_insured_inr: e.target.value })} /></Field>
          {m.error && <ErrorNotice error={m.error} />}
          <Button size="md" onClick={() => m.mutate()} loading={m.isPending} disabled={!form.insurer_name || !form.policy_number}>{t('common.save')}</Button>
        </div>
      ) : <Button size="md" variant="ghost" onClick={() => setOpen(true)}>+ {t('animal.add_policy')}</Button>}
    </div>
  )
}

function Bcs({ animal }: { animal: Animal }) {
  const { t } = useI18n()
  const qc = useQueryClient()
  const [score, setScore] = useState('3')
  const m = useMutation({
    mutationFn: () => api(`/animals/${animal.id}/bcs`, { method: 'POST', body: { score: Number(score), assessed_on: new Date().toISOString().slice(0, 10) } }),
    onSuccess: () => qc.invalidateQueries({ queryKey: ['timeline', animal.id] }),
  })
  return (
    <div>
      <p className="mb-2 text-xs text-muted">{t('animal.bcs_note')}</p>
      <div className="flex gap-2">
        <Select value={score} onChange={(e) => setScore(e.target.value)} aria-label={t('animal.bcs')} className="flex-1">
          {Array.from({ length: 17 }, (_, i) => (1 + i * 0.25).toFixed(2)).map((s) => <option key={s} value={s}>{s}</option>)}
        </Select>
        <Button size="md" onClick={() => m.mutate()} loading={m.isPending}>{t('common.save')}</Button>
      </div>
      {m.isSuccess && <Notice tone="ok" className="mt-2">{t('common.done')}</Notice>}
    </div>
  )
}

function EditDetails({ animal }: { animal: Animal }) {
  const { t } = useI18n()
  const qc = useQueryClient()
  const [open, setOpen] = useState(false)
  const [v, setV] = useState({ name: animal.name ?? '', breed: animal.breed ?? '', sex: animal.sex, approx_birth_year: animal.approx_birth_year?.toString() ?? '', notes: animal.notes ?? '' })
  const m = useMutation({
    mutationFn: () => api(`/animals/${animal.id}`, { method: 'PATCH', body: {
      name: v.name || null, breed: v.breed || null, sex: v.sex, notes: v.notes || null,
      approx_birth_year: v.approx_birth_year ? Number(v.approx_birth_year) : null } }),
    onSuccess: () => { qc.invalidateQueries({ queryKey: ['animal', animal.id] }); qc.invalidateQueries({ queryKey: ['animals'] }); setOpen(false) },
  })
  if (!open) return <Button size="md" variant="secondary" onClick={() => setOpen(true)}>{t('animal.edit')}</Button>
  return (
    <form className="space-y-2" onSubmit={(e) => { e.preventDefault(); m.mutate() }}>
      <Field label={t('animal.name')}><Input value={v.name} maxLength={80} onChange={(e) => setV({ ...v, name: e.target.value })} /></Field>
      <Field label={t('animal.breed')}><Input value={v.breed} maxLength={80} onChange={(e) => setV({ ...v, breed: e.target.value })} /></Field>
      <Field label={t('animal.sex')}><Select value={v.sex} onChange={(e) => setV({ ...v, sex: e.target.value as Animal['sex'] })}>
        <option value="female">{t('animal.female')}</option><option value="male">{t('animal.male')}</option></Select></Field>
      <Field label={t('animal.birth_year')}><Input type="number" inputMode="numeric" min={1990} max={2100} value={v.approx_birth_year} onChange={(e) => setV({ ...v, approx_birth_year: e.target.value })} /></Field>
      <Field label={t('animal.notes')}><Input value={v.notes} maxLength={2000} onChange={(e) => setV({ ...v, notes: e.target.value })} /></Field>
      {m.error && <ErrorNotice error={m.error} />}
      <div className="flex gap-2">
        <Button size="md" type="submit" loading={m.isPending}>{t('common.save')}</Button>
        <Button size="md" type="button" variant="ghost" onClick={() => setOpen(false)}>{t('common.cancel')}</Button>
      </div>
    </form>
  )
}

function StatusChange({ animal }: { animal: Animal }) {
  const { t } = useI18n()
  const qc = useQueryClient()
  const [status, setStatus] = useState<'sold' | 'deceased'>('sold')
  const [date, setDate] = useState(new Date().toISOString().slice(0, 10))
  const m = useMutation({
    mutationFn: () => api(`/animals/${animal.id}/status`, { method: 'POST', body: { status, event_date: date } }),
    onSuccess: () => { qc.invalidateQueries({ queryKey: ['animal', animal.id] }); qc.invalidateQueries({ queryKey: ['animals'] }) },
  })
  const save = () => window.confirm(t('animal.status_confirm', { name: animal.name || animal.local_id, status: t(`animal.status.${status}`) })) && m.mutate()
  return (
    <div className="space-y-2">
      <div className="flex flex-wrap gap-2">
        <Select value={status} onChange={(e) => setStatus(e.target.value as 'sold')} className="flex-1" aria-label={t('animal.change_status')}><option value="sold">{t('animal.status.sold')}</option><option value="deceased">{t('animal.status.deceased')}</option></Select>
        <Input type="date" value={date} onChange={(e) => setDate(e.target.value)} className="flex-1" aria-label={t('animal.status_date')} />
        <Button size="md" variant="secondary" onClick={save} loading={m.isPending}>{t('common.save')}</Button>
      </div>
      {m.error && <ErrorNotice error={m.error} />}
      <p className="text-xs text-muted">{t('animal.status_note')}</p>
    </div>
  )
}

export function AnimalDetailPage() {
  const { id = '' } = useParams()
  const { t, lang } = useI18n()
  const { data: a, isLoading, error, refetch } = useQuery({ queryKey: ['animal', id], queryFn: () => api<Animal>(`/animals/${id}`) })
  const { user } = useAuth()
  const recs = useQuery({ queryKey: ['recordings', id], queryFn: () => api<Recording[]>(`/recordings?animal_id=${id}&limit=10`) })
  const cases = useQuery({ queryKey: ['cases', id], queryFn: () => api<Case[]>(`/insurance/cases?animal_id=${id}`) })
  const modelRuns = useQuery({ queryKey: ['model-runs-animal', id], queryFn: () => getAnimalModelRuns(id) })
  const templates = useQuery({ queryKey: ['muzzle-templates', id], queryFn: () => getMuzzleTemplates(id) })
  const qc = useQueryClient()
  const setPhoto = useMutation({
    mutationFn: (mediaId: string) => api(`/animals/${id}`, { method: 'PATCH', body: { profile_media_id: mediaId } }),
    onSuccess: () => { qc.invalidateQueries({ queryKey: ['animal', id] }); qc.invalidateQueries({ queryKey: ['animals'] }) },
  })
  const removeTemplate = useMutation({ mutationFn: deleteMuzzleTemplate, onSuccess: () => { void qc.invalidateQueries({ queryKey: ['muzzle-templates', id] }) } })
  if (isLoading) return <Spinner />
  if (error || !a) return <ErrorNotice error={error} onRetry={refetch} />
  const photos = recs.data?.flatMap((r) => r.media.filter((m) => m.kind === 'image' && m.upload_status === 'stored')) ?? []
  return (
    <div>
      <PageHeader title={a.name || a.local_id} back="/animals" />
      <div className="flex items-center gap-4">
        <AnimalAvatar animal={a} size="lg" />
        <div className="text-sm">
          <div className="flex items-center gap-2 font-semibold">{a.local_id} · {t(`animal.${a.species}`)} {a.is_demo && <DemoTag />}</div>
          <div className="text-muted">{a.breed ?? '—'} · {t(`animal.${a.sex}`)}{a.approx_birth_year ? ` · ~${a.approx_birth_year}` : ''}</div>
          <div className="text-muted">{t('animal.registered')} {fmtDate(a.registration_date, lang)} · {t(`animal.status.${a.status}`)}</div>
          {a.latest_triage_level && <div className="mt-1"><TriageBadge level={a.latest_triage_level} /></div>}
        </div>
      </div>

      {a.status === 'active' && (
        <div className="mt-4 grid grid-cols-2 gap-2">
          <Link to={`/record?animal=${a.id}`}><Button icon={Video} className="w-full">{t('animal.record')}</Button></Link>
          <Link to={`/health-check/${a.id}`}><Button variant="secondary" icon={HeartPulse} className="w-full">{t('animal.health_check')}</Button></Link>
        </div>
      )}

      <SectionTitle>{t('animal.identifiers')}</SectionTitle>
      <Card className="space-y-1">
        {a.identifiers.length === 0 && <p className="text-sm text-muted">—</p>}
        {a.identifiers.map((i) => (
          <div key={i.id} className="flex items-center justify-between gap-2 text-sm">
            <span>{t(`ident.${i.kind}`)}: <b className="tracking-wider">{i.value}</b></span>
            <span className={i.verification_status === 'verified' ? 'text-leaf-700' : i.verification_status === 'disputed' ? 'text-clay-700' : 'text-turmeric-700'}>
              {t(`animal.${i.verification_status}`)}
            </span>
          </div>
        ))}
        {a.open_flag_count > 0 && <Notice className="mt-2">{t('animal.flags', { n: a.open_flag_count })}</Notice>}
      </Card>

      {photos.length > 0 && (
        <>
          <SectionTitle>{t('animal.set_photo')}</SectionTitle>
          <div className="flex gap-2 overflow-x-auto pb-1">
            {photos.map((m) => (
              <button key={m.id} onClick={() => setPhoto.mutate(m.id)} className="shrink-0" aria-label={t('animal.set_photo')} aria-pressed={a.profile_photo_url === (m.thumb_url ?? m.url)}>
                <img src={m.thumb_url ?? m.url ?? ''} alt="" className="size-20 rounded-xl object-cover" />
              </button>
            ))}
          </div>
        </>
      )}

      <SectionTitle action={<button onClick={() => openReport(`/animals/${a.id}/export`)} className="flex items-center gap-1 text-sm font-semibold text-leaf-700"><FileText className="size-4" />{t('animal.export')}</button>}>
        {t('animal.history')}
      </SectionTitle>
      <Card><Timeline animalId={a.id} /></Card>

      <SectionTitle>{t('model.section')}</SectionTitle>
      <div className="space-y-2">{modelRuns.data?.map((r: ModelRunOut) => <ModelRunCard key={r.id} run={r} canCorrect={user?.role === 'vet' && a.viewer_can_add_health} onChanged={() => void modelRuns.refetch()} />)}{modelRuns.data?.length === 0 && <Card><p className="text-sm text-muted">{t('model.empty')}</p></Card>}</div>
      <SectionTitle>{t('model.templates')} ({templates.data?.count ?? 0})</SectionTitle>
      <div className="space-y-2">{templates.data?.items.map((x) => <Card key={x.id} className="flex items-center gap-3"><img src={x.thumb_url} alt="" className="size-16 rounded-lg object-cover"/><div className="min-w-0 flex-1 text-xs"><p>{x.model_version} · {t('model.quality_score')}: {x.quality_score}</p>{fmtDateTime(x.created_at, lang)}</div><Button size="md" variant="ghost" onClick={() => removeTemplate.mutate(x.id)}>{t('common.delete')}</Button></Card>)}{templates.data?.count === 0 && <Card><p className="text-sm text-muted">{t('model.templates.empty')}</p></Card>}</div>

      <SectionTitle action={<Link to={`/insurance/new?animal=${a.id}`} className="text-sm font-semibold text-leaf-700"><ShieldCheck className="mr-1 inline size-4" />{t('ins.open_case')}</Link>}>
        {t('animal.insurance')}
      </SectionTitle>
      <Card className="space-y-3">
        <Policies animal={a} />
        {cases.data?.map((c) => (
          <Link key={c.id} to={`/insurance/${c.id}`} className="flex justify-between rounded-xl bg-paper px-3 py-2 text-sm">
            <span>{c.reference} · {t(`ins.type.${c.case_type}`)}</span><span className="font-semibold">{t(`ins.status.${c.status}`)}</span>
          </Link>
        ))}
      </Card>

      {a.status === 'active' && (
        <>
          <SectionTitle>{t('animal.details')}</SectionTitle>
          <Card><EditDetails animal={a} /></Card>
          <SectionTitle>{t('animal.bcs')}</SectionTitle>
          <Card><Bcs animal={a} /></Card>
          <SectionTitle>{t('animal.change_status')}</SectionTitle>
          <Card><StatusChange animal={a} /></Card>
        </>
      )}
    </div>
  )
}
