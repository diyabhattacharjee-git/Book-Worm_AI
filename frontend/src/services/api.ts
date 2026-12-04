// Thin fetch wrapper: same-origin cookies, CSRF header, typed errors.

const BASE = (import.meta.env.VITE_API_BASE as string | undefined) ?? ''

const UNREACHABLE = 'Can’t reach the server. Check your connection and try again.'

export class ApiError extends Error {
  status: number
  fieldErrors: { field: string; message: string }[]
  data: unknown
  /** Seconds the server asked us to wait, when it said so. */
  retryAfter: number | null

  constructor(status: number, message: string, fieldErrors: { field: string; message: string }[] = [], data?: unknown, retryAfter: number | null = null) {
    super(message)
    this.status = status
    this.fieldErrors = fieldErrors
    this.data = data
    this.retryAfter = retryAfter
  }
}

export type Query = Record<string, string | number | boolean | null | undefined>

export function qs(params: Query): string {
  const sp = new URLSearchParams()
  for (const [k, v] of Object.entries(params)) {
    if (v !== undefined && v !== null && v !== '') sp.set(k, String(v))
  }
  const s = sp.toString()
  return s ? `?${s}` : ''
}

function defaultMessage(status: number): string {
  if (status === 429) return 'Too many requests. Please wait a moment.'
  if (status >= 500) return 'Something went wrong on our side. Please try again.'
  return `Request failed (${status})`
}

async function parseError(res: Response): Promise<ApiError> {
  let data: unknown = null
  try {
    data = await res.json()
  } catch {
    /* non-JSON error */
  }
  const body = (data ?? {}) as { detail?: unknown; errors?: { field: string; message: string }[] }
  let message = defaultMessage(res.status)
  const errors = [...(body.errors ?? [])]
  if (typeof body.detail === 'string') message = body.detail
  else if (body.detail && typeof body.detail === 'object' && 'message' in body.detail) {
    const detail = body.detail as { message: string; field?: string }
    message = String(detail.message)
    if (detail.field) errors.push({ field: detail.field, message })
  }
  if (body.errors?.length) message = body.errors.map((e) => (e.field ? `${e.field}: ${e.message}` : e.message)).join(' · ')
  const retryAfter = Number(res.headers.get('retry-after')) || null
  return new ApiError(res.status, message, errors, data, retryAfter)
}

export async function request<T>(method: string, path: string, body?: unknown, init?: RequestInit): Promise<T> {
  const headers: Record<string, string> = { 'X-Requested-With': 'XMLHttpRequest' }
  let payload: BodyInit | undefined
  if (body instanceof FormData) payload = body
  else if (body !== undefined) {
    headers['Content-Type'] = 'application/json'
    payload = JSON.stringify(body)
  }
  let res: Response
  try {
    res = await fetch(`${BASE}${path}`, { method, headers, body: payload, credentials: 'include', ...init })
  } catch (e) {
    if (e instanceof DOMException && e.name === 'AbortError') throw e
    throw new ApiError(0, UNREACHABLE)
  }
  if (!res.ok) throw await parseError(res)
  if (res.status === 204) return undefined as T
  const ct = res.headers.get('content-type') ?? ''
  return (ct.includes('application/json') ? res.json() : res.text()) as Promise<T>
}

export const api = {
  get: <T>(path: string, params?: Query, init?: RequestInit) => request<T>('GET', path + (params ? qs(params) : ''), undefined, init),
  post: <T>(path: string, body?: unknown, init?: RequestInit) => request<T>('POST', path, body ?? {}, init),
  patch: <T>(path: string, body?: unknown) => request<T>('PATCH', path, body ?? {}),
  del: <T>(path: string, body?: unknown) => request<T>('DELETE', path, body),
  upload: <T>(path: string, file: File) => {
    const fd = new FormData()
    fd.append('file', file)
    return request<T>('POST', path, fd)
  },
}

