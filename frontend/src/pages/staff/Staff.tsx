import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import clsx from 'clsx'
import { CheckCircle2, FileDown, Flag as FlagIcon, ShieldAlert } from 'lucide-react'
import { useState } from 'react'
import { Link, useParams } from 'react-router-dom'
import { api, openReport } from '../../api/client'
import type { Animal, Case, CaseDetail, Flag, Job, Media, Observation, Recording, VetRecordInput } from '../../api/types'
import { SectionTitle } from '../../components/Layout'
import { Button, Card, DemoTag, Empty, ErrorNotice, Field, Input, Notice, PageHeader, RiskBadge, Select, Spinner, TriageBadge } from '../../components/ui'
import { useAuth } from '../../lib/auth'
import { fmtDate, fmtDateTime } from '../../lib/format'
import { useI18n } from '../../i18n'
import { EnvironmentView } from '../farmer/EnvironmentPage'
import { Timeline } from '../farmer/AnimalDetail'

interface Overview {
  role: string; organisation: string | null; farms: number; animals: number; sections: string[]
  health_attention?: { assessment_id: string; level: 'contact_vet' | 'urgent'; created_at: string; rules: string[]; animal_id: string; animal_label: string; farm_name: string; village: string | null }[]
  heat_alerts?: { farm_id: string; farm_name: string; species_group: string; peak_thi: number; peak_level: 'high' | 'severe'; created_at: string; is_demo: boolean }[]
  cases_by_status?: Record<string, number>; open_flags?: number; pending_cases?: number
  recent_recordings?: { id: string; status: string; purpose: string; created_at: string; animal_id: string }[]
}

function Stat({ label, value, to }: { label: string; value: number | undefined; to?: string }) {
  const body = <Card><div className="text-3xl font-extrabold">{value ?? '—'}</div><div className="text-sm text-muted">{label}</div></Card>
  return to ? <Link to={to}>{body}</Link> : body
}

export function StaffDashboard() {
  const { t, lang } = useI18n()
  const { data, isLoading, error } = useQuery({ queryKey: ['overview'], queryFn: () => api<Overview>('/institution/overview') })
  if (isLoading) return <Spinner />
  if (error || !data) return <ErrorNotice error={error} />
  return (
    <div>
      <PageHeader title={`${t('staff.dashboard')}${data.organisation ? ` · ${data.organisation}` : ''}`} />
      {data.farms === 0 && <Notice tone="warn" className="mb-4">{t('staff.no_access')}</Notice>}
      <div className="grid grid-cols-2 gap-3 md:grid-cols-4">
        <Stat label={t('staff.farms_count')} value={data.farms} to="/staff/farms" />
        <Stat label={t('staff.animals_count')} value={data.animals} />
        {data.sections.includes('insurance') && <Stat label={t('staff.pending_cases')} value={data.pending_cases} to="/staff/cases" />}
        {data.sections.includes('insurance') && <Stat label={t('staff.open_flags')} value={data.open_flags} to="/staff/flags" />}
      </div>
      {data.health_attention && (
        <>
          <SectionTitle>{t('staff.health_queue')}</SectionTitle>
          <Card className="divide-y divide-line p-0">
            {data.health_attention.length === 0 && <p className="p-4 text-sm text-muted">—</p>}
            {data.health_attention.map((h) => (
              <Link key={h.assessment_id} to={`/staff/animals/${h.animal_id}`} className="flex flex-wrap items-center gap-2 p-3 hover:bg-paper">
                <TriageBadge level={h.level} /><b>{h.animal_label}</b><span className="text-sm text-muted">{h.farm_name}{h.village ? `, ${h.village}` : ''}</span>
                <span className="flex-1 text-sm">{h.rules.map((r) => t(r)).join(' ')}</span><span className="text-xs text-muted">{fmtDateTime(h.created_at, lang)}</span>
              </Link>
            ))}
          </Card>
        </>
      )}
      {data.heat_alerts && (
        <>
          <SectionTitle>{t('staff.heat_queue')}</SectionTitle>
          <Card className="divide-y divide-line p-0">
            {data.heat_alerts.length === 0 && <p className="p-4 text-sm text-muted">—</p>}
            {data.heat_alerts.map((h, i) => (
              <Link key={i} to={`/staff/farms/${h.farm_id}`} className="flex items-center gap-2 p-3 hover:bg-paper">
                <RiskBadge level={h.peak_level} /><b>{h.farm_name}</b><span className="text-sm">{t(`heat.group.${h.species_group}`)} · THI {h.peak_thi}</span>
                {h.is_demo && <DemoTag />}<span className="ml-auto text-xs text-muted">{fmtDateTime(h.created_at, lang)}</span>
              </Link>
            ))}
          </Card>
        </>
      )}
      {data.recent_recordings && (
        <>
          <SectionTitle>{t('staff.recent_recordings')}</SectionTitle>
          <Card className="divide-y divide-line p-0">
            {data.recent_recordings.map((r) => (
              <Link key={r.id} to={`/staff/animals/${r.animal_id}`} className="flex justify-between p-3 text-sm hover:bg-paper">
                <span>{t(`record.purpose.${r.purpose}`)}</span><span>{t(`status.${r.status}`)}</span><span className="text-muted">{fmtDateTime(r.created_at, lang)}</span>
              </Link>
            ))}
          </Card>
        </>
      )}
    </div>
  )
}

