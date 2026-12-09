/**
 * Requests to the backend: `requestJson` and its error type, plus small helpers the domain modules share.
 * Every request function in `lib/api/` throws `ApiError` on failure.
 */

import { m } from '../../i18n'
import { httpFallback } from '../format'

/** In development the vite proxy serves it; in production the same origin does. */
export const API_BASE = '/api'

export class ApiError extends Error {
  status: number
  code: string
  messageKo: string
  detail: unknown

  constructor(status: number, code: string, messageKo: string, detail?: unknown) {
    super(`${code}: ${messageKo}`)
    this.name = 'ApiError'
    this.status = status
    this.code = code
    this.messageKo = messageKo
    this.detail = detail
  }
}

/** Every request throws `ApiError`, so query errors are typed as it and `query.error?.messageKo` needs no cast. */
declare module '@tanstack/react-query' {
  interface Register {
    defaultError: ApiError
  }
}

/** The server's message on an error that carries one (`ApiError`, an SSE HTTP error), else `fallback`. */
export function errorMessage(error: unknown, fallback: string): string {
  return error && typeof error === 'object' && 'messageKo' in error
    ? String((error as { messageKo: unknown }).messageKo)
    : fallback
}

/** HTTP status of an error that carries one (`ApiError`, an SSE HTTP error). 0 otherwise. */
export function errorStatus(error: unknown): number {
  return error && typeof error === 'object' && 'status' in error ? Number((error as { status: unknown }).status) : 0
}

/** Whether a job (analysis, prewarm, deep analysis, import) is still queued or running. */
export function isLiveState(state: string | null | undefined): boolean {
  return state === 'queued' || state === 'running'
}

type QueryValue = string | number | boolean | null | undefined

/** Builds a query string, dropping empty values. */
export function qs(params: Record<string, QueryValue>): string {
  const sp = new URLSearchParams()
  for (const [k, v] of Object.entries(params)) {
    if (v === undefined || v === null || v === '') continue
    sp.set(k, String(v))
  }
  const s = sp.toString()
  return s ? `?${s}` : ''
}

/** Error texts of `requestJson` when the server sends none. Default: the pack's texts. */
type RequestMessages = { network?: string; http?: (status: number) => string }

/** fetch + JSON. Throws `ApiError` (status 0 = no connection) with the server's `{code, message}` when present. */
export async function requestJson<T>(path: string, init?: RequestInit, msgs: RequestMessages = {}): Promise<T> {
  let response: Response
  try {
    response = await fetch(`${API_BASE}${path}`, {
      ...init,
      headers: {
        Accept: 'application/json',
        ...(init?.body ? { 'Content-Type': 'application/json' } : {}),
        ...init?.headers,
      },
    })
  } catch (error) {
    throw new ApiError(0, 'network', msgs.network ?? m.api.network, error)
  }

  let text: string
  try {
    text = await response.text()
  } catch (error) {
    // The connection can drop after the headers, while the body streams in.
    throw new ApiError(0, 'network', msgs.network ?? m.api.network, error)
  }
  let parsed: unknown = null
  if (text) {
    try {
      parsed = JSON.parse(text)
    } catch {
      parsed = null
    }
  }

  if (!response.ok) {
    const body = (parsed ?? {}) as { code?: string; message?: string; detail?: unknown }
    throw new ApiError(
      response.status,
      typeof body.code === 'string' ? body.code : `http_${response.status}`,
      typeof body.message === 'string' ? body.message : (msgs.http ?? httpFallback)(response.status),
      body.detail ?? text,
    )
  }
  return parsed as T
}

export function get<T>(path: string, signal?: AbortSignal): Promise<T> {
  return requestJson<T>(path, { method: 'GET', signal })
}

export function post<T>(path: string, body?: unknown, signal?: AbortSignal): Promise<T> {
  return requestJson<T>(path, {
    method: 'POST',
    body: body === undefined ? undefined : JSON.stringify(body),
    signal,
  })
}

export function del<T>(path: string, signal?: AbortSignal): Promise<T> {
  return requestJson<T>(path, { method: 'DELETE', signal })
}

/** `/games/<id>` + `suffix`. */
export function gamePath(gameId: string, suffix = ''): string {
  return `/games/${encodeURIComponent(gameId)}${suffix}`
}
