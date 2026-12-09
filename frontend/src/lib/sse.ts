/**
 * An SSE parser on `fetch` + `ReadableStream`, not `EventSource`, which cannot POST (chat answers) or set headers
 * (`Last-Event-ID` reconnects). W3C rules; `\n` and `\r\n` are accepted, a lone `\r` is not (our server never sends it).
 */

import { m } from '../i18n'
import { httpFallback } from './format'

export type StreamSSEOptions = {
  method?: string
  /** Sent serialised as JSON. */
  body?: unknown
  headers?: Record<string, string>
  signal?: AbortSignal
  /** Sent as the `Last-Event-ID` header when reconnecting. */
  lastEventId?: string | null
  /** Once, when the response headers arrive. */
  onOpen?: (response: Response) => void
  /** `data` is the raw string. */
  onEvent: (event: string, data: string, id: string | null) => void
  onId?: (id: string) => void
  /** An abort does not come here. */
  onError?: (error: unknown) => void
}

export type SSEResult = {
  /** The server closed the stream; false on abort. */
  completed: boolean
  lastEventId: string | null
}

class SSEHttpError extends Error {
  status: number
  code: string
  messageKo: string
  body: string

  constructor(status: number, body: string) {
    let code = `http_${status}`
    let messageKo = httpFallback(status)
    try {
      const parsed = JSON.parse(body) as { code?: string; message?: string }
      if (parsed && typeof parsed === 'object') {
        if (typeof parsed.code === 'string') code = parsed.code
        if (typeof parsed.message === 'string') messageKo = parsed.message
      }
    } catch {
      // Not JSON: keep the default message.
    }
    super(`${code}: ${messageKo}`)
    this.name = 'SSEHttpError'
    this.status = status
    this.code = code
    this.messageKo = messageKo
    this.body = body
  }
}

function isAbort(error: unknown): boolean {
  return (
    (error instanceof DOMException && error.name === 'AbortError') ||
    (typeof error === 'object' && error !== null && (error as { name?: string }).name === 'AbortError')
  )
}

/** Raw string to JSON; null on failure, so broken SSE data does not kill the stream. */
export function parseSSEData<T>(raw: string): T | null {
  if (!raw) return null
  try {
    return JSON.parse(raw) as T
  } catch {
    return null
  }
}

/** Reads an SSE stream to the end. Abort via `options.signal`. */
async function streamSSE(url: string, options: StreamSSEOptions): Promise<SSEResult> {
  const { method = 'GET', body, headers, signal, lastEventId, onOpen, onEvent, onId, onError } = options

  const result: SSEResult = { completed: false, lastEventId: lastEventId ?? null }

  const requestHeaders: Record<string, string> = {
    Accept: 'text/event-stream',
    'Cache-Control': 'no-cache',
    ...headers,
  }
  if (body !== undefined) requestHeaders['Content-Type'] = 'application/json'
  if (lastEventId) requestHeaders['Last-Event-ID'] = lastEventId

  try {
    const response = await fetch(url, {
      method,
      headers: requestHeaders,
      body: body === undefined ? undefined : JSON.stringify(body),
      signal,
      cache: 'no-store',
    })

    if (!response.ok) {
      const text = await response.text().catch(() => '')
      throw new SSEHttpError(response.status, text)
    }
    onOpen?.(response)

    if (!response.body) {
      throw new SSEHttpError(response.status, JSON.stringify({ code: 'no_stream', message: m.api.emptyStream }))
    }

    const reader = response.body.getReader()
    const decoder = new TextDecoder('utf-8')

    // Only the incomplete last line stays in `pending`; events dispatch on a blank line.
    let pending = ''
    let eventName = ''
    let dataLines: string[] = []
    let sawData = false
    let eventId: string | null = null

    const dispatch = () => {
      const send = sawData
      const data = dataLines.join('\n')
      const name = eventName === '' ? 'message' : eventName
      const id = eventId
      // Clear first so the parser state stays consistent even if the callback throws.
      eventName = ''
      dataLines = []
      sawData = false
      eventId = null
      // A block without a `data:` line dispatches nothing, even with an `event:` name.
      if (send) onEvent(name, data, id)
    }

    const handleLine = (rawLine: string) => {
      const line = rawLine.endsWith('\r') ? rawLine.slice(0, -1) : rawLine

      if (line === '') {
        dispatch()
        return
      }
      // Comments, including the server's `: hb` heartbeat.
      if (line.startsWith(':')) return

      const colon = line.indexOf(':')
      let field: string
      let value: string
      if (colon === -1) {
        field = line
        value = ''
      } else {
        field = line.slice(0, colon)
        value = line.slice(colon + 1)
        // The spec strips only one space after the colon.
        if (value.startsWith(' ')) value = value.slice(1)
      }

      switch (field) {
        case 'event':
          eventName = value
          break
        case 'data':
          dataLines.push(value)
          sawData = true
          break
        case 'id':
          // The spec ignores an id containing NUL.
          if (!value.includes('\u0000')) {
            eventId = value
            result.lastEventId = value
            onId?.(value)
          }
          break
        // `retry` too: reconnects are the callers' own (`Last-Event-ID`), not timed by the server.
        default:
          break
      }
    }

    const feed = (chunk: string) => {
      pending += chunk
      let nl = pending.indexOf('\n')
      while (nl !== -1) {
        const line = pending.slice(0, nl)
        pending = pending.slice(nl + 1)
        handleLine(line)
        nl = pending.indexOf('\n')
      }
    }

    for (;;) {
      const { done, value } = await reader.read()
      if (done) break
      feed(decoder.decode(value, { stream: true }))
    }
    feed(decoder.decode())
    if (pending !== '') {
      handleLine(pending)
      pending = ''
    }
    result.completed = true
    return result
  } catch (error) {
    if (isAbort(error)) {
      return result
    }
    onError?.(error)
    return result
  }
}

export type StreamHandle = {
  abort: () => void
  done: Promise<SSEResult>
}

/** Starts `streamSSE` and returns an abort handle for a `useEffect` cleanup. */
export function openSSE(url: string, options: Omit<StreamSSEOptions, 'signal'>): StreamHandle {
  const controller = new AbortController()
  const done = streamSSE(url, { ...options, signal: controller.signal })
  return { abort: () => controller.abort(), done }
}
