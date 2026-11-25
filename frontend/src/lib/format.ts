export function fmtDateTime(iso: string | null | undefined, lang: string) {
  if (!iso) return '—'
  return new Date(iso).toLocaleString(lang === 'ta' ? 'ta-IN' : 'en-IN', {
    day: 'numeric', month: 'short', hour: '2-digit', minute: '2-digit',
  })
}
export function fmtDate(iso: string | null | undefined, lang: string) {
  if (!iso) return '—'
  return new Date(iso).toLocaleDateString(lang === 'ta' ? 'ta-IN' : 'en-IN', { day: 'numeric', month: 'short', year: 'numeric' })
}
export function fmtBytes(n: number) {
  if (n < 1024 * 1024) return `${Math.max(1, Math.round(n / 1024))} KB`
  return `${(n / 1024 / 1024).toFixed(1)} MB`
}
export function ago(iso: string, lang: string) {
  const mins = Math.round((Date.now() - new Date(iso).getTime()) / 60000)
  if (lang === 'ta') return mins < 60 ? `${mins} நிமிடம் முன்` : `${Math.round(mins / 60)} மணி முன்`
  return mins < 60 ? `${mins} min ago` : `${Math.round(mins / 60)} h ago`
}
