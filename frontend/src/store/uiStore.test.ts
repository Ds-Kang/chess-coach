import { describe, expect, it } from 'vitest'

import { useUiStore } from './uiStore'

describe('uiStore persistence', () => {
  it('keeps the saved board settings and drops an old `layers` key', async () => {
    window.localStorage.setItem(
      'tutor-ui',
      JSON.stringify({
        state: { orientation: 'black', autoOrient: false, layers: { threats: true, plan: false }, showGhosts: false },
        version: 1,
      }),
    )
    await useUiStore.persist.rehydrate()

    const state = useUiStore.getState()
    expect(state.orientation).toBe('black')
    expect(state.autoOrient).toBe(false)
    expect(state.showGhosts).toBe(false)
    expect('layers' in state).toBe(false)
  })
})
