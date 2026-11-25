import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { MapPin, Plus } from 'lucide-react'
import { useState } from 'react'
import { useForm } from 'react-hook-form'
import { Link, useNavigate, useSearchParams } from 'react-router-dom'
import { api } from '../../api/client'
import type { Farm } from '../../api/types'
import { Button, Card, Empty, ErrorNotice, Field, Input, Notice, PageHeader, Spinner } from '../../components/ui'
import { useI18n } from '../../i18n'

export const useFarms = () => useQuery({ queryKey: ['farms'], queryFn: () => api<Farm[]>('/farms') })

export function FarmsPage() {
  const { t } = useI18n()
  const { data, isLoading, error, refetch } = useFarms()
  return (
    <div>
      <PageHeader title={t('farm.title')} back="/more" action={<Link to="/farms/new"><Button size="md" icon={Plus}>{t('farm.add')}</Button></Link>} />
      {isLoading && <Spinner />}
      {error && <ErrorNotice error={error} onRetry={refetch} />}
      {data?.length === 0 && <Empty>{t('home.add_farm_first')}</Empty>}
      <div className="space-y-3">
        {data?.map((f) => (
          <Card key={f.id}>
            <div className="font-bold">{f.name}</div>
            <div className="text-sm text-muted">{[f.village, f.district, f.state].filter(Boolean).join(', ')}</div>
            <div className="mt-2 flex items-center gap-3 text-sm">
              <span>{t('farm.animals', { n: f.animal_count })}</span>
              <span className={f.latitude != null ? 'text-leaf-700' : 'text-turmeric-700'}>
                <MapPin className="mr-1 inline size-4" />{f.latitude != null ? t('farm.location_set') : t('farm.no_location')}
              </span>
            </div>
          </Card>
        ))}
      </div>
    </div>
  )
}

interface FarmForm { name: string; village: string; district: string; state: string }

export function NewFarmPage() {
  const { t } = useI18n()
  const nav = useNavigate()
  const qc = useQueryClient()
  const [params] = useSearchParams()
  const [loc, setLoc] = useState<{ latitude: number; longitude: number } | null>(null)
  const [locErr, setLocErr] = useState<string | null>(null)
  const { register, handleSubmit, formState } = useForm<FarmForm>({ defaultValues: { state: 'Tamil Nadu' } })
  const m = useMutation({
    mutationFn: (v: FarmForm) => api<Farm>('/farms', { method: 'POST', body: { ...v, ...(loc ?? {}) } }),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ['farms'] })
      nav(params.get('first') ? '/animals/new' : '/farms', { replace: true })
    },
  })
  const getLocation = () => {
    setLocErr(null)
    if (!navigator.geolocation) return setLocErr('unavailable')
    navigator.geolocation.getCurrentPosition(
      (p) => setLoc({ latitude: +p.coords.latitude.toFixed(2), longitude: +p.coords.longitude.toFixed(2) }),
      () => setLocErr('denied'),
      { enableHighAccuracy: false, timeout: 15000, maximumAge: 600000 },
    )
  }
  return (
    <div>
      <PageHeader title={t('farm.add')} back={params.get('first') ? undefined : '/farms'} />
      <form onSubmit={handleSubmit((v) => m.mutate(v))} className="space-y-4">
        <Field label={t('farm.name')} error={formState.errors.name && t('err.validation_error')}>
          <Input {...register('name', { required: true })} placeholder="Murugan Paal Pannai" />
        </Field>
        <Field label={t('farm.village')}><Input {...register('village')} /></Field>
        <Field label={t('farm.district')}><Input {...register('district')} /></Field>
        <Field label={t('farm.state')}><Input {...register('state')} /></Field>
        <Card>
          <div className="mb-2 text-sm font-semibold">{t('farm.location')}</div>
          {loc ? (
            <Notice tone="ok">{t('farm.location_set')} ({loc.latitude}, {loc.longitude})</Notice>
          ) : (
            <Button type="button" variant="secondary" icon={MapPin} onClick={getLocation} className="w-full">{t('farm.use_location')}</Button>
          )}
          {locErr && <Notice tone="warn" className="mt-2">{t('farm.no_location')}</Notice>}
          <p className="mt-2 text-xs text-muted">{t('farm.location_note')}</p>
        </Card>
        {m.error && <ErrorNotice error={m.error} />}
        <Button type="submit" className="w-full" loading={m.isPending}>{t('common.save')}</Button>
      </form>
    </div>
  )
}