export function StaffCases() {
  const { t, lang } = useI18n()
  const [status, setStatus] = useState('')
  const { data, isLoading } = useQuery({ queryKey: ['cases', status], queryFn: () => api<Case[]>(`/insurance/cases${status ? `?status=${status}` : ''}`) })
  return (
    <div>
      <PageHeader title={t('staff.cases')} action={
        <Select value={status} onChange={(e) => setStatus(e.target.value)} className="w-48 min-h-10">
          <option value="">All</option>{['open', 'evidence_requested', 'under_review', 'verified', 'not_verified', 'closed'].map((s) => <option key={s} value={s}>{t(`ins.status.${s}`)}</option>)}
        </Select>} />
      {isLoading && <Spinner />}
      {data?.length === 0 && <Empty>{t('ins.empty')}</Empty>}
      <div className="overflow-x-auto rounded-2xl border border-line bg-white">
        <table className="w-full text-sm">
          <thead className="bg-paper text-left"><tr>{['Ref', 'Animal', 'Farm', 'Type', 'Status', 'Flags', 'Updated'].map((h) => <th key={h} className="p-3">{h}</th>)}</tr></thead>
          <tbody>{data?.map((c) => (
            <tr key={c.id} className="border-t border-line hover:bg-paper">
              <td className="p-3 font-semibold"><Link to={`/staff/cases/${c.id}`} className="text-leaf-700 underline">{c.reference}</Link></td>
              <td className="p-3">{c.animal_label}</td><td className="p-3">{c.farm_name}</td><td className="p-3">{t(`ins.type.${c.case_type}`)}</td>
              <td className="p-3">{t(`ins.status.${c.status}`)}</td>
              <td className="p-3">{c.open_flags > 0 ? <span className="font-bold text-clay-700">{c.open_flags}</span> : 0}</td>
              <td className="p-3 text-muted">{fmtDateTime(c.updated_at, lang)}</td>
            </tr>))}
          </tbody>
        </table>
      </div>
    </div>
  )
}

const SEV = { high: 'border-clay-600 bg-clay-100', warning: 'border-turmeric-500 bg-turmeric-100', info: 'border-sky-700/30 bg-sky-100' }