/** One Server-Sent Event block ("event: x\ndata: {...}"), or null for a comment/keep-alive. */
export function parseSseBlock(block: string): { event: string; data: unknown } | null {
  let event = 'message'
  const data: string[] = []
  for (const line of block.split('\n')) {
    if (!line || line.startsWith(':')) continue
    const colon = line.indexOf(':')
    const field = colon < 0 ? line : line.slice(0, colon)
    const value = colon < 0 ? '' : line.slice(colon + 1).replace(/^ /, '')
    if (field === 'event') event = value
    else if (field === 'data') data.push(value)
  }
  if (!data.length) return null
  const raw = data.join('\n')
  try {
    return { event, data: JSON.parse(raw) }
  } catch {
    return { event, data: raw }
  }
}

/**
 * POST and read a Server-Sent Events stream, calling onEvent for each event as it arrives.
 * HTTP errors before the stream starts throw ApiError; an abort rethrows the AbortError for the caller to ignore.
 * If onEvent throws, the stream is cancelled and the error propagates.
 */
export async function streamSse(path: string, body: unknown, onEvent: (event: string, data: unknown) => void, signal?: AbortSignal) {
  let res: Response
  try {
    res = await fetch(`${BASE}${path}`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json', Accept: 'text/event-stream', 'X-Requested-With': 'XMLHttpRequest' },
      body: JSON.stringify(body),
      credentials: 'include',
      signal,
    })
  } catch (e) {
    if ((e as Error).name === 'AbortError') throw e
    throw new ApiError(0, UNREACHABLE)
  }
  if (!res.ok || !res.body) throw await parseError(res)
  const reader = res.body.getReader()
  const decoder = new TextDecoder()
  let buffer = ''
  const drain = (final: boolean) => {
    // A chunk can end between the \r and \n of a CRLF: hold that \r back until the next chunk shows what follows.
    const heldCr = !final && buffer.endsWith('\r')
    buffer = (heldCr ? buffer.slice(0, -1) : buffer).replace(/\r\n?/g, '\n')
    let idx
    while ((idx = buffer.indexOf('\n\n')) >= 0) {
      const parsed = parseSseBlock(buffer.slice(0, idx))
      buffer = buffer.slice(idx + 2)
      if (parsed) onEvent(parsed.event, parsed.data)
    }
    if (heldCr) buffer += '\r'
    if (final && buffer.trim()) {
      const parsed = parseSseBlock(buffer)
      buffer = ''
      if (parsed) onEvent(parsed.event, parsed.data)
    }
  }
  try {
    for (;;) {
      let chunk: ReadableStreamReadResult<Uint8Array>
      try {
        chunk = await reader.read()
      } catch (e) {
        if ((e as Error).name === 'AbortError' || signal?.aborted) throw new DOMException('Aborted', 'AbortError')
        throw new ApiError(0, UNREACHABLE)  // the connection dropped mid-stream
      }
      if (chunk.done) break
      buffer += decoder.decode(chunk.value, { stream: true })
      drain(false)
    }
    buffer += decoder.decode()
    drain(true)
  } catch (e) {
    void reader.cancel().catch(() => undefined)  // stop downloading: the server sees the disconnect and stops work
    throw e
  }
}

/** POST and read an NDJSON stream, calling onEvent for each line as it arrives. */
export async function streamNdjson(path: string, body: unknown, onEvent: (e: unknown) => void, signal?: AbortSignal) {
  let res: Response
  try {
    res = await fetch(`${BASE}${path}`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json', 'X-Requested-With': 'XMLHttpRequest' },
      body: JSON.stringify(body),
      credentials: 'include',
      signal,
    })
  } catch (e) {
    if ((e as Error).name === 'AbortError') return
    throw new ApiError(0, UNREACHABLE)
  }
  if (!res.ok || !res.body) throw await parseError(res)
  const reader = res.body.getReader()
  const decoder = new TextDecoder()
  let buffer = ''
  try {
    for (;;) {
      const { value, done } = await reader.read()
      if (done) break
      buffer += decoder.decode(value, { stream: true })
      let idx
      while ((idx = buffer.indexOf('\n')) >= 0) {
        const line = buffer.slice(0, idx).trim()
        buffer = buffer.slice(idx + 1)
        if (line) onEvent(JSON.parse(line))
      }
    }
  } catch (e) {
    if ((e as Error).name === 'AbortError') return
    throw e
  }
  if (buffer.trim()) onEvent(JSON.parse(buffer))
}
