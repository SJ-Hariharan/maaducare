import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { ChevronRight, Plus } from 'lucide-react'
import { useForm } from 'react-hook-form'
import { Link, useNavigate, useSearchParams } from 'react-router-dom'
import { api } from '../../api/client'
import type { Animal } from '../../api/types'
import { AnimalAvatar } from '../../components/AnimalAvatar'
import { Button, DemoTag, Empty, ErrorNotice, Field, Input, Notice, PageHeader, Select, Spinner, TriageBadge } from '../../components/ui'
import { useI18n } from '../../i18n'
import { useFarms } from './Farms'

export const useAnimals = () => useQuery({ queryKey: ['animals'], queryFn: () => api<Animal[]>('/animals') })

export function AnimalRow({ a, to }: { a: Animal; to: string }) {
  const { t } = useI18n()
  return (
    <Link to={to} className="flex items-center gap-3 rounded-2xl border border-line bg-white p-3 active:bg-leaf-50">
      <AnimalAvatar animal={a} />
      <div className="min-w-0 flex-1">
        <div className="flex items-center gap-2 font-bold">
          <span className="truncate">{a.name || a.local_id}</span>
          {a.is_demo && <DemoTag />}
        </div>
        <div className="text-sm text-muted">
          {a.local_id} · {t(`animal.${a.species}`)}{a.breed ? ` · ${a.breed}` : ''}
          {a.status !== 'active' && ` · ${t(`animal.status.${a.status}`)}`}
        </div>
        <div className="mt-1 flex flex-wrap gap-1">
          {a.latest_triage_level && a.latest_triage_level !== 'monitor' && <TriageBadge level={a.latest_triage_level} />}
          {a.open_flag_count > 0 && <span className="rounded-full bg-sky-100 px-2 py-0.5 text-xs text-sky-700">{t('animal.flags', { n: a.open_flag_count })}</span>}
        </div>
      </div>
      <ChevronRight className="size-5 text-muted" aria-hidden />
    </Link>
  )
}

export function AnimalsPage() {
  const { t } = useI18n()
  const { data, isLoading, error, refetch } = useAnimals()
  return (
    <div>
      <PageHeader title={t('animals.title')} action={<Link to="/animals/new"><Button size="md" icon={Plus}>{t('animals.add')}</Button></Link>} />
      {isLoading && <Spinner />}
      {error && <ErrorNotice error={error} onRetry={refetch} />}
      {data?.length === 0 && (
        <Empty action={<Link to="/animals/new"><Button icon={Plus}>{t('animals.add')}</Button></Link>}>{t('animals.empty')}</Empty>
      )}
      <div className="space-y-2">{data?.map((a) => <AnimalRow key={a.id} a={a} to={`/animals/${a.id}`} />)}</div>
    </div>
  )
}

interface NewAnimal {
  farm_id: string; local_id: string; name: string; species: 'cattle' | 'buffalo'; breed: string
  sex: 'female' | 'male'; approx_birth_year: string; pashu_aadhaar: string; ear_tag: string
}

const BREEDS = {
  cattle: ['Jersey cross', 'HF cross', 'Kangayam', 'Umblachery', 'Bargur', 'Pulikulam', 'Gir', 'Sahiwal', 'Red Sindhi', 'Desi (non-descript)'],
  buffalo: ['Murrah', 'Murrah cross', 'Toda', 'Surti', 'Jaffarabadi', 'Desi (non-descript)'],
}

export function NewAnimalPage() {
  const { t } = useI18n()
  const nav = useNavigate()
  const qc = useQueryClient()
  const [params] = useSearchParams()
  const farms = useFarms()
  const { register, handleSubmit, watch, formState } = useForm<NewAnimal>({
    defaultValues: { species: 'cattle', sex: 'female', farm_id: params.get('farm') ?? '' },
  })
  const species = watch('species')
  const m = useMutation({
    mutationFn: (v: NewAnimal) => {
      const identifiers = [
        v.pashu_aadhaar && { kind: 'pashu_aadhaar', value: v.pashu_aadhaar.replace(/\s/g, '') },
        v.ear_tag && { kind: 'ear_tag', value: v.ear_tag },
      ].filter(Boolean)
      return api<Animal>(`/farms/${v.farm_id || farms.data![0].id}/animals`, {
        method: 'POST',
        body: {
          local_id: v.local_id, name: v.name || null, species: v.species, breed: v.breed || null, sex: v.sex,
          approx_birth_year: v.approx_birth_year ? Number(v.approx_birth_year) : null, identifiers,
        },
      })
    },
    onSuccess: (a) => {
      qc.invalidateQueries({ queryKey: ['animals'] })
      qc.invalidateQueries({ queryKey: ['farms'] })
      nav(`/animals/${a.id}`, { replace: true })
    },
  })
  if (farms.isLoading) return <Spinner />
  if (farms.data?.length === 0) {
    return <Empty action={<Link to="/farms/new"><Button>{t('farm.add')}</Button></Link>}>{t('home.add_farm_first')}</Empty>
  }
  return (
    <div>
      <PageHeader title={t('animals.add')} back="/animals" />
      <form onSubmit={handleSubmit((v) => m.mutate(v))} className="space-y-4">
        {farms.data && farms.data.length > 1 && (
          <Field label={t('farm.title')}>
            <Select {...register('farm_id')}>{farms.data.map((f) => <option key={f.id} value={f.id}>{f.name}</option>)}</Select>
          </Field>
        )}
        <div className="grid grid-cols-2 gap-2">
          {(['cattle', 'buffalo'] as const).map((s) => (
            <label key={s} className={`flex min-h-14 cursor-pointer items-center justify-center rounded-xl border text-base font-semibold ${species === s ? 'border-leaf-600 bg-leaf-600 text-white' : 'border-line bg-white'}`}>
              <input type="radio" value={s} {...register('species')} className="sr-only" />{t(`animal.${s}`)}
            </label>
          ))}
        </div>
        <Field label={t('animal.local_id')} hint={t('animal.local_id_hint')} error={formState.errors.local_id && t('err.validation_error')}>
          <Input {...register('local_id', { required: true, maxLength: 40 })} />
        </Field>
        <Field label={`${t('animal.name')} (${t('common.optional')})`}><Input {...register('name')} /></Field>
        <Field label={t('animal.breed')}>
          <Input {...register('breed')} list="breeds" />
          <datalist id="breeds">{BREEDS[species].map((b) => <option key={b} value={b} />)}</datalist>
        </Field>
        <div className="grid grid-cols-2 gap-3">
          <Field label={t('animal.sex')}>
            <Select {...register('sex')}><option value="female">{t('animal.female')}</option><option value="male">{t('animal.male')}</option></Select>
          </Field>
          <Field label={t('animal.birth_year')}>
            <Input {...register('approx_birth_year')} inputMode="numeric" placeholder="2021" />
          </Field>
        </div>
        <Field label={t('animal.pashu_aadhaar')} error={formState.errors.pashu_aadhaar && t('err.pashu_aadhaar_must_be_12_digits')}>
          <Input {...register('pashu_aadhaar', { pattern: /^\s*(\d\s*){12}$/ })} inputMode="numeric" />
        </Field>
        <Field label={`${t('animal.ear_tag')} (${t('common.optional')})`}><Input {...register('ear_tag')} /></Field>
        <Notice>{t('animal.id_note')}</Notice>
        {m.error && <ErrorNotice error={m.error} />}
        <Button type="submit" className="w-full" loading={m.isPending}>{t('common.save')}</Button>
      </form>
    </div>
  )
}
