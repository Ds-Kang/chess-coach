import { describe, expect, it } from 'vitest'

import { m } from '../i18n'
import type { GameFacts } from '../types'
import { drawCapAt, drawCapChip, factPlies } from './gameFacts'

/** Perpetual check: White's 5.Kg1 (ply 8) let Black repeat, and White's next move (ply 10) was forced. */
const FACTS: GameFacts = {
  plies: 11,
  complete: true,
  final: {
    ply: 11,
    kind: 'threefold',
    winner: null,
    result: '1/2-1/2',
    score_white: 0,
    mate: null,
    draw_rule: 'repetition',
  },
  draw_cap: { ply: 8, until: 10, side: 'white', rule: 'repetition' },
  draw_caps: [{ ply: 8, until: 10, side: 'white', rule: 'repetition' }],
} as unknown as GameFacts

describe('draw caps over forced moves', () => {
  it('keeps every capped ply and the result from live values', () => {
    expect([...factPlies(FACTS)].sort((a, b) => a - b)).toEqual([8, 9, 10, 11])
  })

  it('finds the cap of any ply it covers, and names who can draw there', () => {
    expect(drawCapAt(FACTS, 9)?.ply).toBe(8)
    expect(drawCapAt(FACTS, 7)).toBeNull()
    expect(drawCapChip(FACTS, 'white', true, drawCapAt(FACTS, 9))).toBe(m.review.drawCap('opponent', 'repetition'))
  })

  it('reads an older payload without `until` as the one ply', () => {
    const old = { ...FACTS, draw_cap: { ply: 10, side: 'white', rule: 'repetition' }, draw_caps: undefined }
    expect([...factPlies(old as GameFacts)].sort((a, b) => a - b)).toEqual([10, 11])
  })
})
