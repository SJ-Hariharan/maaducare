import type { ObservationFields } from '../api/types'
import { useI18n } from '../i18n'
import { Choice, Field, Input } from './ui'

export const OBS_OPTIONS = {
  appetite: ['normal', 'reduced', 'not_eating'],
  milk_yield_change: ['none', 'slight_drop', 'sharp_drop', 'not_milking'],
  behaviour: ['normal', 'dull', 'restless', 'down_unable_to_rise'],
  udder_swelling: ['none', 'one_quarter', 'multiple', 'hard_hot_painful'],
  milk_appearance: ['normal', 'clots_flakes', 'watery', 'blood', 'pus'],
  gait: ['normal', 'uneven', 'limping', 'severe_limp', 'cannot_walk'],
  wounds: ['none', 'minor', 'deep_or_bleeding'],
  discharge: ['none', 'nasal', 'eye', 'vaginal', 'foul_smelling'],
  skin_coat: ['normal', 'lumps_nodules', 'hair_loss', 'ticks'],
  breathing: ['normal', 'fast', 'laboured'],
} as const

type Key = keyof typeof OBS_OPTIONS

export function hasObservation(o: ObservationFields | undefined) {
  return !!o && Object.values(o).some((v) => v !== null && v !== undefined && v !== '')
}

/** Every question is optional; an unanswered question is "not reported", which differs from "normal". */
export function ObservationForm({ value, onChange, keys }: { value: ObservationFields; onChange: (v: ObservationFields) => void; keys?: Key[] }) {
  const { t } = useI18n()
  const shown = keys ?? (Object.keys(OBS_OPTIONS) as Key[])
  return (
    <div className="space-y-5">
      {shown.map((k) => (
        <fieldset key={k}>
          <legend className="mb-2 text-sm font-semibold">{t(`obs.${k}`)}</legend>
          <Choice name={t(`obs.${k}`)} options={OBS_OPTIONS[k]} value={(value[k] as string) ?? null}
            onChange={(v) => onChange({ ...value, [k]: v })} labelFor={(o) => t(`obs.${k}.${o}`)} />
        </fieldset>
      ))}
      <Field label={t('obs.temperature_c')} hint={t('obs.temperature_hint')}>
        <Input type="number" inputMode="decimal" step="0.1" min={30} max={45} value={value.temperature_c ?? ''}
          onChange={(e) => onChange({ ...value, temperature_c: e.target.value === '' ? null : Number(e.target.value) })} />
      </Field>
      <Field label={t('obs.notes')}>
        <textarea value={value.notes ?? ''} maxLength={2000} rows={2}
          onChange={(e) => onChange({ ...value, notes: e.target.value || null })}
          className="block w-full rounded-xl border border-line bg-white p-3" />
      </Field>
    </div>
  )
}
