import { useState } from 'react'
import { useMutation, useQueryClient } from '@tanstack/react-query'
import { createModelCorrection, decideIdentityQuery } from '../api/client'
import type { IdentityQueryOut, ModelRunOut } from '../api/types'
import { useI18n } from '../i18n'
import { Button, Card, ErrorNotice, Field, Input, Notice, Select } from './ui'

export function ModelRunCard({ run, canCorrect = false, canDecide = true, retryAllowed = false, onRetry, onChanged }: { run: ModelRunOut; canCorrect?: boolean; canDecide?: boolean; retryAllowed?: boolean; onRetry?: () => void; onChanged?: () => void }) {
  const { t } = useI18n(); const qc = useQueryClient(); const [note, setNote] = useState(''); const [value, setValue] = useState('')
  const decision = useMutation({ mutationFn: ({ q, d, candidate }: { q: IdentityQueryOut; d: 'confirmed'|'rejected'|'undecided'; candidate?: string }) => decideIdentityQuery(q.id, d, note, candidate), onSuccess: onChanged })
  const correction = useMutation({ mutationFn: () => createModelCorrection(run.id, run.task === 'lameness' && ['no_concern','possible_concern','likely_lame'].includes(value) ? value : Number(value), note), onSuccess: () => { setNote(''); setValue(''); onChanged?.(); void qc.invalidateQueries() } })
  const next = run.next_step ? t(run.next_step) : ''
  const failKey = run.failure_reason ?? 'next.model.error'; const failure = t(failKey) === failKey ? t('next.model.error') : t(failKey)
  const quality = run.quality
  return <Card className="space-y-2" data-testid="model-run-card">
    <div className="flex flex-wrap items-center justify-between gap-2"><h3 className="font-bold">{t(`model.${run.task}`)}</h3><span className="rounded bg-paper px-2 py-1 text-xs font-semibold">{t(`model.status.${run.status}`)}</span></div>
    {run.model && <p className="text-xs text-muted">{run.model.name} · {run.model.version}</p>}
    {quality && <p className="text-sm">{t('model.quality')}: {t(`model.quality.${quality.decision}`)}</p>}
    {run.status === 'ok' && run.task === 'lameness' && typeof run.output?.gait_score === 'number' && <div><p className="text-lg font-bold">{run.output.gait_score} / 5</p><p className="text-sm">{run.output.scale} · {t(`model.category.${run.output.category}`)}</p>{Array.isArray(run.uncertainty?.interval_80) && <p className="text-sm">80%: {run.uncertainty.interval_80[0]}–{run.uncertainty.interval_80[1]}</p>}</div>}
    {run.status === 'ok' && run.task === 'bcs' && typeof run.output?.bcs === 'number' && <div><p className="text-lg font-bold">{run.output.bcs} / 5</p><p className="text-sm">{run.output.scale}</p>{Array.isArray(run.uncertainty?.interval_80) && <p className="text-sm">80%: {run.uncertainty.interval_80[0]}–{run.uncertainty.interval_80[1]}</p>}{run.uncertainty?.out_of_training_range && <Notice tone="warn">{t('model.out_of_training_range')}</Notice>}</div>}
    {['lameness','bcs'].includes(run.task) && run.corrections?.length > 0 && <p className="text-sm font-semibold">{t('model.vet_corrected')}: {(() => { const v = run.corrections[run.corrections.length-1].value; return typeof v === 'string' && v.includes('_') ? t(`model.category.${v}`) : String(v) })()}</p>}
    {run.status === 'abstained' && <Notice tone="warn">{t('model.abstained', { reason: t(`quality.${quality?.reason ?? 'unknown'}`) })} {t('model.re_record')}</Notice>}
    {run.status === 'not_run' && <Notice>{t('model.unavailable')}</Notice>}
    {run.status === 'error' && <><Notice tone="danger">{failure}</Notice>{retryAllowed && onRetry && <Button size="md" variant="secondary" onClick={onRetry}>{t('common.retry')}</Button>}</>}
    {run.identity && <IdentityPanel query={run.identity} canDecide={canDecide} note={note} setNote={setNote} decision={decision} />}
    {run.limitations?.length > 0 && <div><h4 className="text-sm font-semibold">{t('result.limitations')}</h4><ul className="list-disc pl-5 text-xs">{run.limitations.map((x) => <li key={x}>{t(x)}</li>)}</ul></div>}
    {next && <p className="text-sm"><b>{t('result.next_steps')}:</b> {next}</p>}
    {canCorrect && ['lameness','bcs'].includes(run.task) && run.status === 'ok' && <form className="space-y-2 border-t border-line pt-2" onSubmit={(e) => { e.preventDefault(); correction.mutate() }}>
      <h4 className="font-semibold">{t('model.correct_action')}</h4>
      <Field label={t('model.correct_value')}><Select value={value} onChange={(e) => setValue(e.target.value)} required><option value="">{t('common.choose')}</option>{(run.task === 'lameness' ? ['no_concern','possible_concern','likely_lame',...Array.from({length:17},(_,i)=>(1+i*.25).toString())] : Array.from({length:17},(_,i)=>(1+i*.25).toString())).map((x) => <option key={x} value={x}>{x.includes('_') ? t(`model.category.${x}`) : x}</option>)}</Select></Field>
      <Field label={t('model.note')}><Input value={note} onChange={(e) => setNote(e.target.value)} required /></Field><Button size="md" type="submit" loading={correction.isPending} disabled={!value || !note}>{t('model.correct')}</Button>{correction.error && <ErrorNotice error={correction.error} />}</form>}
  </Card>
}

