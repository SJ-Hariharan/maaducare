import clsx from 'clsx'
import { AlertTriangle, CheckCircle2, Info, Loader2, ShieldAlert, type LucideIcon } from 'lucide-react'
import { forwardRef, type ButtonHTMLAttributes, type InputHTMLAttributes, type ReactNode, type SelectHTMLAttributes } from 'react'
import { Link } from 'react-router-dom'
import type { RiskLevel, TriageLevel } from '../api/types'
import { useI18n } from '../i18n'

type Variant = 'primary' | 'secondary' | 'ghost' | 'danger'
const VARIANTS: Record<Variant, string> = {
  primary: 'bg-leaf-600 text-white hover:bg-leaf-700 active:bg-leaf-800 disabled:bg-leaf-600/50',
  secondary: 'bg-white text-leaf-700 border border-leaf-600/40 hover:bg-leaf-50 disabled:opacity-50',
  ghost: 'text-leaf-700 hover:bg-leaf-50 disabled:opacity-50',
  danger: 'bg-clay-600 text-white hover:bg-clay-700 disabled:opacity-50',
}

export function Button({
  variant = 'primary', icon: Icon, loading, className, children, size = 'lg', ...rest
}: ButtonHTMLAttributes<HTMLButtonElement> & { variant?: Variant; icon?: LucideIcon; loading?: boolean; size?: 'md' | 'lg' }) {
  return (
    <button
      {...rest}
      disabled={rest.disabled || loading}
      className={clsx(
        'inline-flex items-center justify-center gap-2 rounded-xl font-semibold transition-colors',
        size === 'lg' ? 'min-h-12 px-5 text-base' : 'min-h-10 px-3 text-sm',
        VARIANTS[variant], className,
      )}
    >
      {loading ? <Loader2 className="size-5 animate-spin" aria-hidden /> : Icon && <Icon className="size-5" aria-hidden />}
      {children}
    </button>
  )
}

export function Card({ children, className, as = 'div', 'data-testid': testId }: { children: ReactNode; className?: string; as?: 'div' | 'section'; 'data-testid'?: string }) {
  const C = as
  return <C data-testid={testId} className={clsx('rounded-2xl border border-line bg-white p-4 shadow-[0_1px_0_rgba(0,0,0,0.03)]', className)}>{children}</C>
}

export function PageHeader({ title, back, action }: { title: string; back?: string; action?: ReactNode }) {
  const { t } = useI18n()
  return (
    <header className="mb-4 flex items-center gap-2">
      {back && (
        <Link to={back} className="-ml-2 rounded-lg px-2 py-2 text-leaf-700" aria-label={t('common.back')}>
          ←
        </Link>
      )}
      <h1 className="flex-1 text-xl font-bold leading-tight">{title}</h1>
      {action}
    </header>
  )
}

export function Field({ label, hint, error, children }: { label: string; hint?: string; error?: string; children: ReactNode }) {
  return (
    <label className="block">
      <span className="mb-1 block text-sm font-semibold">{label}</span>
      {children}
      {hint && !error && <span className="mt-1 block text-xs text-muted">{hint}</span>}
      {error && <span role="alert" className="mt-1 block text-sm text-clay-700">{error}</span>}
    </label>
  )
}

const inputCls = 'block w-full min-h-12 rounded-xl border border-line bg-white px-3 text-base focus:border-leaf-600'
// forwardRef is required: react-hook-form's register() passes a ref to read the value.
export const Input = forwardRef<HTMLInputElement, InputHTMLAttributes<HTMLInputElement>>((p, ref) => (
  <input ref={ref} {...p} className={clsx(inputCls, p.className)} />
))
Input.displayName = 'Input'
export const Select = forwardRef<HTMLSelectElement, SelectHTMLAttributes<HTMLSelectElement>>((p, ref) => (
  <select ref={ref} {...p} className={clsx(inputCls, p.className)} />
))
Select.displayName = 'Select'

export function Spinner({ label }: { label?: string }) {
  const { t } = useI18n()
  return (
    <div className="flex items-center justify-center gap-2 py-8 text-muted" role="status">
      <Loader2 className="size-5 animate-spin" aria-hidden /> {label ?? t('common.loading')}
    </div>
  )
}

