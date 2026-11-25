import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Bell, ChevronRight, Info, Languages, LogOut, ShieldCheck, Tractor, Users } from 'lucide-react'
import { useState } from 'react'
import { Link, useNavigate } from 'react-router-dom'
import { api } from '../../api/client'
import type { Grant, Notification, Org, User } from '../../api/types'
import { SectionTitle } from '../../components/Layout'
import { Button, Card, Empty, ErrorNotice, Notice, PageHeader, Select, Spinner } from '../../components/ui'
import { useAuth } from '../../lib/auth'
import { fmtDateTime } from '../../lib/format'
import { useI18n } from '../../i18n'
import { useFarms } from './Farms'

export function MorePage() {
  const { t } = useI18n()
  const { logout } = useAuth()
  const items = [
    { to: '/notifications', icon: Bell, label: t('notif.title') },
    { to: '/insurance', icon: ShieldCheck, label: t('ins.title') },
    { to: '/farms', icon: Tractor, label: t('settings.farms') },
    { to: '/settings', icon: Languages, label: t('settings.title') },
  ]
  return (
    <div>
      <PageHeader title={t('more.title')} />
      <div className="space-y-2">
        {items.map((i) => (
          <Link key={i.to} to={i.to} className="flex min-h-14 items-center gap-3 rounded-2xl border border-line bg-white px-4">
            <i.icon className="size-5 text-leaf-700" /><span className="flex-1 font-semibold">{i.label}</span><ChevronRight className="size-5 text-muted" />
          </Link>
        ))}
        <button onClick={logout} className="flex min-h-14 w-full items-center gap-3 rounded-2xl px-4 text-clay-700"><LogOut className="size-5" />{t('auth.logout')}</button>
      </div>
    </div>
  )
}

export function NotificationsPage() {
  const { t, lang } = useI18n()
  const qc = useQueryClient()
  const nav = useNavigate()
  const { user } = useAuth()
  const { data, isLoading } = useQuery({ queryKey: ['notifications'], queryFn: () => api<Notification[]>('/notifications') })
  const readAll = useMutation({
    mutationFn: () => api('/notifications/read-all', { method: 'POST' }),
    onSuccess: () => { qc.invalidateQueries({ queryKey: ['notifications'] }); qc.invalidateQueries({ queryKey: ['unread'] }) },
  })
  const open = async (n: Notification) => {
    if (!n.read_at) await api(`/notifications/${n.id}/read`, { method: 'POST' }).catch(() => {})
    qc.invalidateQueries({ queryKey: ['unread'] })
    if (n.link) nav(user?.role !== 'farmer' && n.link.startsWith('/insurance/') ? `/staff/cases/${n.link.split('/')[2]}` : n.link)
  }
  return (
    <div>
      <PageHeader title={t('notif.title')} action={<Button size="md" variant="ghost" onClick={() => readAll.mutate()}>{t('notif.mark_all')}</Button>} />
      {isLoading && <Spinner />}
      {data?.length === 0 && <Empty icon={Bell}>{t('notif.empty')}</Empty>}
      <div className="space-y-2">
        {data?.map((n) => (
          <button key={n.id} onClick={() => open(n)} className={`block w-full rounded-2xl border p-3 text-left ${n.read_at ? 'border-line bg-white' : 'border-leaf-600/40 bg-leaf-50'}`}>
            <div className="font-semibold">{t(n.title, { ...n.params, level: n.params.level ? t(`heat.level.${n.params.level}`) : '' })}</div>
            {n.params.demo && <div className="text-xs text-turmeric-700">{t('common.demo')}</div>}
            <div className="text-xs text-muted">{fmtDateTime(n.created_at, lang)}</div>
          </button>
        ))}
      </div>
    </div>
  )
}

