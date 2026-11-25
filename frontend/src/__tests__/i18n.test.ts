import { describe, expect, it } from 'vitest'
import { en } from '../i18n/en'
import { ta } from '../i18n/ta'
import { translate } from '../i18n'

describe('i18n', () => {
  it('Tamil covers every English key', () => {
    const missing = Object.keys(en).filter((k) => !(k in ta))
    expect(missing).toEqual([])
  })
  it('placeholders match between languages', () => {
    const ph = (s: string) => (s.match(/\{\w+\}/g) ?? []).sort().join(',')
    const bad = Object.entries(en).filter(([k, v]) => ta[k as keyof typeof en] && ph(v) !== ph(ta[k as keyof typeof en]!))
    expect(bad.map(([k]) => k)).toEqual([])
  })
  it('interpolates and falls back to the key', () => {
    expect(translate('en', 'home.greeting', { name: 'Selvi' })).toBe('Vanakkam, Selvi')
    expect(translate('ta', 'no.such.key')).toBe('no.such.key')
  })
})
