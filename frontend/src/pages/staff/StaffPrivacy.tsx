import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import clsx from 'clsx'
import { CheckCircle2, Lock, ShieldOff } from 'lucide-react'
import { useState } from 'react'
import { api } from '../../api/client'
import type { LegalHold, LegalHoldScope, PrivacyRequestAdmin, PrivacyStatus } from '../../api/types'
import { SectionTitle } from '../../components/Layout'
import { Button, Card, Empty, ErrorNotice, Field, Input, Notice, PageHeader, Select, Spinner } from '../../components/ui'
import { useI18n } from '../../i18n'
import { fmtDate, fmtDateTime } from '../../lib/format'
import { StaffPager } from './StaffPager'

const STATUSES: PrivacyStatus[] = ['received', 'in_progress', 'waiting_for_requester', 'on_hold', 'completed', 'rejected']
const SCOPES: LegalHoldScope[] = ['user', 'farm', 'animal', 'insurance_case']

function RequestCard({ r }: { r: PrivacyRequestAdmin }) {
  const { t, lang } = useI18n()
  const qc = useQueryClient()
  const [status, setStatus] = useState<PrivacyStatus>(r.status)
  const [note, setNote] = useState(r.response_note ?? '')
  const [confirmText, setConfirmText] = useState('')
  const refresh = () => qc.invalidateQueries({ queryKey: ['admin-privacy'] })
  const save = useMutation({
    mutationFn: () => api(`/admin/privacy/requests/${r.id}`, { method: 'PATCH', body: { status, response_note: note } }),
    onSuccess: refresh,
  })
  const erase = useMutation({
    mutationFn: () => api(`/admin/privacy/requests/${r.id}/erase`, { method: 'POST', body: { confirm: 'ERASE' } }),
    onSuccess: () => { setConfirmText(''); void refresh() },
  })
  const closed = r.status === 'completed' || r.status === 'rejected'
  return (
    <div data-testid={`privacy-request-${r.id}`}>
    <Card className="space-y-2 text-sm">
      <div className="flex flex-wrap items-center gap-3">
        <b>{t(`privacy.kind.${r.kind}`)}</b>
        <span>{t(`privacy.status.${r.status}`)}</span>
        {r.overdue && <span className="rounded bg-red-100 px-2 py-0.5 text-xs font-semibold text-red-800">{t('staff.privacy.overdue')}</span>}
        {r.active_holds > 0 && <span className="inline-flex items-center gap-1 rounded bg-amber-100 px-2 py-0.5 text-xs text-amber-900"><Lock className="size-3" aria-hidden />{t('staff.privacy.holds', { n: r.active_holds })}</span>}
        <span className="ml-auto text-xs text-muted">{t('staff.privacy.due', { d: fmtDate(r.due_at, lang) })}</span>
      </div>
      <div className="text-xs text-muted">{t('staff.privacy.requester', { id: r.user_id, role: r.requester_role ?? '-' })} · {fmtDateTime(r.created_at, lang)}</div>
      {r.details && <p className="rounded bg-paper p-2">{r.details}</p>}
      {r.erasure_report && (
        <details><summary className="cursor-pointer">{t('staff.privacy.report')}</summary>
          <pre className="max-h-48 overflow-auto whitespace-pre-wrap rounded bg-paper p-2 text-xs">{JSON.stringify(r.erasure_report, null, 2)}</pre>
        </details>
      )}
      {!closed && (
        <div className="grid gap-2 sm:grid-cols-[12rem_1fr_auto] sm:items-end">
          <Field label={t('staff.privacy.status')}>
            <Select value={status} onChange={(e) => setStatus(e.target.value as PrivacyStatus)}>
              {STATUSES.map((s) => <option key={s} value={s}>{t(`privacy.status.${s}`)}</option>)}
            </Select>
          </Field>
          <Field label={t('staff.privacy.note')}>
            <Input value={note} onChange={(e) => setNote(e.target.value)} maxLength={2000} />
          </Field>
          <Button size="md" onClick={() => save.mutate()} loading={save.isPending}>{t('staff.privacy.save')}</Button>
        </div>
      )}
      {save.error && <ErrorNotice error={save.error} />}
      {r.kind === 'erasure' && !closed && (
        <div className="space-y-2 rounded border border-red-200 bg-red-50 p-3">
          <p>{t('staff.privacy.erase_warning')}</p>
          <Field label={t('staff.privacy.erase_type')}>
            <Input value={confirmText} onChange={(e) => setConfirmText(e.target.value)} autoComplete="off" />
          </Field>
          <Button size="md" variant="danger" icon={ShieldOff} disabled={confirmText !== 'ERASE'}
            onClick={() => erase.mutate()} loading={erase.isPending}>{t('staff.privacy.erase')}</Button>
          {erase.error && <ErrorNotice error={erase.error} />}
        </div>
      )}
    </Card>
    </div>
  )
}