function FlagCard({ f, onDone }: { f: Flag; onDone: () => void }) {
  const { t, lang } = useI18n()
  const [note, setNote] = useState('')
  const m = useMutation({ mutationFn: (status: string) => api(`/evidence-flags/${f.id}`, { method: 'PATCH', body: { status, note } }), onSuccess: onDone })
  return (
    <div className={clsx('rounded-xl border-l-4 p-3 text-sm', SEV[f.severity])}>
      <div className="flex flex-wrap items-center gap-2 font-bold"><FlagIcon className="size-4" />{t(`flag.${f.flag_type}`)}<span className="text-xs font-normal uppercase">{f.severity}</span>
        <span className="ml-auto text-xs font-normal">{f.status} · {fmtDateTime(f.created_at, lang)}</span></div>
      <p className="mt-1">{f.explanation}</p>
      {f.details.distance != null && <p className="text-xs text-muted">pHash distance {f.details.distance}/64 (≤ {f.details.threshold})</p>}
      {f.details.other_record === 'outside_your_access' && <p className="text-xs text-muted">Matching record belongs to a farm outside your access; a platform administrator can follow up.</p>}
      {f.resolution_note && <p className="mt-1 text-xs"><b>Note:</b> {f.resolution_note}</p>}
      {f.status === 'open' && (
        <div className="mt-2 grid grid-cols-1 gap-2 sm:grid-cols-3">
          <Input value={note} onChange={(e) => setNote(e.target.value)} placeholder={t('staff.flag_note')} className="min-h-10 text-sm sm:col-span-3" />
          <Button size="md" variant="secondary" disabled={note.length < 3} onClick={() => m.mutate('acknowledged')}>{t('staff.flag_ack')}</Button>
          <Button size="md" variant="secondary" disabled={note.length < 3} onClick={() => m.mutate('dismissed')}>{t('staff.flag_dismiss')}</Button>
          <Button size="md" variant="secondary" disabled={note.length < 3} onClick={() => m.mutate('confirmed')}>{t('staff.flag_confirm')}</Button>
        </div>
      )}
    </div>
  )
}

function MediaTile({ m, label, selected, onClick }: { m: Media; label?: string; selected?: boolean; onClick?: () => void }) {
  const { t, lang } = useI18n()
  return (
    <button onClick={onClick} className={clsx('block w-full overflow-hidden rounded-xl border-2 text-left', selected ? 'border-turmeric-500' : 'border-transparent')}>
      {m.kind === 'video' ? <video src={m.preview_url ?? m.url ?? undefined} poster={m.thumb_url ?? undefined} controls className="aspect-video w-full bg-ink" />
        : <img src={m.url ?? undefined} alt="" className="aspect-square w-full bg-paper object-contain" />}
      <div className="p-1 text-[11px] leading-tight text-muted">
        {label ?? (m.evidence_role ? t(`role.${m.evidence_role}`) : m.kind)} · {m.capture_source} · {fmtDateTime(m.client_captured_at ?? m.created_at, lang)}
        <div className="truncate font-mono">sha256 {m.sha256?.slice(0, 16)}…</div>
      </div>
    </button>
  )
}

