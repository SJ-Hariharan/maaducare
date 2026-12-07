import { useQueryClient } from '@tanstack/react-query'
import { createContext, useCallback, useContext, useEffect, useRef, useState, type ReactNode } from 'react'
import { api, setUnauthorizedHandler, tokenStore } from '../api/client'
import type { User } from '../api/types'
import { useI18n } from '../i18n'
import { drafts } from './drafts'

interface AuthCtx {
  user: User | null
  loading: boolean
  login: (token: string, user: User) => void
  logout: () => void
  /** Logout initiated by the person: warns first when this account has unsent recordings on the phone. */
  signOut: () => Promise<void>
  refresh: () => Promise<void>
}

const Ctx = createContext<AuthCtx>(null as unknown as AuthCtx)

export function AuthProvider({ children }: { children: ReactNode }) {
  const [user, setUser] = useState<User | null>(null)
  const [loading, setLoading] = useState(!!tokenStore.get())
  const { setLang, t } = useI18n()
  const qc = useQueryClient()
  const userRef = useRef<User | null>(null)
  userRef.current = user

  const logout = useCallback(() => {
    tokenStore.clear()
    setUser(null)
    qc.clear() // never show the previous account's cached records to the next person on a shared phone
  }, [qc])

  const signOut = useCallback(async () => {
    const u = userRef.current
    const pending = u ? await drafts.forUser(u.id).catch(() => []) : []
    if (pending.length && !window.confirm(t('auth.logout_pending_drafts', { n: pending.length }))) return
    logout()
  }, [logout, t])

  const refresh = useCallback(async () => {
    if (!tokenStore.get()) return setLoading(false)
    try {
      const u = await api<User>('/auth/me')
      setUser(u)
      setLang(u.preferred_language)
    } catch (e) {
      if ((e as { status?: number }).status === 401) logout()
    } finally {
      setLoading(false)
    }
  }, [logout, setLang])

  useEffect(() => {
    // A 401 on a signed-in request means the session expired or was revoked: remember it so the sign-in page can
    // say so and send the person back to the page they were on (drafts stay on the phone).
    setUnauthorizedHandler(() => { sessionStorage.setItem('mc.session_expired', '1'); logout() })
    void refresh()
  }, [logout, refresh])

  const login = (token: string, u: User) => {
    qc.clear()
    tokenStore.set(token)
    setUser(u)
    setLang(u.preferred_language)
  }
  return <Ctx.Provider value={{ user, loading, login, logout, signOut, refresh }}>{children}</Ctx.Provider>
}

export const useAuth = () => useContext(Ctx)
export const isStaff = (u: User | null) => !!u && u.role !== 'farmer'
