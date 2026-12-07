import { render, screen } from '@testing-library/react'
import { describe, expect, it } from 'vitest'
import { I18nProvider } from '../i18n'
import { StaffResourceError } from '../pages/staff/StaffResourceError'

describe('staff resource access errors', () => {
  it('explains when a record is no longer shared', () => {
    localStorage.setItem('mc.lang', 'en')
    render(<I18nProvider><StaffResourceError error={{ status: 404, code: 'animal_not_found' }} /></I18nProvider>)
    expect(screen.getByText(/no longer shared with your organisation/i)).toBeInTheDocument()
  })
})