export function StaffCaseReview() {
  const { id = '' } = useParams()
  const { t, lang } = useI18n()
  const { user } = useAuth()
  const qc = useQueryClient()
  const { data: c, isLoading, error } = useQuery({ queryKey: ['case', id], queryFn: () => api<CaseDetail>(`/insurance/cases/${id}`) })
  const [compare, setCompare] = useState<string[]>([])
  const [mode, setMode] = useState<'request_evidence' | 'decision' | 'comment'>('request_evidence')
  const [note, setNote] = useState('')
  const [decision, setDecision] = useState('verified')
  const [roles, setRoles] = useState<string[]>([])
  const act = useMutation({
    mutationFn: () => api(`/insurance/cases/${id}/actions`, { method: 'POST', body: { kind: mode, note: note || null, decision: mode === 'decision' ? decision : null, requested_roles: mode === 'request_evidence' ? roles : null } }),
    onSuccess: () => { setNote(''); setRoles([]); qc.invalidateQueries({ queryKey: ['case', id] }) },
  })
  const reopen = useMutation({
    mutationFn: () => api(`/insurance/cases/${id}/actions`, { method: 'POST', body: { kind: 'status_change', status: 'under_review', note } }),
    onSuccess: () => { setNote(''); qc.invalidateQueries({ queryKey: ['case', id] }) },
  })
  if (isLoading) return <Spinner />
  if (error || !c) return <ErrorNotice error={error} />
  const allMedia = [...c.evidence.map((e) => e.media), ...c.registration_media.filter((m) => !c.evidence.some((e) => e.media.id === m.id))]
  const toggle = (mid: string) => setCompare((x) => (x.includes(mid) ? x.filter((y) => y !== mid) : [...x.slice(-1), mid]))
  const comparing = allMedia.filter((m) => compare.includes(m.id))
  const decided = ['verified', 'not_verified', 'closed'].includes(c.status)
  const canAct = user?.role === 'insurer' || user?.role === 'platform_admin'
  return (
    <div>
      <PageHeader title={`${c.reference} · ${t(`ins.type.${c.case_type}`)}`} back="/staff/cases"
        action={<Button size="md" variant="secondary" icon={FileDown} onClick={() => openReport(`/insurance/cases/${c.id}/report`)}>{t('staff.export')}</Button>} />
      <div className="grid gap-4 lg:grid-cols-3">
        <div className="space-y-4 lg:col-span-2">
          <Card>
            <div className="flex flex-wrap gap-x-6 gap-y-1 text-sm">
              <span><b>Status:</b> {t(`ins.status.${c.status}`)}</span>
              <span><b>Animal:</b> <Link className="text-leaf-700 underline" to={`/staff/animals/${c.animal_id}`}>{c.animal_label}</Link> ({t(`animal.${c.animal.species}`)}, {c.animal.breed ?? '—'})</span>
              <span><b>Farm:</b> {c.farm_name}</span>
              <span><b>Incident:</b> {fmtDate(c.incident_date, lang)}</span>
              <span><b>Opened:</b> {fmtDateTime(c.created_at, lang)}</span>
            </div>
            {c.description && <p className="mt-2 text-sm">{c.description}</p>}
            <div className="mt-2 text-sm">
              {c.animal.identifiers.map((i) => <div key={i.id}>{i.kind}: <b className="font-mono">{i.value}</b> — <span className={i.verification_status === 'verified' ? 'text-leaf-700' : 'text-turmeric-700'}>{t(`animal.${i.verification_status}`)}</span> ({i.source})</div>)}
              {c.policy && <div>Policy: {c.policy.insurer_name} {c.policy.policy_number}</div>}
            </div>
          </Card>
          <Card>
            <h2 className="mb-2 font-bold">{t('staff.compare')}</h2>
            {comparing.length < 2 && <p className="text-sm text-muted">Select two items below to compare side by side.</p>}
            <div className="grid grid-cols-2 gap-2">{comparing.map((m) => <MediaTile key={m.id} m={m} />)}</div>
          </Card>
          <section>
            <h2 className="mb-2 font-bold">{t('staff.case_evidence')} ({c.evidence.length})</h2>
            <div className="grid grid-cols-2 gap-2 md:grid-cols-4">
              {c.evidence.map((e) => <MediaTile key={e.id} m={e.media} label={t(`role.${e.role}`)} selected={compare.includes(e.media.id)} onClick={() => toggle(e.media.id)} />)}
            </div>
            <h2 className="mb-2 mt-4 font-bold">{t('staff.registered_media')}</h2>
            <div className="grid grid-cols-3 gap-2 md:grid-cols-6">
              {c.registration_media.map((m) => <MediaTile key={m.id} m={m} selected={compare.includes(m.id)} onClick={() => toggle(m.id)} />)}
            </div>
          </section>
          <section>
            <h2 className="mb-2 font-bold">Timeline</h2>
            <Card className="max-h-96 overflow-y-auto text-sm">
              {c.timeline.map((e) => <div key={e.id} className="border-b border-line py-1 last:border-0">{fmtDateTime(e.occurred_at, lang)} — {t(`timeline.${e.event_type}`)} {e.summary.reference ?? ''} {e.summary.status ? t(`status.${e.summary.status}`) : ''}</div>)}
            </Card>
          </section>
        </div>
        <div className="space-y-4">
          <Card>
            <h2 className="mb-1 font-bold">{t('ins.missing')}</h2>
            {c.checklist.missing_roles.length === 0 ? <p className="flex items-center gap-1 text-sm text-leaf-700"><CheckCircle2 className="size-4" /> none</p>
              : <ul className="list-disc pl-5 text-sm">{c.checklist.missing_roles.map((r) => <li key={r}>{t(`role.${r}`)}</li>)}</ul>}
            {c.checklist.consistency_notes.map((n) => <Notice key={n} tone="warn" className="mt-2">{t(`staff.consistency.${n}`)}</Notice>)}
          </Card>
          <div>
            <h2 className="mb-2 flex items-center gap-2 font-bold"><ShieldAlert className="size-5" />{t('staff.flags')} ({c.flags.length})</h2>
            <Notice className="mb-2">{t('staff.flag_disclaimer')}</Notice>
            <div className="space-y-2">{c.flags.map((f) => <FlagCard key={f.id} f={f} onDone={() => qc.invalidateQueries({ queryKey: ['case', id] })} />)}</div>
          </div>
          {canAct && (
            <Card className="space-y-3">
              {decided ? (
                <>
                  <p className="text-sm">Decision: <b>{c.decision ? t(`staff.decision.${c.decision}`) : t(`ins.status.${c.status}`)}</b> · {fmtDateTime(c.decided_at, lang)}</p>
                  <Field label={t('staff.reason')}><Input value={note} onChange={(e) => setNote(e.target.value)} /></Field>
                  <Button size="md" variant="secondary" disabled={!note} onClick={() => reopen.mutate()} loading={reopen.isPending}>Reopen for review</Button>
                </>
              ) : (
                <>
                  <div className="grid grid-cols-3 gap-1">
                    {(['request_evidence', 'decision', 'comment'] as const).map((k) => (
                      <button key={k} onClick={() => setMode(k)} className={clsx('rounded-lg px-2 py-2 text-xs font-semibold', mode === k ? 'bg-leaf-600 text-white' : 'bg-paper')}>
                        {t(k === 'request_evidence' ? 'staff.request_evidence' : k === 'decision' ? 'staff.decide' : 'staff.comment')}
                      </button>
                    ))}
                  </div>
                  {mode === 'request_evidence' && (
                    <div className="flex flex-wrap gap-1">
                      {['ear_tag_photo', 'registration_photo', 'muzzle_photo', 'coat_photo', 'incident_photo', 'video'].map((r) => (
                        <button key={r} onClick={() => setRoles((x) => (x.includes(r) ? x.filter((y) => y !== r) : [...x, r]))}
                          className={clsx('rounded-full border px-2 py-1 text-xs', roles.includes(r) ? 'border-leaf-600 bg-leaf-50' : 'border-line')}>{t(`role.${r}`)}</button>
                      ))}
                    </div>
                  )}
                  {mode === 'decision' && (
                    <Select value={decision} onChange={(e) => setDecision(e.target.value)}>
                      {['verified', 'not_verified', 'needs_more_information'].map((d) => <option key={d} value={d}>{t(`staff.decision.${d}`)}</option>)}
                    </Select>
                  )}
                  <textarea value={note} onChange={(e) => setNote(e.target.value)} rows={3} placeholder={mode === 'decision' ? t('staff.reason') : t('ins.note')} className="block w-full rounded-xl border border-line p-2 text-sm" />
                  {act.error && <ErrorNotice error={act.error} />}
                  <Button className="w-full" onClick={() => act.mutate()} loading={act.isPending}
                    disabled={(mode === 'decision' && !note) || (mode === 'request_evidence' && !roles.length && !note) || (mode === 'comment' && !note)}>
                    {t('common.submit')}
                  </Button>
                </>
              )}
            </Card>
          )}
          <Card>
            <h2 className="mb-2 font-bold">{t('ins.history')}</h2>
            <div className="space-y-2 text-sm">
              {c.actions.map((a) => (
                <div key={a.id} className="border-b border-line pb-2 last:border-0">
                  <b>{a.kind}</b>{a.decision && ` → ${t(`staff.decision.${a.decision}`)}`} · {a.actor_name} ({a.actor_role})
                  {a.requested_roles?.length ? <div className="text-xs">{a.requested_roles.map((r) => t(`role.${r}`)).join(', ')}</div> : null}
                  {a.note && <div>{a.note}</div>}<div className="text-xs text-muted">{fmtDateTime(a.created_at, lang)}</div>
                </div>
              ))}
            </div>
          </Card>
        </div>
      </div>
    </div>
  )
}

