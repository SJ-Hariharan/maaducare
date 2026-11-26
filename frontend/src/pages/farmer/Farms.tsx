import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { MapPin, Plus } from 'lucide-react'
import { useState } from 'react'
import { useForm } from 'react-hook-form'
import { Link, useNavigate, useParams, useSearchParams } from 'react-router-dom'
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
            <div className="flex items-center justify-between gap-2"><span className="font-bold">{f.name}</span>
              <Link to={`/farms/${f.id}/edit`} className="flex min-h-11 items-center text-sm font-semibold text-leaf-700">{t('farm.edit')}</Link></div>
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

export function EditFarmPage() {
  const { id = '' } = useParams()
  const { data, isLoading, error, refetch } = useFarms()
  const farm = data?.find((f) => f.id === id)
  if (isLoading) return <Spinner />
  if (error || !farm) return <ErrorNotice error={error ?? { code: 'farm_not_found' }} onRetry={refetch} />
  return <NewFarmPage farm={farm} />
}

export function NewFarmPage({ farm }: { farm?: Farm } = {}) {
  const { t } = useI18n()
  const nav = useNavigate()
  const qc = useQueryClient()
  const [params] = useSearchParams()
  const [loc, setLoc] = useState<{ latitude: number; longitude: number } | null>(
    farm?.latitude != null && farm.longitude != null ? { latitude: farm.latitude, longitude: farm.longitude } : null)
  const [locErr, setLocErr] = useState<string | null>(null)
  const { register, handleSubmit, formState } = useForm<FarmForm>({
    defaultValues: farm ? { name: farm.name, village: farm.village ?? '', district: farm.district ?? '', state: farm.state ?? '' } : { state: 'Tamil Nadu' } })
  const m = useMutation({
    mutationFn: (v: FarmForm) => farm
      ? api<Farm>(`/farms/${farm.id}`, { method: 'PATCH', body: { ...v, ...(loc ?? {}) } })
      : api<Farm>('/farms', { method: 'POST', body: { ...v, ...(loc ?? {}) } }),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ['farms'] })
      qc.invalidateQueries({ queryKey: ['env'] })
      nav(!farm && params.get('first') ? '/animals/new' : '/farms', { replace: true })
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
      <PageHeader title={farm ? t('farm.edit') : t('farm.add')} back={params.get('first') ? undefined : '/farms'} />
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
            <div className="space-y-2">
              <Notice tone="ok">{t('farm.location_set')} ({loc.latitude}, {loc.longitude})</Notice>
              <Button type="button" variant="ghost" size="md" icon={MapPin} onClick={getLocation}>{t('farm.update_location')}</Button>
            </div>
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
