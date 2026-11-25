import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Video } from 'lucide-react'
import { useState } from 'react'
import { Link, useNavigate, useParams } from 'react-router-dom'
import { api } from '../../api/client'
import type { Observation, ObservationFields } from '../../api/types'
import { hasObservation, ObservationForm } from '../../components/ObservationForm'
import { Button, ErrorNotice, Notice, PageHeader, Spinner } from '../../components/ui'
import { useI18n } from '../../i18n'
import { AnimalRow, useAnimals } from './Animals'
import { TriageCard } from './RecordingResult'

export function HealthCheckPage() {
  const { animalId } = useParams()
  const { t } = useI18n()
  const nav = useNavigate()
  const qc = useQueryClient()
  const animals = useAnimals()
  const [obs, setObs] = useState<ObservationFields>({})
  const m = useMutation({
    mutationFn: () => api<Observation>(`/animals/${animalId}/observations`, { method: 'POST', body: obs }),
    onSuccess: (o) => {
      qc.invalidateQueries({ queryKey: ['animals'] })
      qc.invalidateQueries({ queryKey: ['timeline', animalId] })
      nav(`/observations/${o.id}`, { replace: true })
    },
  })
  if (!animalId) {
    if (animals.isLoading) return <Spinner />
    return (
      <div>
        <PageHeader title={t('triage.title')} back="/" />
        <p className="mb-2 font-semibold">{t('record.choose_animal')}</p>
        <div className="space-y-2">{animals.data?.filter((a) => a.status === 'active').map((a) => <AnimalRow key={a.id} a={a} to={`/health-check/${a.id}`} />)}</div>
      </div>
    )
  }
  const a = animals.data?.find((x) => x.id === animalId)
  return (
    <div className="space-y-4">
      <PageHeader title={`${t('triage.title')} · ${a?.name || a?.local_id || ''}`} back={`/animals/${animalId}`} />
      <Notice>{t('limit.not_a_diagnosis')}</Notice>
      <ObservationForm value={obs} onChange={setObs} />
      {m.error && <ErrorNotice error={m.error} />}
      <Button className="w-full" onClick={() => m.mutate()} loading={m.isPending} disabled={!hasObservation(obs)}>{t('triage.submit')}</Button>
    </div>
  )
}

export function ObservationPage() {
  const { id = '' } = useParams()
  const { t } = useI18n()
  const { data, isLoading, error } = useQuery({ queryKey: ['observation', id], queryFn: () => api<Observation>(`/observations/${id}`) })
  if (isLoading) return <Spinner />
  if (error || !data) return <ErrorNotice error={error} />
  return (
    <div className="space-y-4">
      <PageHeader title={t('triage.result')} back={`/animals/${data.animal_id}`} />
      {data.triage && <TriageCard triage={data.triage} />}
      <Link to={`/record?animal=${data.animal_id}&purpose=health`}><Button variant="secondary" icon={Video} className="w-full">{t('home.quick_record')}</Button></Link>
    </div>
  )
}
