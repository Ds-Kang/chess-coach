import { describe, expect, it } from 'vitest'

import { useImportStore } from './importStore'

describe('importStore persistence', () => {
  it('reads a snapshot saved with the older `phase_ko` and `message_ko` names', async () => {
    window.sessionStorage.setItem(
      'tutor-imports',
      JSON.stringify({
        state: {
          byPlatform: {
            lichess: {
              importId: 'i1',
              username: 'test-player',
              state: 'failed',
              snapshot: {
                import_id: 'i1',
                platform: 'lichess',
                username: 'test-player',
                state: 'failed',
                phase: 'final',
                phase_ko: 'Stopped',
                done: 3,
                total: null,
                inserted: 1,
                skipped: 2,
                failed: 0,
                started_at: 1,
                finished_at: 2,
                error: { code: 'rate_limited', message_ko: 'Try again later.' },
              },
            },
            chesscom: {
              importId: 'i2',
              username: 'test-player',
              state: 'failed',
              snapshot: null,
              error: { code: 'not_found', message_ko: 'No such import.' },
            },
          },
        },
        version: 1,
      }),
    )
    await useImportStore.persist.rehydrate()

    const { lichess, chesscom } = useImportStore.getState().byPlatform
    expect(lichess?.snapshot?.phase_text).toBe('Stopped')
    expect(lichess?.snapshot?.error).toEqual({ code: 'rate_limited', message: 'Try again later.' })
    expect(lichess?.snapshot && 'phase_ko' in lichess.snapshot).toBe(false)
    expect(chesscom?.error).toEqual({ code: 'not_found', message: 'No such import.' })
  })

  it('keeps a snapshot saved with the current names as it is', async () => {
    const snapshot = {
      import_id: 'i3',
      platform: 'lichess',
      username: 'test-player',
      state: 'running',
      phase: 'fetch',
      phase_text: 'Fetching games',
      done: 0,
      total: null,
      inserted: 0,
      skipped: 0,
      failed: 0,
      started_at: 1,
      finished_at: null,
      error: null,
    }
    window.sessionStorage.setItem(
      'tutor-imports',
      JSON.stringify({
        state: { byPlatform: { lichess: { importId: 'i3', username: 'test-player', state: 'running', snapshot } } },
        version: 1,
      }),
    )
    await useImportStore.persist.rehydrate()

    expect(useImportStore.getState().byPlatform.lichess?.snapshot).toEqual(snapshot)
  })
})
