import { ErrorNotice, Notice } from '../../components/ui'
import { useI18n } from '../../i18n'

export function StaffResourceError({ error }: { error: unknown }) {
  const { t } = useI18n()
  const status = (error as { status?: number })?.status
  if (status === 403 || status === 404) return <Notice tone="warn">{t('staff.no_longer_shared')}</Notice>
  return <ErrorNotice error={error} />
}
