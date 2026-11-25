import { useMutation, useQuery } from '@tanstack/react-query'
import { Camera, Plus } from 'lucide-react'
import { useState } from 'react'
import { Link, useNavigate, useParams, useSearchParams } from 'react-router-dom'
import { api } from '../../api/client'
import type { Case, CaseDetail } from '../../api/types'
import { SectionTitle } from '../../components/Layout'
import { Button, Card, Empty, ErrorNotice, Field, Input, Notice, PageHeader, Select, Spinner } from '../../components/ui'
import { fmtDateTime } from '../../lib/format'
import { useI18n } from '../../i18n'
import { useAnimals } from './Animals'

export function InsuranceListPage() {
  const { t } = useI18n()
  const { data, isLoading, error } = useQuery({ queryKey: ['cases'], queryFn: () => api<Case[]>('/insurance/cases') })
  return (
    <div>
      <PageHeader title={t('ins.title')} back="/more" action={<Link to="/insurance/new"><Button size="md" icon={Plus}>{t('ins.open_case')}</Button></Link>} />
      {isLoading && <Spinner />}
      {error && <ErrorNotice error={error} />}
      {data?.length === 0 && <Empty>{t('ins.empty')}</Empty>}
      <div className="space-y-2">
        {data?.map((c) => (
          <Link key={c.id} to={`/insurance/${c.id}`} className="block rounded-2xl border border-line bg-white p-3">
            <div className="flex justify-between font-semibold"><span>{c.reference}</span><span className="text-sm">{t(`ins.status.${c.status}`)}</span></div>
            <div className="text-sm text-muted">{c.animal_label} · {t(`ins.type.${c.case_type}`)}</div>
          </Link>
        ))}
      </div>
    </div>
  )
}

export function NewCasePage() {
  const { t } = useI18n()
  const nav = useNavigate()
  const [params] = useSearchParams()
  const animals = useAnimals()
  const [form, setForm] = useState({ animal_id: params.get('animal') ?? '', case_type: 'enrolment', incident_date: '', description: '' })
  const m = useMutation({
    mutationFn: () => api<Case>('/insurance/cases', { method: 'POST', body: { ...form, incident_date: form.incident_date || null, description: form.description || null } }),
    onSuccess: (c) => nav(`/insurance/${c.id}`, { replace: true }),
  })
  return (
    <div className="space-y-4">
      <PageHeader title={t('ins.open_case')} back="/insurance" />
      <Field label={t('record.choose_animal')}>
        <Select value={form.animal_id} onChange={(e) => setForm({ ...form, animal_id: e.target.value })}>
          <option value="">—</option>
          {animals.data?.map((a) => <option key={a.id} value={a.id}>{a.name || a.local_id} ({a.local_id})</option>)}
        </Select>
      </Field>
      <Field label={t('ins.case_type')}>
        <Select value={form.case_type} onChange={(e) => setForm({ ...form, case_type: e.target.value })}>
          {['enrolment', 'death_claim', 'injury_claim', 'other'].map((c) => <option key={c} value={c}>{t(`ins.type.${c}`)}</option>)}
        </Select>
      </Field>
      {form.case_type !== 'enrolment' && <Field label={t('ins.incident_date')}><Input type="date" value={form.incident_date} onChange={(e) => setForm({ ...form, incident_date: e.target.value })} /></Field>}
      <Field label={t('ins.description')}>
        <textarea rows={3} value={form.description} onChange={(e) => setForm({ ...form, description: e.target.value })} className="block w-full rounded-xl border border-line bg-white p-3" />
      </Field>
      <Notice>{t('ins.review_note')}</Notice>
      {m.error && <ErrorNotice error={m.error} />}
      <Button className="w-full" onClick={() => m.mutate()} loading={m.isPending} disabled={!form.animal_id}>{t('common.submit')}</Button>
    </div>
  )
}

export function FarmerCasePage() {
  const { id = '' } = useParams()
  const { t, lang } = useI18n()
  const { data: c, isLoading, error } = useQuery({ queryKey: ['case', id], queryFn: () => api<CaseDetail>(`/insurance/cases/${id}`) })
  if (isLoading) return <Spinner />
  if (error || !c) return <ErrorNotice error={error} />
  const requested = [...c.actions].reverse().find((a) => a.kind === 'request_evidence')
  const decided = ['verified', 'not_verified', 'closed'].includes(c.status)
  return (
    <div className="space-y-3">
      <PageHeader title={t('ins.ref', { ref: c.reference })} back="/insurance" />
      <Card>
        <div className="flex justify-between"><span className="font-semibold">{c.animal_label}</span><span className="font-bold">{t(`ins.status.${c.status}`)}</span></div>
        <div className="text-sm text-muted">{t(`ins.type.${c.case_type}`)} · {fmtDateTime(c.created_at, lang)}</div>
      </Card>
      {c.status === 'evidence_requested' && requested && (
        <Notice tone="warn">
          <b>{t('ins.requested')}:</b> {requested.requested_roles?.map((r) => t(`role.${r}`)).join(', ')} {requested.note && `— ${requested.note}`}
        </Notice>
      )}
      {c.checklist.missing_roles.length > 0 && !decided && (
        <Notice>{t('ins.missing')}: {c.checklist.missing_roles.map((r) => t(`role.${r}`)).join(', ')}</Notice>
      )}
      {!decided && (
        <Link to={`/record?animal=${c.animal_id}&purpose=insurance&case=${c.id}`}><Button icon={Camera} className="w-full">{t('ins.add_evidence')}</Button></Link>
      )}
      <SectionTitle>{t('ins.evidence')}</SectionTitle>
      <div className="grid grid-cols-3 gap-2">
        {c.evidence.map((e) => (
          <figure key={e.id}>
            {e.media.kind === 'video'
              ? <video src={e.media.preview_url ?? e.media.url ?? undefined} poster={e.media.thumb_url ?? undefined} className="aspect-square w-full rounded-xl bg-ink object-cover" />
              : <img src={e.media.thumb_url ?? e.media.url ?? undefined} alt="" className="aspect-square w-full rounded-xl object-cover" />}
            <figcaption className="text-xs text-muted">{t(`role.${e.role}`)}</figcaption>
          </figure>
        ))}
      </div>
      <SectionTitle>{t('ins.history')}</SectionTitle>
      <Card className="space-y-2 text-sm">
        {c.actions.length === 0 && <p className="text-muted">—</p>}
        {c.actions.map((a) => (
          <div key={a.id}>
            <b>{a.kind === 'decision' ? t(`staff.decision.${a.decision}`) : a.kind === 'request_evidence' ? t('ins.requested') : t('ins.note')}</b>
            {a.note && ` — ${a.note}`}<div className="text-xs text-muted">{fmtDateTime(a.created_at, lang)}</div>
          </div>
        ))}
      </Card>
      <p className="text-xs text-muted">{t('ins.review_note')}</p>
    </div>
  )
}
