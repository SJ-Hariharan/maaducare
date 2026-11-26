import { createContext, useCallback, useContext, useEffect, useState, type ReactNode } from 'react'
import { en, type MsgKey } from './en'
import { ta } from './ta'

export type Lang = 'ta' | 'en'
const DICTS: Record<Lang, Partial<Record<MsgKey, string>>> = { en, ta }
const LANG_KEY = 'mc.lang'

export function translate(lang: Lang, key: string, params?: Record<string, unknown>): string {
  const raw = DICTS[lang][key as MsgKey] ?? en[key as MsgKey] ?? key
  return params ? raw.replace(/\{(\w+)\}/g, (_, k) => (params[k] ?? '').toString()) : raw
}

interface I18nCtx {
  lang: Lang
  setLang: (l: Lang) => void
  t: (key: string, params?: Record<string, unknown>) => string
}

const Ctx = createContext<I18nCtx>({ lang: 'ta', setLang: () => {}, t: (k) => k })

export function I18nProvider({ children }: { children: ReactNode }) {
  const [lang, setLangState] = useState<Lang>(() => (localStorage.getItem(LANG_KEY) as Lang) || 'ta')
  const setLang = useCallback((l: Lang) => {
    localStorage.setItem(LANG_KEY, l)
    document.documentElement.lang = l
    setLangState(l)
  }, [])
  useEffect(() => { document.documentElement.lang = lang }, [lang]) // also on first load / login screen
  const t = useCallback((k: string, p?: Record<string, unknown>) => translate(lang, k, p), [lang])
  return <Ctx.Provider value={{ lang, setLang, t }}>{children}</Ctx.Provider>
}

export const useI18n = () => useContext(Ctx)
