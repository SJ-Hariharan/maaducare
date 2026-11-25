import { render, screen } from '@testing-library/react'
import { describe, expect, it } from 'vitest'
import { StatusTracker } from '../components/StatusTracker'
import { I18nProvider } from '../i18n'

describe('StatusTracker', () => {
  it('shows the backend status text, not a fake animation', () => {
    localStorage.setItem('mc.lang', 'en')
    render(<I18nProvider><StatusTracker status="QUEUED" detail="waiting_for_worker" /></I18nProvider>)
    expect(screen.getByText('Received – waiting to check')).toBeInTheDocument()
    expect(screen.getByText('Saved safely. Checking will start shortly.')).toBeInTheDocument()
  })
  it('marks failure on the last step', () => {
    localStorage.setItem('mc.lang', 'en')
    render(<I18nProvider><StatusTracker status="FAILED" /></I18nProvider>)
    expect(screen.getByText('Could not process')).toBeInTheDocument()
  })
})
