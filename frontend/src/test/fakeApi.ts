/**
 * Fake backend for component tests: replaces `fetch` with a router over `'METHOD /api/path'` keys and records requests.
 * A request without a route rejects, so a screen never silently reaches a real server.
 *
 *   const api = fakeApi({ 'GET /api/settings': settings, 'POST /api/settings': ({ body }) => ({ ...body }) })
 *   expect(api.calls('POST /api/settings')[0].body).toEqual({ auto_sync: false })
 */

import { vi } from 'vitest'

export type FakeRequest = { method: string; path: string; body: unknown }
type Reply = Response | object | null
export type Route = Reply | ((request: FakeRequest) => Reply | Promise<Reply>)

export function json(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), { status, headers: { 'Content-Type': 'application/json' } })
}

/** A finished SSE stream with one `event:` / `data:` block per entry. */
export function sse(events: readonly (readonly [string, unknown])[]): Response {
  const text = events.map(([name, data]) => `event: ${name}\ndata: ${JSON.stringify(data)}\n\n`).join('')
  return new Response(text, { status: 200, headers: { 'Content-Type': 'text/event-stream' } })
}

export function fakeApi(routes: Record<string, Route>) {
  const log: (FakeRequest & { key: string })[] = []
  const fetchMock = vi.fn(async (input: RequestInfo | URL, init?: RequestInit): Promise<Response> => {
    const url = new URL(typeof input === 'string' ? input : input instanceof URL ? input.href : input.url, 'http://test')
    const method = (init?.method ?? 'GET').toUpperCase()
    const key = `${method} ${url.pathname}`
    const body = typeof init?.body === 'string' ? (JSON.parse(init.body) as unknown) : null
    const request: FakeRequest = { method, path: url.pathname + url.search, body }
    log.push({ ...request, key })
    if (!Object.hasOwn(routes, key)) throw new Error(`fakeApi: no route for ${key}`)
    const route = routes[key]
    const reply = typeof route === 'function' ? await route(request) : route
    return reply instanceof Response ? reply : json(reply)
  })
  vi.stubGlobal('fetch', fetchMock)
  return {
    fetch: fetchMock,
    /** Requests to one route key, oldest first. */
    calls: (key: string) => log.filter((entry) => entry.key === key),
    keys: () => log.map((entry) => entry.key),
  }
}