export function StaffFlags() {
  const { t } = useI18n()
  const qc = useQueryClient()
  const { data, isLoading } = useQuery({ queryKey: ['flags'], queryFn: () => api<Flag[]>('/evidence-flags') })
  return (
    <div>
      <PageHeader title={t('staff.flags')} />
      <Notice className="mb-3">{t('staff.flag_disclaimer')}</Notice>
      {isLoading && <Spinner />}
      {data?.length === 0 && <Empty>—</Empty>}
      <div className="space-y-2">{data?.map((f) => (
        <div key={f.id}>
          {f.case_id && <Link to={`/staff/cases/${f.case_id}`} className="text-xs text-leaf-700 underline">case →</Link>}
          {f.animal_id && <Link to={`/staff/animals/${f.animal_id}`} className="ml-2 text-xs text-leaf-700 underline">animal →</Link>}
          <FlagCard f={f} onDone={() => qc.invalidateQueries({ queryKey: ['flags'] })} />
        </div>
      ))}</div>
    </div>
  )
}

export function StaffFarms() {
  const { t } = useI18n()
  const { data, isLoading } = useQuery({ queryKey: ['inst-farms'], queryFn: () => api<{ id: string; name: string; village: string | null; district: string | null; animals: number; is_demo: boolean }[]>('/institution/farms') })
  return (
    <div>
      <PageHeader title={t('staff.farms')} />
      {isLoading && <Spinner />}
      {data?.length === 0 && <Empty>{t('staff.no_access')}</Empty>}
      <div className="grid gap-2 md:grid-cols-2">
        {data?.map((f) => (
          <Link key={f.id} to={`/staff/farms/${f.id}`} className="rounded-2xl border border-line bg-white p-4 hover:bg-paper">
            <div className="flex items-center gap-2 font-bold">{f.name}{f.is_demo && <DemoTag />}</div>
            <div className="text-sm text-muted">{[f.village, f.district].filter(Boolean).join(', ')} · {t('farm.animals', { n: f.animals })}</div>
          </Link>
        ))}
      </div>
    </div>
  )
}

