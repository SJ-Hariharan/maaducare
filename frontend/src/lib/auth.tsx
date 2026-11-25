import { createContext, useCallback, useContext, useEffect, useState, type ReactNode } from 'react'
import { api, setUnauthorizedHandler, tokenStore } from '../api/client'
import type { User } from '../api/types'
import { useI18n } from '../i18n'

interface AuthCtx {
  user: User | null
  loading: boolean
  login: (token: string, user: User) => void
  logout: () => void
  refresh: () => Promise<void>
}

const Ctx = createContext<AuthCtx>(null as unknown as AuthCtx)

export function AuthProvider({ children }: { children: ReactNode }) {
  const [user, setUser] = useState<User | null>(null)
  const [loading, setLoading] = useState(!!tokenStore.get())
  const { setLang } = useI18n()

  const logout = useCallback(() => {
    tokenStore.clear()
    setUser(null)
  }, [])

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
    setUnauthorizedHandler(logout)
    void refresh()
  }, [logout, refresh])

  const login = (token: string, u: User) => {
    tokenStore.set(token)
    setUser(u)
    setLang(u.preferred_language)
  }
  return <Ctx.Provider value={{ user, loading, login, logout, refresh }}>{children}</Ctx.Provider>
}

export const useAuth = () => useContext(Ctx)
export const isStaff = (u: User | null) => !!u && u.role !== 'farmer'
