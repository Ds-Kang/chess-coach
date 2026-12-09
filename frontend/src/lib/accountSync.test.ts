import { afterEach, describe, expect, it, vi } from 'vitest'

import { m } from '../i18n'
import { useImportStore, type CheckOutcome, type ImportStoreState } from '../store/importStore'
import { fakeApi } from '../test/fakeApi'
import type { ImportSnapshot } from '../types'
import { CLIENT_SYNC_GUARD_MS, requestAccountSync, syncStatus, syncStatusText } from './accountSync'

type Input = Parameters<typeof syncStatus>[0]

const NOW = 1_800_000_000
const EMPTY_INPUT: Input = { byPlatform: {}, autoChecks: {}, outcomes: {}, syncRound: null }

function withOutcomes(outcomes: Record<string, CheckOutcome>, extra: Partial<Input> = {}): Input {
  return { ...EMPTY_INPUT, outcomes, ...extra }
}

function snapshot(state: string, inserted: number, finishedAt: number | null): ImportSnapshot {
  return {
    import_id: 'imp-1',
    platform: 'lichess',
    username: 'alice',
    state,
    phase: null,
    phase_text: '',
    done: 0,
    total: null,
    inserted,
    skipped: 0,
    failed: 0,
    started_at: null,
    finished_at: finishedAt,
    error: null,
  }
}

describe('syncStatus', () => {
  it('is empty before anything was checked', () => {
    expect(syncStatus(EMPTY_INPUT, NOW)).toEqual({ quiet: '', live: '', manual: false, nextChangeS: null })
  })

  it('leaves the line to the progress bar while a hand-started import runs', () => {
    const byPlatform: ImportStoreState['byPlatform'] = {
      lichess: { importId: 'imp-1', username: 'alice', state: 'running', snapshot: null },
    }
    expect(syncStatus({ ...EMPTY_INPUT, byPlatform }, NOW)).toEqual({
      quiet: '',
      live: '',
      manual: true,
      nextChangeS: null,
    })
  })

  it('announces a running automatic check', () => {
    const autoChecks: ImportStoreState['autoChecks'] = {
      'imp-1': {
        importId: 'imp-1',
        platform: 'lichess',
        username: 'alice',
        state: 'running',
        inserted: 0,
        finishedAt: null,
        gen: 0,
      },
    }
    expect(syncStatus({ ...EMPTY_INPUT, autoChecks }, NOW).live).toBe(m.sync.checking)
  })

  it('reads out an automatic failure but keeps other failures quiet', () => {
    const auto = syncStatus(withOutcomes({ a: { state: 'failed', inserted: null, at: NOW - 5, source: 'auto' } }), NOW)
    expect(auto).toMatchObject({ live: m.sync.failed, quiet: '' })
    const manual = syncStatus(withOutcomes({ a: { state: 'failed', inserted: null, at: NOW - 5, source: 'manual' } }), NOW)
    expect(manual).toMatchObject({ live: '', quiet: m.sync.failed })
    const request = syncStatus({ ...EMPTY_INPUT, syncRound: { checkedAt: null, requestFailed: true } }, NOW)
    expect(request).toMatchObject({ live: '', quiet: m.sync.failed })
  })

  it('reads out new games found by an automatic check just now', () => {
    const status = syncStatus(withOutcomes({ a: { state: 'done', inserted: 3, at: NOW - 10, source: 'auto' } }), NOW)
    expect(status).toEqual({ quiet: m.sync.justNow, live: m.sync.newGames(3), manual: false, nextChangeS: NOW - 10 + 60 })
  })

  it('sums new games over accounts and stays quiet for a manual result', () => {
    const status = syncStatus(
      withOutcomes({
        a: { state: 'done', inserted: 2, at: NOW - 10, source: 'manual' },
        b: { state: 'done', inserted: 0, at: NOW - 20, source: 'server' },
      }),
      NOW,
    )
    expect(status.live).toBe('')
    expect(status.quiet).toBe(m.sync.justNowWith(m.sync.newGames(2)))
  })

  it('says "no new games" when the checks found none', () => {
    const status = syncStatus(withOutcomes({ a: { state: 'done', inserted: 0, at: NOW - 1, source: 'manual' } }), NOW)
    expect(status.quiet).toBe(m.sync.justNowWith(m.sync.noNewGames))
  })

  it('ages into minutes and hours and says when the text changes next', () => {
    const minutes = syncStatus(withOutcomes({ a: { state: 'done', inserted: 1, at: NOW - 125, source: 'auto' } }), NOW)
    expect(minutes).toEqual({ quiet: m.sync.minutesAgo(2), live: '', manual: false, nextChangeS: NOW - 125 + 180 })
    const hours = syncStatus({ ...EMPTY_INPUT, syncRound: { checkedAt: NOW - 7300, requestFailed: false } }, NOW)
    expect(hours.quiet).toBe(m.sync.hoursAgo(2))
    expect(hours.nextChangeS).toBe(NOW - 7300 + 3 * 3600)
  })

  it('joins both parts for the folded line', () => {
    expect(syncStatusText({ quiet: 'a', live: 'b', manual: false, nextChangeS: null })).toBe('a · b')
    expect(syncStatusText({ quiet: '', live: 'b', manual: false, nextChangeS: null })).toBe('b')
  })

  it('follows the import store from a sync answer to a finished automatic check', () => {
    const store = useImportStore.getState()
    store.syncResult([
      {
        platform: 'lichess',
        username: 'alice',
        state: 'running',
        import_id: 'imp-1',
        reason: null,
        last_checked_at: NOW - 30,
      },
    ])
    expect(syncStatus(useImportStore.getState(), NOW).live).toBe(m.sync.checking)

    store.autoApply('imp-1', snapshot('done', 4, NOW - 2))
    const status = syncStatus(useImportStore.getState(), NOW)
    expect(status.live).toBe(m.sync.newGames(4))
    expect(status.quiet).toBe(m.sync.justNow)
  })
})

describe('requestAccountSync', () => {
  afterEach(() => {
    vi.useRealTimers()
  })

  it('posts at most once per guard interval and records a failure quietly', async () => {
    vi.useFakeTimers({ toFake: ['Date'] })
    vi.setSystemTime(new Date('2030-01-01T00:00:00Z'))
    let fail = false
    const api = fakeApi({
      'POST /api/accounts/sync': () => {
        if (fail) return new Response('{}', { status: 500 })
        return { accounts: [] }
      },
    })

    await requestAccountSync()
    await requestAccountSync()
    expect(api.calls('POST /api/accounts/sync')).toHaveLength(1)
    // Not forced: the server's cooldown still applies.
    expect(api.calls('POST /api/accounts/sync')[0].body).toBeNull()

    vi.setSystemTime(Date.now() + CLIENT_SYNC_GUARD_MS + 1)
    fail = true
    await requestAccountSync()
    expect(api.calls('POST /api/accounts/sync')).toHaveLength(2)
    expect(useImportStore.getState().syncRound?.requestFailed).toBe(true)
  })
})
