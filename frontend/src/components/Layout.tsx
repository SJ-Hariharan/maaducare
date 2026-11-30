import clsx from 'clsx'
import { useQuery } from '@tanstack/react-query'
import {
  Bell, ClipboardList, Flag, Gauge, Home, LogOut, Menu, PawPrint, ScrollText, ShieldCheck, SunMedium, Tractor, Video, Wrench,
} from 'lucide-react'
import { useEffect, useState, type ReactNode } from 'react'
import { Link, NavLink, Outlet } from 'react-router-dom'
import { api, connectivity } from '../api/client'
import { useAuth } from '../lib/auth'
import { useI18n } from '../i18n'

function useOnline() {
  const [online, setOnline] = useState(navigator.onLine)
  useEffect(() => {
    const on = () => setOnline(true)
    const off = () => setOnline(false)
    window.addEventListener('online', on)
    window.addEventListener('offline', off)
    connectivity.addEventListener('online', on) // a request reached the server
    connectivity.addEventListener('offline', off)
    return () => {
      window.removeEventListener('online', on)
      window.removeEventListener('offline', off)
      connectivity.removeEventListener('online', on)
      connectivity.removeEventListener('offline', off)
    }
  }, [])
  return online
}

function useUnread() {
  return useQuery({
    queryKey: ['unread'],
    queryFn: () => api<{ unread: number }>('/notifications/unread-count'),
    refetchInterval: 30000,
  }).data?.unread ?? 0
}

export function OfflineBanner() {
  const online = useOnline()
  const { t } = useI18n()
  if (online) return null
  return <div role="status" className="bg-turmeric-100 px-4 py-2 text-center text-sm text-turmeric-700">{t('common.offline')}</div>
}

export function FarmerLayout() {
  const { t } = useI18n()
  const unread = useUnread()
  const items = [
    { to: '/', icon: Home, label: t('nav.home'), end: true },
    { to: '/animals', icon: PawPrint, label: t('nav.animals') },
    { to: '/record', icon: Video, label: t('nav.record'), primary: true },
    { to: '/environment', icon: SunMedium, label: t('nav.alerts') },
    { to: '/more', icon: Menu, label: t('nav.more'), badge: unread },
  ]
  return (
    <div className="mx-auto flex min-h-full max-w-xl flex-col">
      <OfflineBanner />
      <div className="flex items-center justify-between px-4 pt-3">
        <Link to="/" className="text-lg font-extrabold text-leaf-700">{t('app.name')}</Link>
        <Link to="/notifications" className="relative rounded-full p-2" aria-label={t('notif.title')}>
          <Bell className="size-6" />
          {unread > 0 && (
            <span className="absolute right-0.5 top-0.5 min-w-5 rounded-full bg-clay-600 px-1 text-center text-xs font-bold text-white">{unread}</span>
          )}
        </Link>
      </div>
      <main className="flex-1 px-4 pb-28 pt-2">
        <Outlet />
      </main>
      <nav className="safe-bottom fixed inset-x-0 bottom-0 z-20 border-t border-line bg-white/95 backdrop-blur">
        <ul className="mx-auto grid max-w-xl grid-cols-5">
          {items.map((it) => (
            <li key={it.to}>
              <NavLink
                to={it.to}
                end={it.end}
                className={({ isActive }) =>
                  clsx('flex min-h-16 flex-col items-center justify-center gap-0.5 text-[11px] font-medium',
                    isActive ? 'text-leaf-700' : 'text-muted')}
              >
                {it.primary ? (
                  <span className="-mt-6 flex size-14 items-center justify-center rounded-full bg-leaf-600 text-white shadow-lg ring-4 ring-paper">
                    <it.icon className="size-7" aria-hidden />
                  </span>
                ) : (
                  <span className="relative">
                    <it.icon className="size-6" aria-hidden />
                    {!!it.badge && <span className="absolute -right-1 -top-1 size-2.5 rounded-full bg-clay-600" />}
                  </span>
                )}
                <span className="leading-tight">{it.label}</span>
              </NavLink>
            </li>
          ))}
        </ul>
      </nav>
    </div>
  )
}

export function StaffLayout() {
  const { t } = useI18n()
  const { user, signOut } = useAuth()
  const [open, setOpen] = useState(false)
  const role = user?.role
  const links: { to: string; icon: typeof Home; label: string; show: boolean }[] = [
    { to: '/staff', icon: Gauge, label: t('staff.dashboard'), show: true },
    { to: '/staff/cases', icon: ClipboardList, label: t('staff.cases'), show: role === 'insurer' || role === 'platform_admin' },
    { to: '/staff/flags', icon: Flag, label: t('staff.flags'), show: role === 'insurer' || role === 'platform_admin' },
    { to: '/staff/farms', icon: Tractor, label: t('staff.farms'), show: true },
    { to: '/staff/audit', icon: ScrollText, label: t('staff.audit'), show: role === 'platform_admin' || role === 'coop_admin' },
    { to: '/staff/jobs', icon: Wrench, label: t('staff.jobs'), show: role === 'platform_admin' },
    { to: '/staff/privacy', icon: ShieldCheck, label: t('staff.privacy'), show: role === 'platform_admin' },
    { to: '/notifications', icon: Bell, label: t('notif.title'), show: true },
  ]
  return (
    <div className="flex min-h-full">
      <aside className={clsx('fixed inset-y-0 left-0 z-30 w-64 border-r border-line bg-white p-4 transition-transform md:static md:translate-x-0',
        open ? 'translate-x-0' : '-translate-x-full')}>
        <div className="mb-6">
          <div className="text-lg font-extrabold text-leaf-700">{t('app.name')}</div>
          <div className="text-xs text-muted">{user?.full_name} · {user?.role}{user?.organisation && ` · ${user.organisation.name}`}</div>
        </div>
        <nav className="space-y-1">
          {links.filter((l) => l.show).map((l) => (
            <NavLink key={l.to} to={l.to} end={l.to === '/staff'} onClick={() => setOpen(false)}
              className={({ isActive }) => clsx('flex items-center gap-3 rounded-lg px-3 py-2 text-sm font-medium',
                isActive ? 'bg-leaf-50 text-leaf-700' : 'text-ink hover:bg-paper')}>
              <l.icon className="size-4" aria-hidden />{l.label}
            </NavLink>
          ))}
        </nav>
        <button onClick={() => void signOut()} className="mt-8 flex min-h-11 items-center gap-2 px-3 text-sm text-muted"><LogOut className="size-4" />{t('auth.logout')}</button>
      </aside>
      <div className="min-w-0 flex-1">
        <OfflineBanner />
        <div className="flex items-center gap-2 border-b border-line bg-white px-4 py-2 md:hidden">
          <button onClick={() => setOpen(!open)} aria-label="menu" className="p-2"><Menu className="size-5" /></button>
          <span className="font-bold text-leaf-700">{t('app.name')}</span>
        </div>
        <main className="mx-auto max-w-6xl p-4 md:p-6"><Outlet /></main>
      </div>
    </div>
  )
}

export function SectionTitle({ children, action }: { children: ReactNode; action?: ReactNode }) {
  return (
    <div className="mb-2 mt-6 flex items-center justify-between">
      <h2 className="text-base font-bold">{children}</h2>
      {action}
    </div>
  )
}
