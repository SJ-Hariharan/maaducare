import { render } from '@testing-library/react'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { I18nProvider } from '../i18n'
import { en } from '../i18n/en'
import { ta } from '../i18n/ta'
import { drafts, type Draft } from '../lib/drafts'

const d = (id: string, userId?: string): Draft => ({
  id, userId, animalId: 'a', animalLabel: 'A1', purpose: 'mobility', consentResearch: false, files: [], updatedAt: '',
})

afterEach(() => vi.restoreAllMocks())

describe('drafts on a shared phone', () => {
  it('only returns the signed-in account\'s drafts (legacy drafts without an owner stay visible)', async () => {
    vi.spyOn(drafts, 'all').mockResolvedValue([d('1', 'u1'), d('2', 'u2'), d('3')])
    expect((await drafts.forUser('u1')).map((x) => x.id)).toEqual(['1', '3'])
    expect((await drafts.forUser('u2')).map((x) => x.id)).toEqual(['2', '3'])
  })
})

describe('page language', () => {
  it('sets <html lang> from the saved language on first render, not only when changed', () => {
    localStorage.setItem('mc.lang', 'en')
    document.documentElement.lang = 'ta'
    render(<I18nProvider><span /></I18nProvider>)
    expect(document.documentElement.lang).toBe('en')
  })
})

describe('translations for new review-fix strings', () => {
  it('has Tamil for every key added in the 2026-11-26 review', () => {
    const keys = ['settings.scope.health_write', 'vet.read_only_grant', 'result.failed_explain', 'err.case_already_decided',
      'auth.logout_pending_drafts', 'settings.sign_out_everywhere'] as const
    for (const k of keys) {
      expect(en[k]).toBeTruthy()
      expect(ta[k]).toBeTruthy()
      expect(ta[k]).not.toBe(en[k])
    }
  })
})

describe('offline banner', () => {
  it('follows real API reachability even when navigator.onLine is wrong', async () => {
    const { act, screen } = await import('@testing-library/react')
    const { connectivity } = await import('../api/client')
    const { OfflineBanner } = await import('../components/Layout')
    localStorage.setItem('mc.lang', 'en')
    vi.spyOn(navigator, 'onLine', 'get').mockReturnValue(false)
    render(<I18nProvider><OfflineBanner /></I18nProvider>)
    expect(screen.getByRole('status')).toBeInTheDocument()
    act(() => { connectivity.dispatchEvent(new Event('online')) })
    expect(screen.queryByRole('status')).toBeNull()
    act(() => { connectivity.dispatchEvent(new Event('offline')) })
    expect(screen.getByRole('status')).toBeInTheDocument()
  }, 20_000) // dynamic imports of the app modules exceeded the 5 s default on a loaded machine
})
