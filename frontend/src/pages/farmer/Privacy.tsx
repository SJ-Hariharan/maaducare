import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Download, Info, Send } from 'lucide-react'
import { useState } from 'react'
import { api } from '../../api/client'
import type { PrivacyKind, PrivacyNotice, PrivacyRequest } from '../../api/types'
import { Button, Card, ErrorNotice, Field, Notice, Select, Spinner } from '../../components/ui'
import { useI18n } from '../../i18n'
import { fmtDate } from '../../lib/format'

const KINDS: PrivacyKind[] = ['access', 'correction', 'erasure', 'grievance', 'consent', 'other']

/** Who runs the service, how to complain, and what each consent is for. Contacts come from the operator's
 *  configuration; when they are not published yet the app says so instead of showing placeholders. */
export function PrivacyNoticeCard() {
  const { t } = useI18n()
  const notice = useQuery({ queryKey: ['privacy-notice'], queryFn: () => api<PrivacyNotice>('/privacy/notice') })
  const consents = useQuery({
    queryKey: ['consents'],
    queryFn: () => api<{ purpose: string; granted: boolean; notice_version: string; created_at: string }[]>('/auth/me/consents'),
  })
  const { lang } = useI18n()
  if (notice.isLoading) return <Spinner />
  if (notice.error) return <ErrorNotice error={notice.error} />
  const n = notice.data!
  const c = n.contact
  return (
    <Card className="space-y-3 text-sm">
      {!n.reviewed && <Notice tone="warn">{t('privacy.notice_not_reviewed')}</Notice>}
      <p>{t('privacy.fiduciary')}: <b>{n.data_fiduciary ?? t('privacy.not_published')}</b></p>
      <p>{t('privacy.contact')}: {c.name || c.phone || c.email
        ? <b>{[c.name, c.phone, c.email].filter(Boolean).join(' · ')}</b>
        : <b>{t('privacy.not_published')}</b>}</p>
      <ul className="space-y-1">
        {n.purposes.map((p) => (
          <li key={p.id} className="flex gap-2">
            <Info className="mt-0.5 size-4 shrink-0 text-muted" aria-hidden />
            <span><b>{t(`privacy.purpose.${p.id}`)}</b> — {t(p.required ? 'privacy.required' : 'privacy.optional')}.{' '}
              {t(`privacy.purpose_desc.${p.id}`)}</span>
          </li>
        ))}
      </ul>
      <p className="text-xs text-muted">{t('privacy.version', { v: n.notice_version })}</p>
      {consents.data && consents.data.length > 0 && (
        <ul className="text-xs text-muted">
          {consents.data.map((x) => (
            <li key={x.purpose}>{t(`privacy.purpose.${x.purpose}`)}: {t(x.granted ? 'privacy.agreed' : 'privacy.not_agreed')}{' '}
              ({fmtDate(x.created_at, lang)}, {t('privacy.version', { v: x.notice_version })})</li>
          ))}
        </ul>
      )}
    </Card>
  )
}

export function PrivacyRequests() {
  const { t, lang } = useI18n()
  const qc = useQueryClient()
  const [kind, setKind] = useState<PrivacyKind>('access')
  const [details, setDetails] = useState('')
  const list = useQuery({ queryKey: ['privacy-requests'], queryFn: () => api<PrivacyRequest[]>('/privacy/requests') })
  const create = useMutation({
    mutationFn: () => api<PrivacyRequest>('/privacy/requests', { method: 'POST', body: { kind, details: details.trim() || null } }),
    onSuccess: () => { setDetails(''); void qc.invalidateQueries({ queryKey: ['privacy-requests'] }) },
  })
  const exportData = useMutation({
    mutationFn: async () => {
      const data = await api<unknown>('/privacy/export')
      const url = URL.createObjectURL(new Blob([JSON.stringify(data, null, 2)], { type: 'application/json' }))
      const a = document.createElement('a')
      a.href = url
      a.download = `maaducare-my-data-${new Date().toISOString().slice(0, 10)}.json`
      a.click()
      setTimeout(() => URL.revokeObjectURL(url), 1000)
    },
  })
  const submit = () => {
    if (kind === 'erasure' && !window.confirm(t('settings.erasure_confirm'))) return
    create.mutate()
  }
  return (
    <Card className="space-y-3">
      <p className="text-sm text-muted">{t('privacy.requests_intro')}</p>
      <Button variant="secondary" icon={Download} onClick={() => exportData.mutate()} loading={exportData.isPending}>
        {t('privacy.download')}
      </Button>
      {exportData.isSuccess && <Notice tone="ok">{t('privacy.download_done')}</Notice>}
      {exportData.error && <ErrorNotice error={exportData.error} />}
      <Field label={t('privacy.request_kind')}>
        <Select value={kind} onChange={(e) => setKind(e.target.value as PrivacyKind)}>
          {KINDS.map((k) => <option key={k} value={k}>{t(`privacy.kind.${k}`)}</option>)}
        </Select>
      </Field>
      <Field label={t('privacy.details')} hint={t('privacy.details_hint')}>
        <textarea value={details} onChange={(e) => setDetails(e.target.value)} maxLength={2000} rows={3}
          className="w-full rounded-lg border border-line bg-white p-3 text-base" />
      </Field>
      {kind === 'erasure' && <Notice tone="warn">{t('privacy.erasure_note')}</Notice>}
      <Button icon={Send} onClick={submit} loading={create.isPending}>{t('privacy.send')}</Button>
      {create.isSuccess && <Notice tone="ok">{t('privacy.sent')}</Notice>}
      {create.error && <ErrorNotice error={create.error} />}
      {list.isLoading && <Spinner />}
      {list.error && <ErrorNotice error={list.error} />}
      {list.data && list.data.length > 0 && (
        <ul className="divide-y divide-line text-sm" aria-label={t('privacy.my_requests')}>
          {list.data.map((r) => (
            <li key={r.id} className="py-2">
              <div className="flex flex-wrap justify-between gap-2">
                <b>{t(`privacy.kind.${r.kind}`)}</b>
                <span>{t(`privacy.status.${r.status}`)}</span>
              </div>
              <div className="text-xs text-muted">{t('privacy.sent_on', { d: fmtDate(r.created_at, lang) })}
                {r.completed_at ? ` · ${t('privacy.closed_on', { d: fmtDate(r.completed_at, lang) })}` : ''}</div>
              {r.response_note && <p className="mt-1">{r.response_note}</p>}
            </li>
          ))}
        </ul>
      )}
    </Card>
  )
}
