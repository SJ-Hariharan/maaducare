import clsx from 'clsx'
import { Check, Loader2, X } from 'lucide-react'
import type { RecordingStatus } from '../api/types'
import { useI18n } from '../i18n'

/** Shows the REAL backend state as steps — never an animation detached from the server status. */
export function StatusTracker({ status, detail }: { status: RecordingStatus; detail?: string | null }) {
  const code = detail?.split(':')[0]  // e.g. "video_unreadable:no_video_stream" → "video_unreadable"
  const { t } = useI18n()
  const order: Record<RecordingStatus, number> = {
    PENDING: 0, UPLOADING: 0, QUEUED: 2, RETRYABLE: 2, PROCESSING: 3, COMPLETED: 4, INCONCLUSIVE: 4, FAILED: 4,
  }
  const pos = order[status]
  const steps = [
    { key: 'sent', at: 1 },
    { key: 'received', at: 2 },
    { key: 'checking', at: 3 },
    { key: 'result', at: 4 },
  ]
  const failed = status === 'FAILED'
  return (
    <div>
      <ol className="flex items-start justify-between gap-1" aria-label={t('status.steps')}>
        {steps.map((s, i) => {
          const done = pos > s.at || (pos === s.at && s.at === 4 && !failed) || (pos >= 2 && s.at <= 2)
          const active = !done && (pos === s.at || (s.at === 1 && pos === 0))
          const isFail = failed && s.at === 4
          return (
            <li key={s.key} className="flex flex-1 flex-col items-center text-center text-xs">
              <div className="flex w-full items-center">
                <div className={clsx('h-0.5 flex-1', i === 0 ? 'invisible' : done || active ? 'bg-leaf-600' : 'bg-line')} />
                <span className={clsx('flex size-8 items-center justify-center rounded-full border-2',
                  isFail ? 'border-clay-600 bg-clay-600 text-white' : done ? 'border-leaf-600 bg-leaf-600 text-white'
                    : active ? 'border-leaf-600 text-leaf-700' : 'border-line text-muted')}>
                  {isFail ? <X className="size-4" /> : done ? <Check className="size-4" /> : active ? <Loader2 className="size-4 animate-spin" /> : i + 1}
                </span>
                <div className={clsx('h-0.5 flex-1', i === steps.length - 1 ? 'invisible' : done ? 'bg-leaf-600' : 'bg-line')} />
              </div>
              <span className="mt-1 leading-tight text-muted">{t(`status.step.${s.key}`)}</span>
            </li>
          )
        })}
      </ol>
      <p className="mt-3 text-center font-semibold" aria-live="polite">{t(`status.${status}`)}</p>
      {code && t(`status.${code}`) !== `status.${code}` && <p className="text-center text-sm text-muted">{t(`status.${code}`)}</p>}
    </div>
  )
}
