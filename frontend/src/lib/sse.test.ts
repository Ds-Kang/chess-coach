import { describe, expect, it } from 'vitest'

import { fakeApi } from '../test/fakeApi'
import { openSSE } from './sse'

function sseText(text: string): Response {
  return new Response(text, { status: 200, headers: { 'Content-Type': 'text/event-stream' } })
}

describe('openSSE', () => {
  it('dispatches blocks with data, and none without a data line', async () => {
    fakeApi({ 'GET /api/s': sseText('event: ping\n\n: hb\n\nevent: a\ndata: 1\n\ndata: \n\nevent: b\ndata: x\r\ndata: y\r\n\r\n') })
    const events: [string, string][] = []
    const handle = openSSE('/api/s', { onEvent: (name, data) => events.push([name, data]) })
    const result = await handle.done
    expect(result.completed).toBe(true)
    expect(events).toEqual([
      ['a', '1'],
      ['message', ''],
      ['b', 'x\ny'],
    ])
  })
})
