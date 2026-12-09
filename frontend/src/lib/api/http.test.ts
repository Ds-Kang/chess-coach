import { describe, expect, it } from 'vitest'

import { m } from '../../i18n'
import { devJson } from '../../dev/kit/http'
import { fakeApi, json } from '../../test/fakeApi'
import { ApiError, errorMessage, errorStatus, isLiveState, requestJson } from './http'
import { httpFallback } from '../format'

describe('error and state helpers', () => {
  it('reads the server message and status off an error, with fallbacks', () => {
    const error = new ApiError(409, 'busy', 'server text')
    expect(errorMessage(error, 'fallback')).toBe('server text')
    expect(errorStatus(error)).toBe(409)
    expect(errorMessage(new Error('x'), 'fallback')).toBe('fallback')
    expect(errorMessage(null, 'fallback')).toBe('fallback')
    expect(errorStatus('nope')).toBe(0)
  })

  it('treats queued and running as live', () => {
    expect(isLiveState('queued')).toBe(true)
    expect(isLiveState('running')).toBe(true)
    for (const state of ['done', 'failed', 'cancelled', null, undefined]) expect(isLiveState(state)).toBe(false)
  })
})

describe('requestJson', () => {
  it('throws the server code and message, else the fallback texts', async () => {
    fakeApi({
      'GET /api/a': json({ code: 'bad', message: 'server text' }, 400),
      'GET /api/b': json({}, 503),
    })
    await expect(requestJson('/a')).rejects.toMatchObject({ status: 400, code: 'bad', messageKo: 'server text' })
    await expect(requestJson('/b')).rejects.toMatchObject({ status: 503, code: 'http_503', messageKo: httpFallback(503) })
  })

  it('uses the network text when fetch fails, and the dev texts for /dev requests', async () => {
    await expect(requestJson('/x')).rejects.toMatchObject({ status: 0, code: 'network', messageKo: m.api.network })
    fakeApi({ 'GET /api/dev/x': json({}, 500) })
    await expect(devJson('/dev/x')).rejects.toMatchObject({ status: 500, messageKo: expect.stringContaining('CHESS_TUTOR_DEV=1') })
  })

  it('throws ApiError when the body fails after the headers arrived', async () => {
    const broken = new ReadableStream({
      start(controller) {
        controller.error(new TypeError('connection dropped'))
      },
    })
    fakeApi({ 'GET /api/a': new Response(broken, { status: 200 }) })
    const error = await requestJson('/a').catch((e: unknown) => e)
    expect(error).toBeInstanceOf(ApiError)
    expect(error).toMatchObject({ status: 0, code: 'network', messageKo: m.api.network })
  })
})
