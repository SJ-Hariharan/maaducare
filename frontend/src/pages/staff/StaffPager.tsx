import { Button } from '../../components/ui'
import { useI18n } from '../../i18n'

export function StaffPager({ offset, limit, count, onPage }: {
  offset: number; limit: number; count: number; onPage: (offset: number) => void
}) {
  const { t } = useI18n()
  if (offset === 0 && count < limit) return null
  return <nav aria-label={t('staff.pagination')} className="mt-3 flex items-center justify-between">
    <Button size="md" variant="secondary" disabled={offset === 0} onClick={() => onPage(Math.max(0, offset - limit))}>{t('staff.page_previous')}</Button>
    <span className="text-xs text-muted">{t('staff.page_number', { n: Math.floor(offset / limit) + 1 })}</span>
    <Button size="md" variant="secondary" disabled={count < limit} onClick={() => onPage(offset + limit)}>{t('staff.page_next')}</Button>
  </nav>
}
