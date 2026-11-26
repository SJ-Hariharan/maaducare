const TOKEN_KEY = 'mc.token'

export class ApiError extends Error {
  constructor(public status: number, public code: string, public detail?: unknown) {
    super(code)
  }
  get offline() {
    return this.status === 0
  }
}

export const tokenStore = {
  get: () => localStorage.getItem(TOKEN_KEY),
  set: (t: string) => localStorage.setItem(TOKEN_KEY, t),
  clear: () => localStorage.removeItem(TOKEN_KEY),
}

/** Reachability seen by real API calls ("online"/"offline" events). navigator.onLine alone is unreliable. */
export const connectivity = new EventTarget()

let onUnauthorized: (() => void) | null = null
export const setUnauthorizedHandler = (fn: () => void) => {
  onUnauthorized = fn
}

export async function api<T = unknown>(
  path: string,
  opts: { method?: string; body?: unknown; raw?: BodyInit; signal?: AbortSignal; text?: boolean } = {},
): Promise<T> {
  const headers: Record<string, string> = {}
  const tok = tokenStore.get()
  if (tok) headers.Authorization = `Bearer ${tok}`
  let body: BodyInit | undefined
  if (opts.raw !== undefined) {
    body = opts.raw
    headers['Content-Type'] = 'application/octet-stream'
  } else if (opts.body !== undefined) {
    body = JSON.stringify(opts.body)
    headers['Content-Type'] = 'application/json'
  }
  let res: Response
  try {
    res = await fetch(`/api/v1${path}`, { method: opts.method ?? 'GET', headers, body, signal: opts.signal })
  } catch (e) {
    if ((e as Error).name === 'AbortError') throw e
    connectivity.dispatchEvent(new Event('offline'))
    throw new ApiError(0, 'network_error')
  }
  connectivity.dispatchEvent(new Event('online'))
  if (res.status === 401 && tok) onUnauthorized?.()
  if (!res.ok) {
    let code = `http_${res.status}`
    let detail: unknown
    try {
      const j = await res.json()
      detail = j.detail
      code = typeof j.detail === 'string' ? j.detail : Array.isArray(j.detail) ? 'validation_error' : code
    } catch {
      /* non-JSON error body */
    }
    throw new ApiError(res.status, code, detail)
  }
  if (res.status === 204) return undefined as T
  return (opts.text ? res.text() : res.json()) as Promise<T>
}

/** Open an authenticated HTML report (export) in a new tab for printing/saving as PDF. */
export async function openReport(path: string) {
  const win = window.open('', '_blank')
  const html = await api<string>(path, { text: true })
  const url = URL.createObjectURL(new Blob([html], { type: 'text/html' }))
  if (win) win.location.href = url
  else window.location.href = url
}
