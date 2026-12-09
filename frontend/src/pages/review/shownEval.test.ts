import { describe, expect, it } from 'vitest'

import { evalBeforeMove } from './shownEval'

describe('evalBeforeMove', () => {
  it("keeps my own move's eval and flips the opponent's to my side", () => {
    expect(evalBeforeMove({ score_before: 9.1, mate_before: null }, true)).toEqual({ score: 9.1, mate: null })
    expect(evalBeforeMove({ score_before: -2.5, mate_before: null }, false)).toEqual({ score: 2.5, mate: null })
  })

  it('flips a mate distance too, and leaves mate 0 without a sign', () => {
    expect(evalBeforeMove({ score_before: 10, mate_before: 3 }, false)).toEqual({ score: -10, mate: -3 })
    expect(evalBeforeMove({ score_before: 0, mate_before: 0 }, false)).toEqual({ score: 0, mate: 0 })
  })

  it('gives nothing without a judged eval, so the bar keeps the live one', () => {
    expect(evalBeforeMove(null, true)).toBeNull()
    expect(evalBeforeMove({ score_before: null }, true)).toBeNull()
  })
})