export function StaffFarm() {
  const { id = '' } = useParams()
  const { t } = useI18n()
  const { user } = useAuth()
  const { data, isLoading, error } = useQuery({ queryKey: ['farm-animals', id], queryFn: () => api<Animal[]>(`/farms/${id}/animals`) })
  if (isLoading) return <Spinner />
  if (error) return <ErrorNotice error={error} />
  return (
    <div>
      <PageHeader title={t('staff.farms')} back="/staff/farms" />
      <div className="grid gap-2 md:grid-cols-2">
        {data?.map((a) => (
          <Link key={a.id} to={`/staff/animals/${a.id}`} className="flex items-center justify-between rounded-2xl border border-line bg-white p-3 hover:bg-paper">
            <span><b>{a.name || a.local_id}</b> <span className="text-sm text-muted">{a.local_id} · {t(`animal.${a.species}`)} · {a.breed}</span></span>
            {a.latest_triage_level && <TriageBadge level={a.latest_triage_level} />}
          </Link>
        ))}
      </div>
      {user?.role !== 'insurer' && (<><SectionTitle>{t('heat.title')}</SectionTitle><EnvironmentView farmId={id} canRefresh={user?.role !== 'platform_admin'} /></>)}
    </div>
  )
}

function VetRecordForm({ animalId }: { animalId: string }) {
  const { t } = useI18n()
  const qc = useQueryClient()
  const [v, setV] = useState<VetRecordInput>({ visit_date: new Date().toISOString().slice(0, 10), vet_name: '', findings: '', treatment: '' })
  const m = useMutation({
    mutationFn: () => api(`/animals/${animalId}/vet-records`, { method: 'POST', body: v }),
    onSuccess: () => { setV({ ...v, findings: '', treatment: '' }); qc.invalidateQueries({ queryKey: ['timeline', animalId] }) },
  })
  return (
    <div className="space-y-2">
      <Input type="date" value={v.visit_date} onChange={(e) => setV({ ...v, visit_date: e.target.value })} />
      <Input placeholder="Vet name" value={v.vet_name ?? ''} onChange={(e) => setV({ ...v, vet_name: e.target.value })} />
      <textarea placeholder="Findings (written by the vet)" value={v.findings ?? ''} onChange={(e) => setV({ ...v, findings: e.target.value })} className="block w-full rounded-xl border border-line p-2 text-sm" rows={2} />
      <textarea placeholder="Treatment" value={v.treatment ?? ''} onChange={(e) => setV({ ...v, treatment: e.target.value })} className="block w-full rounded-xl border border-line p-2 text-sm" rows={2} />
      {m.error && <ErrorNotice error={m.error} />}
      {m.isSuccess && <Notice tone="ok">{t('common.done')}</Notice>}
      <Button size="md" onClick={() => m.mutate()} loading={m.isPending} disabled={!v.findings}>{t('common.save')}</Button>
    </div>
  )
}

