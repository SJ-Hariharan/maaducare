import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { render, screen } from '@testing-library/react'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { I18nProvider } from '../i18n'
import { en } from '../i18n/en'
import { ta } from '../i18n/ta'
import { PrivacyNoticeCard } from '../pages/farmer/Privacy'

afterEach(() => vi.restoreAllMocks())

function withProviders(node: React.ReactNode) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  return <QueryClientProvider client={qc}><I18nProvider>{node}</I18nProvider></QueryClientProvider>
}

describe('privacy notice', () => {
  it('shows the draft warning and "not published" instead of invented contacts', async () => {
    localStorage.setItem('mc.lang', 'en')
    vi.spyOn(globalThis, 'fetch').mockImplementation(async (input) => {
      const url = String(input)
      const body = url.endsWith('/privacy/notice')
        ? { notice_version: '2026-11-v1', reviewed: false, data_fiduciary: null,
            contact: { name: null, phone: null, email: null }, purposes: [{ id: 'data_storage', required: true }] }
        : []
      return new Response(JSON.stringify(body), { status: 200, headers: { 'Content-Type': 'application/json' } })
    })
    render(withProviders(<PrivacyNoticeCard />))
    expect(await screen.findByText(en['privacy.notice_not_reviewed'])).toBeTruthy()
    expect(screen.getAllByText(en['privacy.not_published']).length).toBe(2)
    expect(screen.getByText(en['privacy.purpose.data_storage'])).toBeTruthy()
  })

  it('has Tamil for every privacy and sandbox-outcome string', () => {
    const keys = Object.keys(en).filter((k) => k.startsWith('privacy.') || k.startsWith('staff.privacy') ||
      k.startsWith('staff.holds') || k === 'status.video_too_short')
    expect(keys.length).toBeGreaterThan(60)
    for (const k of keys) expect(ta[k as keyof typeof en], k).not.toBe(en[k as keyof typeof en])
  })
})
