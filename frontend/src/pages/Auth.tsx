import { zodResolver } from '@hookform/resolvers/zod'
import { useState } from 'react'
import { useForm } from 'react-hook-form'
import { Link, useLocation, useNavigate } from 'react-router-dom'
import { z } from 'zod'
import { api } from '../api/client'
import type { User } from '../api/types'
import { Button, ErrorNotice, Field, Input, Notice } from '../components/ui'
import { useAuth } from '../lib/auth'
import { useI18n } from '../i18n'

const phone = z.string().transform((v) => v.replace(/[\s-]/g, '')).refine((v) => /^\+?\d{10,13}$/.test(v), 'invalid_phone')

function LangSwitch() {
  const { lang, setLang } = useI18n()
  return (
    <div className="flex justify-end gap-1 text-sm">
      {(['ta', 'en'] as const).map((l) => (
        <button key={l} onClick={() => setLang(l)} aria-pressed={lang === l}
          className={`rounded-lg px-3 py-1.5 ${lang === l ? 'bg-leaf-600 text-white' : 'text-leaf-700'}`}>
          {l === 'ta' ? 'தமிழ்' : 'English'}
        </button>
      ))}
    </div>
  )
}

function Shell({ children }: { children: React.ReactNode }) {
  const { t } = useI18n()
  return (
    <div className="mx-auto flex min-h-full max-w-md flex-col px-5 py-6">
      <LangSwitch />
      <div className="mb-6 mt-6 flex items-center gap-3">
        <img src="/icons/icon.svg" alt="" className="size-14" />
        <div>
          <h1 className="text-2xl font-extrabold text-leaf-700">{t('app.name')}</h1>
          <p className="text-sm text-muted">{t('app.tagline')}</p>
        </div>
      </div>
      {children}
    </div>
  )
}

/** After signing in again, go back to the page the person was on — only within their own part of the app. */
export function returnPath(path: string, role: User['role']): string {
  const home = role === 'farmer' ? '/' : '/staff'
  if (!path.startsWith('/') || path.startsWith('//') || path === '/' || path.startsWith('/register')) return home
  return (role === 'farmer') === !path.startsWith('/staff') ? path : home
}

export function LoginPage() {
  const { t } = useI18n()
  const { login } = useAuth()
  const nav = useNavigate()
  const loc = useLocation()
  const expired = sessionStorage.getItem('mc.session_expired') === '1'
  const [err, setErr] = useState<unknown>(null)
  const schema = z.object({ phone, password: z.string().min(1) })
  const { register, handleSubmit, formState } = useForm<z.input<typeof schema>>({ resolver: zodResolver(schema) })
  const onSubmit = handleSubmit(async (v) => {
    setErr(null)
    try {
      const r = await api<{ access_token: string; user: User }>('/auth/login', { method: 'POST', body: schema.parse(v) })
      login(r.access_token, r.user)
      sessionStorage.removeItem('mc.session_expired')
      nav(returnPath(loc.pathname + loc.search, r.user.role), { replace: true })
    } catch (e) {
      setErr(e)
    }
  })
  return (
    <Shell>
      <form onSubmit={onSubmit} className="space-y-4" noValidate>
        {expired && <Notice>{t('auth.session_expired')}</Notice>}
        <Field label={t('auth.phone')} error={formState.errors.phone && t(`err.${formState.errors.phone.message}`)}>
          <Input {...register('phone')} type="tel" inputMode="tel" autoComplete="tel" placeholder="98765 43210" />
        </Field>
        <Field label={t('auth.password')}>
          <Input {...register('password')} type="password" autoComplete="current-password" />
        </Field>
        {err != null && <ErrorNotice error={err} />}
        <Button type="submit" className="w-full" loading={formState.isSubmitting}>{t('auth.login')}</Button>
      </form>
      <Link to="/register" className="mt-6 block text-center font-semibold text-leaf-700">{t('auth.no_account')}</Link>
      <p className="mt-8 text-center text-xs text-muted">{t('auth.staff_note')}</p>
    </Shell>
  )
}

export function RegisterPage() {
  const { t, lang } = useI18n()
  const { login } = useAuth()
  const nav = useNavigate()
  const [err, setErr] = useState<unknown>(null)
  const schema = z.object({
    full_name: z.string().trim().min(2),
    phone,
    password: z.string().min(8),
    consent_data_storage: z.literal(true),
    consent_research_use: z.boolean(),
    consent_location: z.boolean(),
  })
  const { register, handleSubmit, formState } = useForm<z.input<typeof schema>>({
    resolver: zodResolver(schema),
    defaultValues: { consent_research_use: false, consent_location: true },
  })
  const onSubmit = handleSubmit(async (v) => {
    setErr(null)
    try {
      const r = await api<{ access_token: string; user: User }>('/auth/register', {
        method: 'POST', body: { ...schema.parse(v), preferred_language: lang },
      })
      login(r.access_token, r.user)
      nav('/farms/new?first=1', { replace: true })
    } catch (e) {
      setErr(e)
    }
  })
  const e = formState.errors
  return (
    <Shell>
      <form onSubmit={onSubmit} className="space-y-4" noValidate>
        <Field label={t('auth.name')} error={e.full_name && t('err.validation_error')}>
          <Input {...register('full_name')} autoComplete="name" />
        </Field>
        <Field label={t('auth.phone')} error={e.phone && t('err.invalid_phone')}>
          <Input {...register('phone')} type="tel" inputMode="tel" autoComplete="tel" />
        </Field>
        <Field label={t('auth.password')} hint={t('auth.password_hint')} error={e.password && t('auth.password_hint')}>
          <Input {...register('password')} type="password" autoComplete="new-password" />
        </Field>
        <fieldset className="space-y-3 rounded-2xl border border-line bg-white p-4">
          <legend className="px-1 text-sm font-bold">{t('auth.consent_title')}</legend>
          <label className="flex gap-3 text-sm">
            <input type="checkbox" {...register('consent_data_storage')} className="mt-1 size-5 shrink-0 accent-leaf-600" />
            <span>{t('auth.consent_storage')}</span>
          </label>
          {e.consent_data_storage && <p role="alert" className="text-sm text-clay-700">{t('err.consent_storage_required')}</p>}
          <label className="flex gap-3 text-sm">
            <input type="checkbox" {...register('consent_location')} className="mt-1 size-5 shrink-0 accent-leaf-600" />
            <span>{t('auth.consent_location')}</span>
          </label>
          <label className="flex gap-3 text-sm">
            <input type="checkbox" {...register('consent_research_use')} className="mt-1 size-5 shrink-0 accent-leaf-600" />
            <span>{t('auth.consent_research')}</span>
          </label>
        </fieldset>
        {err != null && <ErrorNotice error={err} />}
        <Button type="submit" className="w-full" loading={formState.isSubmitting}>{t('auth.register')}</Button>
      </form>
      <Link to="/login" className="mt-6 block text-center font-semibold text-leaf-700">{t('auth.have_account')}</Link>
    </Shell>
  )
}