export function StaffAnimal() {
  const { id = '' } = useParams()
  const { t, lang } = useI18n()
  const { user } = useAuth()
  const qc = useQueryClient()
  const { data: a, isLoading, error } = useQuery({ queryKey: ['animal', id], queryFn: () => api<Animal>(`/animals/${id}`) })
  const isVet = user?.role === 'vet'
  const seesHealth = user?.role !== 'insurer'
  const obs = useQuery({ queryKey: ['obs', id], queryFn: () => api<Observation[]>(`/animals/${id}/observations`), enabled: seesHealth, retry: false })
  const recs = useQuery({ queryKey: ['recordings', id], queryFn: () => api<Recording[]>(`/recordings?animal_id=${id}&limit=20`), retry: false })
  const verify = useMutation({
    mutationFn: ({ iid, ok }: { iid: string; ok: boolean }) => api(`/animals/${id}/identifiers/${iid}/verify?verified=${ok}`, { method: 'POST' }),
    onSuccess: () => qc.invalidateQueries({ queryKey: ['animal', id] }),
  })
  if (isLoading) return <Spinner />
  if (error || !a) return <ErrorNotice error={error} />
  return (
    <div>
      <PageHeader title={`${a.name || a.local_id} (${a.local_id})`} back={`/staff/farms/${a.farm_id}`} />
      <p className="-mt-3 mb-3 text-sm text-muted">{t(`animal.${a.species}`)} · {a.breed} · {t(`animal.${a.sex}`)} · {t(`animal.status.${a.status}`)} · {t('staff.view_only')}</p>
      <div className="grid gap-4 lg:grid-cols-2">
        <Card>
          <h2 className="mb-2 font-bold">{t('animal.identifiers')}</h2>
          {a.identifiers.map((i) => (
            <div key={i.id} className="flex flex-wrap items-center gap-2 border-b border-line py-2 text-sm last:border-0">
              <span className="flex-1">{i.kind}: <b className="font-mono">{i.value}</b> ({i.source})</span>
              <span>{t(`animal.${i.verification_status}`)}</span>
              {isVet && i.verification_status === 'unverified' && (
                <>
                  <Button size="md" variant="secondary" onClick={() => verify.mutate({ iid: i.id, ok: true })}>Tag checked ✓</Button>
                  <Button size="md" variant="ghost" onClick={() => verify.mutate({ iid: i.id, ok: false })}>Mismatch</Button>
                </>
              )}
            </div>
          ))}
          {isVet && <p className="mt-2 text-xs text-muted">Verification records that you physically read the tag on the animal; it is not a government-database check.</p>}
        </Card>
        {seesHealth && (
          <Card>
            <h2 className="mb-2 flex items-center justify-between font-bold">{t('animal.history')}
              <button onClick={() => openReport(`/animals/${a.id}/export`)} className="text-sm font-semibold text-leaf-700">{t('animal.export')}</button></h2>
            <div className="max-h-80 overflow-y-auto"><Timeline animalId={a.id} /></div>
          </Card>
        )}
        {seesHealth && obs.data && (
          <Card>
            <h2 className="mb-2 font-bold">{t('triage.title')}</h2>
            {obs.data.length === 0 && <p className="text-sm text-muted">—</p>}
            {obs.data.map((o) => (
              <div key={o.id} className="border-b border-line py-2 text-sm last:border-0">
                <div className="flex items-center gap-2">{o.triage && <TriageBadge level={o.triage.level} />}<span className="text-xs text-muted">{fmtDateTime(o.observed_at, lang)}</span></div>
                <div>{o.triage && Object.entries(o.triage.inputs_used).map(([k, v]) => `${t(`obs.${k}`)}: ${k === 'temperature_c' ? `${v}°C` : t(`obs.${k}.${v}`)}`).join(' · ')}</div>
                {o.notes && <div className="text-muted">“{o.notes}”</div>}
              </div>
            ))}
          </Card>
        )}
        {isVet && <Card><h2 className="mb-2 font-bold">Add veterinary record</h2><VetRecordForm animalId={a.id} /></Card>}
        {recs.data && (
          <Card className="lg:col-span-2">
            <h2 className="mb-2 font-bold">{t('home.recent')}</h2>
            <div className="grid grid-cols-2 gap-2 md:grid-cols-4">
              {recs.data.flatMap((r) => r.media.map((m) => <MediaTile key={m.id} m={m} label={`${t(`record.purpose.${r.purpose}`)} · ${t(`status.${r.status}`)}`} />))}
            </div>
          </Card>
        )}
      </div>
    </div>
  )
}

