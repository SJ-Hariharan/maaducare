import { describe, expect, it } from 'vitest'
import { returnPath } from '../pages/Auth'

describe('return to place after the session expired', () => {
  it('returns staff to staff pages and farmers to farmer pages only', () => {
    expect(returnPath('/staff/cases/abc?tab=flags', 'insurer')).toBe('/staff/cases/abc?tab=flags')
    expect(returnPath('/animals/123', 'farmer')).toBe('/animals/123')
    expect(returnPath('/staff/audit', 'farmer')).toBe('/')          // another person on a shared phone
    expect(returnPath('/animals/123', 'vet')).toBe('/staff')
    expect(returnPath('/', 'vet')).toBe('/staff')
    expect(returnPath('/register', 'farmer')).toBe('/')
    expect(returnPath('//evil.example/x', 'farmer')).toBe('/')      // never an off-site redirect
  })
})
