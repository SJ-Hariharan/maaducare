/**
 * Regression: RecordingResultPage declared hooks after its loading/error early returns, so the first render
 * (loading) and the second (data) called a different number of hooks and React threw "Rendered more hooks than
 * during the previous render" — the farmer saw a blank page instead of the result. This renders the real
 * loading → loaded transition.
 */
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { render, screen } from '@testing-library/react'
import { MemoryRouter, Route, Routes } from 'react-router-dom'
import { afterEach, describe, expect, it, vi } from 'vitest'
import type { Recording } from '../api/types'
import { I18nProvider } from '../i18n'
import { en } from '../i18n/en'
import { RecordingResultPage } from '../pages/farmer/RecordingResult'

afterEach(() => vi.restoreAllMocks())

const failed: Recording = {
  id: 'r1', animal_id: 'a1', farm_id: 'f1', purpose: 'mobility', status: 'FAILED',
  status_detail: 'processing_error_after_retries', consent_storage: true, consent_research: false,
  observation_id: null, insurance_case_id: null, client_ref: null, submitted_at: null, completed_at: null,
  created_at: '2026-12-07T10:00:00Z', media: [], results: [], jobs: [], animal_name: 'A1', observation: null,
  retry_allowed: true,
}

describe('recording result page', () => {
  it('renders the loaded recording after the loading state without a hooks-order error', async () => {
    localStorage.setItem('mc.lang', 'en')
    const consoleError = vi.spyOn(console, 'error').mockImplementation(() => {})
    vi.spyOn(globalThis, 'fetch').mockImplementation(async () =>
      new Response(JSON.stringify(failed), { status: 200, headers: { 'Content-Type': 'application/json' } }))
    const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } })
    render(
      <QueryClientProvider client={qc}><I18nProvider>
        <MemoryRouter initialEntries={['/recordings/r1']}>
          <Routes><Route path="/recordings/:id" element={<RecordingResultPage />} /></Routes>
        </MemoryRouter>
      </I18nProvider></QueryClientProvider>,
    )
    expect(await screen.findByText(en['result.failed_explain'])).toBeTruthy()
    expect(screen.getByRole('button', { name: en['result.retry_processing'] })).toBeTruthy()
    const hookErrors = consoleError.mock.calls.filter((c) => String(c[0]).includes('hooks'))
    expect(hookErrors).toEqual([])
  })
})