export function StaffAudit() {
  const { t, lang } = useI18n()
  const { user } = useAuth()
  const { data, isLoading } = useQuery({ queryKey: ['audit'], queryFn: () => api<{ seq: number; occurred_at: string; actor: string | null; actor_role: string | null; action: string; entity_type: string; entity_id: string | null; details: Record<string, unknown>; hash: string }[]>('/admin/audit') })
  const verify = useMutation({ mutationFn: () => api<{ valid: boolean; checked: number; broken_at_seq?: number; reason?: string }>('/admin/audit/verify') })
  return (
    <div>
      <PageHeader title={t('staff.audit')} action={user?.role === 'platform_admin' && <Button size="md" variant="secondary" onClick={() => verify.mutate()} loading={verify.isPending}>{t('staff.verify_chain')}</Button>} />
      {verify.data && (verify.data.valid ? <Notice tone="ok" className="mb-3">{t('staff.chain_ok', { n: verify.data.checked })}</Notice>
        : <Notice tone="danger" className="mb-3">{t('staff.chain_broken', { seq: verify.data.broken_at_seq, reason: verify.data.reason })}</Notice>)}
      {isLoading && <Spinner />}
      <div className="overflow-x-auto rounded-2xl border border-line bg-white">
        <table className="w-full text-xs">
          <thead className="bg-paper text-left"><tr>{['#', 'Time', 'Actor', 'Action', 'Entity', 'Details', 'Hash'].map((h) => <th key={h} className="p-2">{h}</th>)}</tr></thead>
          <tbody>{data?.map((e) => (
            <tr key={e.seq} className="border-t border-line align-top">
              <td className="p-2">{e.seq}</td><td className="p-2 whitespace-nowrap">{fmtDateTime(e.occurred_at, lang)}</td>
              <td className="p-2">{e.actor ?? '—'} <span className="text-muted">{e.actor_role}</span></td><td className="p-2 font-semibold">{e.action}</td>
              <td className="p-2">{e.entity_type} <span className="font-mono text-muted">{e.entity_id?.slice(0, 8)}</span></td>
              <td className="max-w-xs truncate p-2 font-mono text-muted" title={JSON.stringify(e.details)}>{JSON.stringify(e.details)}</td>
              <td className="p-2 font-mono text-muted">{e.hash.slice(0, 10)}…</td>
            </tr>))}</tbody>
        </table>
      </div>
    </div>
  )
}

export function StaffJobs() {
  const { t, lang } = useI18n()
  const qc = useQueryClient()
  const { data, isLoading } = useQuery({ queryKey: ['jobs'], queryFn: () => api<Job[]>('/admin/jobs'), refetchInterval: 5000 })
  const requeue = useMutation({ mutationFn: (jid: string) => api(`/admin/jobs/${jid}/requeue`, { method: 'POST' }), onSuccess: () => qc.invalidateQueries({ queryKey: ['jobs'] }) })
  return (
    <div>
      <PageHeader title={t('staff.jobs')} />
      {isLoading && <Spinner />}
      {data?.length === 0 && <Empty icon={CheckCircle2}>No failed, retrying or pending jobs.</Empty>}
      <div className="space-y-2">{data?.map((j) => (
        <Card key={j.id} className="text-sm">
          <div className="flex flex-wrap items-center gap-3"><b>{j.status}</b><span>attempts {j.attempts}/{j.max_attempts}</span>
            <span className="text-muted">{fmtDateTime(j.enqueued_at, lang)}</span>
            {(j.status === 'failed' || j.status === 'queued') && <Button size="md" variant="secondary" className="ml-auto" onClick={() => requeue.mutate(j.id)}>{t('staff.requeue')}</Button>}
          </div>
          {j.last_error && <pre className="mt-2 max-h-40 overflow-auto whitespace-pre-wrap rounded bg-paper p-2 text-xs">{j.last_error}</pre>}
        </Card>
      ))}</div>
    </div>
  )
}