export function Empty({ icon: Icon = Info, children, action }: { icon?: LucideIcon; children: ReactNode; action?: ReactNode }) {
  return (
    <div className="flex flex-col items-center gap-3 rounded-2xl border border-dashed border-line px-6 py-10 text-center text-muted">
      <Icon className="size-8" aria-hidden />
      <div>{children}</div>
      {action}
    </div>
  )
}

export function Notice({ tone = 'info', children, className }: { tone?: 'info' | 'warn' | 'danger' | 'ok'; children: ReactNode; className?: string }) {
  const map = {
    info: ['bg-sky-100 text-sky-700', Info],
    warn: ['bg-turmeric-100 text-turmeric-700', AlertTriangle],
    danger: ['bg-clay-100 text-clay-700', ShieldAlert],
    ok: ['bg-leaf-50 text-leaf-700', CheckCircle2],
  } as const
  const [cls, Icon] = map[tone]
  return (
    <div className={clsx('flex gap-2 rounded-xl px-3 py-2 text-sm', cls, className)} role={tone === 'danger' ? 'alert' : undefined}>
      <Icon className="mt-0.5 size-4 shrink-0" aria-hidden />
      <div>{children}</div>
    </div>
  )
}

export function ErrorNotice({ error, onRetry }: { error: unknown; onRetry?: () => void }) {
  const { t } = useI18n()
  const code = (error as { code?: string })?.code ?? 'common.error'
  const msg = t(`err.${code}`) !== `err.${code}` ? t(`err.${code}`) : t('common.error')
  return (
    <Notice tone="danger">
      {msg}
      {onRetry && (
        <button className="ml-2 font-semibold underline" onClick={onRetry}>
          {t('common.retry')}
        </button>
      )}
    </Notice>
  )
}

const TRIAGE_STYLE: Record<TriageLevel, string> = {
  monitor: 'bg-leaf-50 text-leaf-700 border-leaf-600/30',
  contact_vet: 'bg-turmeric-100 text-turmeric-700 border-turmeric-500/40',
  urgent: 'bg-clay-100 text-clay-700 border-clay-600/40',
}
export function TriageBadge({ level }: { level: TriageLevel }) {
  const { t } = useI18n()
  return <span className={clsx('rounded-full border px-2 py-0.5 text-xs font-semibold', TRIAGE_STYLE[level])}>{t(`triage.${level}`)}</span>
}

export const RISK_STYLE: Record<RiskLevel, string> = {
  low: 'bg-leaf-50 text-leaf-700 border-leaf-600/30',
  elevated: 'bg-turmeric-100 text-turmeric-700 border-turmeric-500/40',
  high: 'bg-clay-100 text-clay-700 border-clay-600/40',
  severe: 'bg-clay-600 text-white border-clay-700',
}
export function RiskBadge({ level }: { level: RiskLevel }) {
  const { t } = useI18n()
  return <span className={clsx('rounded-full border px-2 py-0.5 text-xs font-semibold', RISK_STYLE[level])}>{t(`heat.level.${level}`)}</span>
}

export function DemoTag() {
  const { t } = useI18n()
  return <span className="rounded bg-turmeric-100 px-1.5 py-0.5 text-[11px] font-bold uppercase tracking-wide text-turmeric-700">{t('common.demo')}</span>
}

export function Choice<T extends string>({
  options, value, onChange, labelFor, name,
}: { options: readonly T[]; value: T | null | undefined; onChange: (v: T | null) => void; labelFor: (v: T) => string; name: string }) {
  return (
    <div role="radiogroup" aria-label={name} className="flex flex-wrap gap-2">
      {options.map((o) => (
        <button
          type="button"
          role="radio"
          aria-checked={value === o}
          key={o}
          onClick={() => onChange(value === o ? null : o)}
          className={clsx(
            'min-h-11 rounded-xl border px-3 text-sm font-medium',
            value === o ? 'border-leaf-600 bg-leaf-600 text-white' : 'border-line bg-white text-ink',
          )}
        >
          {labelFor(o)}
        </button>
      ))}
    </div>
  )
}