function Sharing({ farmId }: { farmId: string }) {
  const { t, lang } = useI18n()
  const qc = useQueryClient()
  const grants = useQuery({ queryKey: ['grants', farmId], queryFn: () => api<Grant[]>(`/farms/${farmId}/grants`) })
  const orgs = useQuery({ queryKey: ['orgs'], queryFn: () => api<Org[]>('/organisations') })
  const [org, setOrg] = useState('')
  const [scopes, setScopes] = useState({ can_view_profile: true, can_view_health: false, can_view_media: false, can_review_insurance: false })
  const add = useMutation({
    mutationFn: () => api(`/farms/${farmId}/grants`, { method: 'POST', body: { organisation_id: org, ...scopes } }),
    onSuccess: () => qc.invalidateQueries({ queryKey: ['grants', farmId] }),
  })
  const revoke = useMutation({
    mutationFn: (gid: string) => api(`/farms/${farmId}/grants/${gid}`, { method: 'DELETE' }),
    onSuccess: () => qc.invalidateQueries({ queryKey: ['grants', farmId] }),
  })
  const scopeKeys = [['can_view_profile', 'profile'], ['can_view_health', 'health'], ['can_view_media', 'media'], ['can_review_insurance', 'insurance']] as const
  return (
    <div className="space-y-3">
      <p className="text-sm text-muted">{t('settings.sharing_note')}</p>
      {grants.data?.filter((g) => !g.revoked_at).map((g) => (
        <div key={g.id} className="rounded-xl bg-paper p-3 text-sm">
          <div className="flex items-center justify-between"><b>{g.organisation.name}</b>
            <Button size="md" variant="ghost" onClick={() => revoke.mutate(g.id)}>{t('settings.revoke')}</Button></div>
          <div className="text-xs text-muted">{scopeKeys.filter(([k]) => g[k]).map(([, s]) => t(`settings.scope.${s}`)).join(' · ')} · {fmtDateTime(g.granted_at, lang)}</div>
        </div>
      ))}
      <div className="space-y-2 rounded-xl border border-line p-3">
        <Select value={org} onChange={(e) => setOrg(e.target.value)} aria-label={t('settings.add_sharing')}>
          <option value="">{t('settings.add_sharing')}…</option>
          {orgs.data?.map((o) => <option key={o.id} value={o.id}>{o.name}</option>)}
        </Select>
        {scopeKeys.map(([k, s]) => (
          <label key={k} className="flex items-center gap-3 text-sm">
            <input type="checkbox" checked={scopes[k]} onChange={(e) => setScopes({ ...scopes, [k]: e.target.checked })} className="size-5 accent-leaf-600" />{t(`settings.scope.${s}`)}
          </label>
        ))}
        {add.error && <ErrorNotice error={add.error} />}
        <Button size="md" icon={Users} onClick={() => add.mutate()} disabled={!org} loading={add.isPending}>{t('settings.add_sharing')}</Button>
      </div>
    </div>
  )
}

export function SettingsPage() {
  const { t, lang, setLang } = useI18n()
  const { refresh } = useAuth()
  const farms = useFarms()
  const consents = useQuery({ queryKey: ['consents'], queryFn: () => api<{ purpose: string; granted: boolean }[]>('/auth/me/consents') })
  const qc = useQueryClient()
  const setConsent = useMutation({
    mutationFn: (b: { purpose: string; granted: boolean }) => api('/auth/me/consents', { method: 'POST', body: b }),
    onSuccess: () => qc.invalidateQueries({ queryKey: ['consents'] }),
  })
  const erase = useMutation({ mutationFn: () => api('/auth/me/erasure-request', { method: 'POST' }) })
  const changeLang = async (l: 'ta' | 'en') => {
    setLang(l)
    await api<User>('/auth/me', { method: 'PATCH', body: { preferred_language: l } }).catch(() => {})
    void refresh()
  }
  const granted = (p: string) => consents.data?.find((c) => c.purpose === p)?.granted ?? false
  return (
    <div>
      <PageHeader title={t('settings.title')} back="/more" />
      <SectionTitle>{t('settings.language')}</SectionTitle>
      <div className="grid grid-cols-2 gap-2">
        {(['ta', 'en'] as const).map((l) => (
          <Button key={l} variant={lang === l ? 'primary' : 'secondary'} onClick={() => changeLang(l)}>{l === 'ta' ? 'தமிழ்' : 'English'}</Button>
        ))}
      </div>
      <SectionTitle>{t('settings.consents')}</SectionTitle>
      <Card className="space-y-3">
        {(['research_use', 'location'] as const).map((p) => (
          <label key={p} className="flex gap-3 text-sm">
            <input type="checkbox" checked={granted(p)} onChange={(e) => setConsent.mutate({ purpose: p, granted: e.target.checked })} className="mt-1 size-5 shrink-0 accent-leaf-600" />
            {t(p === 'research_use' ? 'auth.consent_research' : 'auth.consent_location')}
          </label>
        ))}
      </Card>
      <SectionTitle>{t('settings.sharing')}</SectionTitle>
      <Card>{farms.data?.[0] ? <Sharing farmId={farms.data[0].id} /> : <Spinner />}</Card>
      <SectionTitle>{t('settings.erasure')}</SectionTitle>
      <Card>
        {erase.isSuccess ? <Notice tone="ok">{t('settings.erasure_done')}</Notice> : (
          <Button variant="secondary" onClick={() => window.confirm(t('settings.erasure_confirm')) && erase.mutate()} loading={erase.isPending}>{t('settings.erasure')}</Button>
        )}
      </Card>
      <SectionTitle>{t('settings.about')}</SectionTitle>
      <Card className="flex gap-2 text-xs text-muted"><Info className="size-4 shrink-0" />{t('app.tagline')}. {t('limit.not_a_diagnosis')} {t('heat.disclaimer.no_disease_prediction')}</Card>
    </div>
  )
}