export function IdentityQueryCard({ query, canDecide = true, onChanged }: { query: IdentityQueryOut; canDecide?: boolean; onChanged?: () => void }) {
  const [note, setNote] = useState('')
  const decision = useMutation({ mutationFn: ({ d, candidate }: { d: 'confirmed'|'rejected'|'undecided'; candidate?: string }) => decideIdentityQuery(query.id, d, note, candidate), onSuccess: onChanged })
  const wrapped = { mutate: ({ d, candidate }: { q: IdentityQueryOut; d: 'confirmed'|'rejected'|'undecided'; candidate?: string }) => decision.mutate({ d, candidate }), error: decision.error }
  return <Card><IdentityPanel query={query} canDecide={canDecide} note={note} setNote={setNote} decision={wrapped} /></Card>
}

function IdentityPanel({ query, canDecide, note, setNote, decision }: { query: IdentityQueryOut; canDecide: boolean; note: string; setNote: (s:string)=>void; decision: { mutate: (arg: { q: IdentityQueryOut; d: 'confirmed'|'rejected'|'undecided'; candidate?: string }) => void; error: Error | null } }) {
  const { t } = useI18n()
  return <div className="space-y-2 border-t border-line pt-2"><p className="text-sm font-semibold">{t('model.identity.candidate_review')}</p><p className="text-xs text-muted">{t('model.identity.no_ownership_change')}</p>
    {query.candidates.map((c) => <div key={c.animal_id} className="rounded-xl bg-paper p-2"><p className="font-bold">{c.animal_label}</p><p className="text-sm">{t('model.identity.similarity')}: {Number(c.similarity).toFixed(3)} · {t(`model.identity.band.${c.band}`)}{typeof query.thresholds?.review === 'number' && <> · {t('model.identity.review_threshold')}: {query.thresholds.review.toFixed(3)}</>}</p><div className="flex items-center gap-2 overflow-x-auto"><div className="shrink-0"><p className="text-[10px] text-muted">{t('model.identity.query_photo')}</p>{query.query_media?.thumb_url && <img src={query.query_media.thumb_url} alt={t('model.identity.query_photo')} className="size-20 rounded object-cover"/>}</div>{c.reference_media.map((m) => <div key={m.asset_id} className="shrink-0"><p className="text-[10px] text-muted">{t('model.identity.reference_photo')}</p><img src={m.thumb_url} alt={t('model.identity.reference_photo')} className="size-20 rounded object-cover" /></div>)}</div>{canDecide && <><Field label={t('model.note')}><Input value={note} onChange={(e) => setNote(e.target.value)} /></Field><div className="mt-2 flex flex-wrap gap-1">{(['confirmed','rejected','undecided'] as const).map((d) => <Button key={d} size="md" variant="secondary" onClick={() => decision.mutate({ q: query, d, candidate: c.animal_id })} disabled={!note}>{t(`model.identity.${d}`)}</Button>)}</div></>}</div>)}
    {query.decision !== 'undecided' && <p className="text-sm font-semibold">{t('model.identity.recorded_decision')}: {t(`model.identity.${query.decision}`)}{query.decision_note ? ` · ${query.decision_note}` : ''}</p>}
    {query.candidates.length === 0 && <p className="text-sm">{t(`model.identity.status.${query.status}`)}</p>}
    {decision.error && <ErrorNotice error={decision.error} />}
  </div>
}
