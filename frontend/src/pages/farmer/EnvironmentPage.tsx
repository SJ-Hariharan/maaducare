import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { RefreshCw } from 'lucide-react'
import { useState } from 'react'
import { Link } from 'react-router-dom'
import { api } from '../../api/client'
import type { Environment, RiskLevel } from '../../api/types'
import { SectionTitle } from '../../components/Layout'
import { Button, Card, DemoTag, Empty, ErrorNotice, Notice, PageHeader, RiskBadge, Select, Spinner } from '../../components/ui'
import { fmtDateTime } from '../../lib/format'
import { useI18n } from '../../i18n'
import { useFarms } from './Farms'

const BAR: Record<RiskLevel, string> = { low: 'bg-leaf-600', elevated: 'bg-turmeric-500', high: 'bg-clay-600', severe: 'bg-clay-700' }

export function EnvironmentView({ farmId, canRefresh = true }: { farmId: string; canRefresh?: boolean }) {
  const { t, lang } = useI18n()
  const qc = useQueryClient()
  const { data, isLoading, error } = useQuery({ queryKey: ['env', farmId], queryFn: () => api<Environment>(`/farms/${farmId}/environment`) })
  const refresh = useMutation({
    mutationFn: (provider?: string) => api<Environment>(`/farms/${farmId}/environment/refresh${provider ? `?provider=${provider}` : ''}`, { method: 'POST' }),
    onSuccess: (d) => qc.setQueryData(['env', farmId], d),
  })
  const env = refresh.data ?? data
  if (isLoading) return <Spinner />
  if (error) return <ErrorNotice error={error} />
  const w = env?.weather
  const levelOf = (thi: number, group: string): RiskLevel => {
    const th = env!.thresholds[group]
    return thi >= th.severe ? 'severe' : thi >= th.high ? 'high' : thi >= th.elevated ? 'elevated' : 'low'
  }
  return (
    <div className="space-y-4">
      {canRefresh && (
        <div className="flex flex-wrap gap-2">
          <Button icon={RefreshCw} onClick={() => refresh.mutate(undefined)} loading={refresh.isPending} className="flex-1">{t('heat.refresh')}</Button>
          <Button variant="ghost" size="md" onClick={() => refresh.mutate('demo')} disabled={refresh.isPending}>{t('common.demo')}</Button>
        </div>
      )}
      {env?.error === 'farm_location_missing' && <Notice tone="warn">{t('heat.no_location')}</Notice>}
      {env?.error === 'weather_service_unavailable' && <Notice tone="warn">{t('heat.unavailable')}</Notice>}
      {!w && !env?.error && <Empty>{t('heat.no_data')}</Empty>}
      {w && (
        <>
          <Card>
            <div className="flex items-center justify-between text-xs text-muted">
              <span>{t('heat.updated')} {fmtDateTime(w.fetched_at, lang)}{env?.data_age_minutes != null && env.data_age_minutes > 90 && ` · ${t('heat.stale', { m: Math.round(env.data_age_minutes) })}`}</span>
              {w.is_demo && <DemoTag />}
            </div>
            <div className="mt-2 grid grid-cols-2 gap-2 text-center">
              <div className="rounded-xl bg-paper p-2"><div className="text-2xl font-extrabold">{w.temperature_c.toFixed(1)}°C</div><div className="text-xs text-muted">{t('heat.temp')}</div></div>
              <div className="rounded-xl bg-paper p-2"><div className="text-2xl font-extrabold">{Math.round(w.relative_humidity)}%</div><div className="text-xs text-muted">{t('heat.rh')}</div></div>
            </div>
            <p className="mt-2 text-xs text-muted">{t('heat.source')}: {w.attribution}</p>
          </Card>
          {env!.alerts.map((a) => (
            <Card key={a.id}>
              <div className="flex items-center justify-between">
                <h2 className="font-bold">{t(`heat.group.${a.species_group}`)}</h2>
                <RiskBadge level={[a.current_level, a.peak_level].sort((x, y) => ['low', 'elevated', 'high', 'severe'].indexOf(y) - ['low', 'elevated', 'high', 'severe'].indexOf(x))[0]} />
              </div>
              <div className="mt-2 grid grid-cols-2 gap-2 text-sm">
                <div><div className="text-muted">{t('heat.now')}</div><b>THI {a.current_thi}</b> <span className="text-xs">({t(`heat.level.${a.current_level}`)})</span></div>
                <div><div className="text-muted">{t('heat.peak')}</div><b>THI {a.peak_thi}</b> <span className="text-xs">({t(`heat.level.${a.peak_level}`)})</span></div>
              </div>
              <h3 className="mt-3 text-sm font-bold">{t('heat.why')}</h3>
              <ul className="list-disc pl-5 text-sm">{a.reasons.map((r, i) => (
                <li key={i}>{t(r.key, { t: r.temperature_c, rh: Math.round(r.relative_humidity), thi: r.thi, time: r.time ? fmtDateTime(r.time, lang) : '' })}</li>
              ))}</ul>
              <h3 className="mt-3 text-sm font-bold">{t('heat.what_to_do')}</h3>
              <ul className="list-disc pl-5 text-sm">{a.actions.map((x) => <li key={x}>{t(x)}</li>)}</ul>
              {env!.forecast_thi.length > 0 && (
                <>
                  <h3 className="mt-3 text-sm font-bold">{t('heat.forecast')}</h3>
                  <div className="mt-1 flex h-20 items-end gap-0.5" role="img" aria-label={t('heat.forecast')}>
                    {env!.forecast_thi.map((f) => {
                      const lvl = levelOf(f.thi, a.species_group)
                      return <div key={f.time} title={`${fmtDateTime(f.time, lang)} · THI ${f.thi}`} className={`flex-1 rounded-t ${BAR[lvl]}`} style={{ height: `${Math.max(8, Math.min(100, (f.thi - 55) * 2.5))}%` }} />
                    })}
                  </div>
                  <div className="flex justify-between text-[10px] text-muted"><span>{fmtDateTime(env!.forecast_thi[0].time, lang)}</span><span>+24h</span></div>
                </>
              )}
              <p className="mt-2 text-[11px] text-muted">{a.threshold_set}</p>
            </Card>
          ))}
          <Card className="space-y-1 text-xs text-muted">
            {env!.disclaimer_keys.map((k) => <p key={k}>• {t(k)}</p>)}
            <details><summary className="cursor-pointer font-semibold">{t('heat.thresholds')}</summary>
              {Object.entries(env!.thresholds).map(([g, th]) => (
                <p key={g} className="mt-1"><b>{t(`heat.group.${g}`)}</b>: {th.elevated} / {th.high} / {th.severe} — {th.source} {th.note}</p>
              ))}
              <p className="mt-1">THI = (1.8·T + 32) − (0.55 − 0.0055·RH)·(1.8·T − 26) — NRC (1971)</p>
            </details>
          </Card>
        </>
      )}
      {refresh.error && <ErrorNotice error={refresh.error} />}
    </div>
  )
}

export function EnvironmentPage() {
  const { t } = useI18n()
  const farms = useFarms()
  const [farmId, setFarmId] = useState<string | null>(null)
  if (farms.isLoading) return <Spinner />
  if (!farms.data?.length) return <Empty action={<Link to="/farms/new"><Button>{t('farm.add')}</Button></Link>}>{t('home.add_farm_first')}</Empty>
  const id = farmId ?? farms.data[0].id
  return (
    <div>
      <PageHeader title={t('heat.title')} />
      {farms.data.length > 1 && (
        <Select value={id} onChange={(e) => setFarmId(e.target.value)} className="mb-3">{farms.data.map((f) => <option key={f.id} value={f.id}>{f.name}</option>)}</Select>
      )}
      <EnvironmentView farmId={id} />
      <SectionTitle>{' '}</SectionTitle>
    </div>
  )
}