function LegalHolds() {
  const { t, lang } = useI18n()
  const qc = useQueryClient()
  const [scope, setScope] = useState<LegalHoldScope>('user')
  const [scopeId, setScopeId] = useState('')
  const [reason, setReason] = useState('')
  const [reference, setReference] = useState('')
  const holds = useQuery({ queryKey: ['legal-holds'], queryFn: () => api<LegalHold[]>('/admin/legal-holds') })
  const refresh = () => { void qc.invalidateQueries({ queryKey: ['legal-holds'] }); void qc.invalidateQueries({ queryKey: ['admin-privacy'] }) }
  const place = useMutation({
    mutationFn: () => api('/admin/legal-holds', { method: 'POST', body: { scope, scope_id: scopeId.trim(), reason, reference: reference || null } }),
    onSuccess: () => { setScopeId(''); setReason(''); setReference(''); refresh() },
  })
  const release = useMutation({ mutationFn: (id: string) => api(`/admin/legal-holds/${id}/release`, { method: 'POST' }), onSuccess: refresh })
  return (
    <Card className="space-y-3 text-sm">
      <p className="text-muted">{t('staff.holds.intro')}</p>
      {holds.isLoading && <Spinner />}
      {holds.error && <ErrorNotice error={holds.error} />}
      {holds.data?.length === 0 && <p className="text-muted">{t('staff.holds.none')}</p>}
      <ul className="divide-y divide-line">
        {holds.data?.map((h) => (
          <li key={h.id} className="flex flex-wrap items-center gap-2 py-2">
            <b>{t(`staff.holds.scope.${h.scope}`)}</b><code className="text-xs">{h.scope_id}</code>
            <span>{h.reason}</span>{h.reference && <span className="text-muted">({h.reference})</span>}
            <span className="text-xs text-muted">{fmtDate(h.created_at, lang)}</span>
            <Button size="md" variant="secondary" className="ml-auto"
              onClick={() => window.confirm(t('staff.holds.release_confirm')) && release.mutate(h.id)}>{t('staff.holds.release')}</Button>
          </li>
        ))}
      </ul>
      {release.error && <ErrorNotice error={release.error} />}
      <div className="grid gap-2 sm:grid-cols-2">
        <Field label={t('staff.holds.scope_label')}>
          <Select value={scope} onChange={(e) => setScope(e.target.value as LegalHoldScope)}>
            {SCOPES.map((s) => <option key={s} value={s}>{t(`staff.holds.scope.${s}`)}</option>)}
          </Select>
        </Field>
        <Field label={t('staff.holds.id')}><Input value={scopeId} onChange={(e) => setScopeId(e.target.value)} /></Field>
        <Field label={t('staff.holds.reason')} hint={t('staff.holds.reason_hint')}><Input value={reason} onChange={(e) => setReason(e.target.value)} maxLength={300} /></Field>
        <Field label={t('staff.holds.reference')}><Input value={reference} onChange={(e) => setReference(e.target.value)} maxLength={120} /></Field>
      </div>
      <Button size="md" icon={Lock} onClick={() => place.mutate()} loading={place.isPending}
        disabled={!scopeId.trim() || reason.trim().length < 5}>{t('staff.holds.place')}</Button>
      {place.error && <ErrorNotice error={place.error} />}
    </Card>
  )
}

export function StaffPrivacy() {
  const { t } = useI18n()
  const [filter, setFilter] = useState<PrivacyStatus | ''>('')
  const [offset, setOffset] = useState(0)
  const limit = 100
  const list = useQuery({
    queryKey: ['admin-privacy', filter, offset],
    queryFn: () => api<PrivacyRequestAdmin[]>(`/admin/privacy/requests?limit=${limit}&offset=${offset}${filter ? `&status=${filter}` : ''}`),
  })
  return (
    <div>
      <PageHeader title={t('staff.privacy')} />
      <Notice tone="info" className="mb-3">{t('staff.privacy.intro')}</Notice>
      <Field label={t('staff.privacy.filter')}>
        <Select value={filter} onChange={(e) => { setFilter(e.target.value as PrivacyStatus | ''); setOffset(0) }}>
          <option value="">{t('staff.privacy.all')}</option>
          {STATUSES.map((s) => <option key={s} value={s}>{t(`privacy.status.${s}`)}</option>)}
        </Select>
      </Field>
      {list.isLoading && <Spinner />}
      {list.error && <ErrorNotice error={list.error} />}
      {list.data?.length === 0 && <Empty icon={CheckCircle2}>{t('staff.privacy.none')}</Empty>}
      <div className={clsx('mt-3 space-y-2')}>{list.data?.map((r) => <RequestCard key={r.id} r={r} />)}</div>
      <StaffPager offset={offset} limit={limit} count={list.data?.length ?? 0} onPage={setOffset} />
      <SectionTitle>{t('staff.holds')}</SectionTitle>
      <LegalHolds />
    </div>
  )
}
