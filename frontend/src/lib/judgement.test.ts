import { describe, expect, it } from 'vitest'

import {
  bestSetSans,
  isBookOk,
  isNearThreshold,
  labelForDrop,
  noRecommendation,
  playedInBestSet,
  playedIsBest,
  playedIsTop,
  recommendedOf,
  thresholdDistance,
  withinBestSet,
} from './judgement'

describe('labelForDrop', () => {
  it('uses the 2 / 1 / 0.5 pawn thresholds, inclusive', () => {
    expect(labelForDrop(2)).toBe('blunder')
    expect(labelForDrop(1.99)).toBe('mistake')
    expect(labelForDrop(1)).toBe('mistake')
    expect(labelForDrop(0.5)).toBe('inaccuracy')
    expect(labelForDrop(0.49)).toBe('ok')
    expect(labelForDrop(-1)).toBe('ok')
  })
})

describe('near a threshold', () => {
  it('measures the distance to the nearest threshold', () => {
    expect(thresholdDistance(0.7)).toBeCloseTo(0.2)
    expect(thresholdDistance(1.5)).toBeCloseTo(0.5)
  })

  it('is near within 2 sigma (0.2 pawn), boundary included', () => {
    expect(isNearThreshold(0.7)).toBe(true)
    expect(isNearThreshold(0.3)).toBe(true)
    expect(isNearThreshold(0.71)).toBe(false)
    expect(isNearThreshold(1.5)).toBe(false)
  })
})

describe('best set', () => {
  it('is a gap strictly below 0.2 pawn', () => {
    expect(withinBestSet(0.19)).toBe(true)
    expect(withinBestSet(0.2)).toBe(false)
    expect(withinBestSet(null)).toBe(false)
  })

  it('prefers the carried best set and otherwise rebuilds it from MultiPV scores', () => {
    expect(bestSetSans({ engine: { judgement: { drop: 0, label: 'ok', best_set: ['Nf3', 'e4'] } } })).toEqual([
      'Nf3',
      'e4',
    ])
    const multipv = [
      { san: 'e4', uci: 'e2e4', score: 0.4 },
      { san: 'd4', uci: 'd2d4', score: 0.3 },
      { san: 'a3', uci: 'a2a3', score: -0.1 },
    ]
    expect(bestSetSans({ engine: { multipv } })).toEqual(['e4', 'd4'])
    expect(bestSetSans(null)).toEqual([])
  })

  it('decides whether the played move is in the set', () => {
    const multipv = [
      { san: 'e4', uci: 'e2e4', score: 0.4 },
      { san: 'd4', uci: 'd2d4', score: 0.3 },
    ]
    // The carried flag wins.
    expect(playedInBestSet({ engine: { judgement: { drop: 3, label: 'blunder', in_best_set: true } } })).toBe(true)
    // MultiPV 1 is always in the set, whatever the label.
    expect(
      playedInBestSet({ engine: { multipv, played: { san: 'e4', uci: 'e2e4' }, judgement: { drop: 0.6, label: 'inaccuracy' } } }),
    ).toBe(true)
    // An ok move inside the set by score.
    expect(
      playedInBestSet({ engine: { multipv, played: { san: 'd4', uci: 'd2d4' }, judgement: { drop: 0.3, label: 'ok' } } }),
    ).toBe(true)
    // A withheld judgement never is.
    expect(
      playedInBestSet({
        engine: { multipv, played: { san: 'd4', uci: 'd2d4' }, judgement: { drop: 0, label: 'ok', decided: 'losing' } },
      }),
    ).toBe(false)
    expect(playedInBestSet({ engine: {} })).toBe(false)
  })
})

describe('recommendations', () => {
  const rec = { san: 'Nf3', uci: 'g1f3' }

  it('reads the recommended move and the reason when there is none', () => {
    expect(recommendedOf({ recommended: rec as never })).toEqual(rec)
    expect(recommendedOf({ recommended: null, no_recommendation: 'played_best' })).toBeNull()
    expect(noRecommendation({ recommended: rec as never, no_recommendation: 'played_best' })).toBeNull()
    expect(noRecommendation({ no_recommendation: 'played_equal' })).toBe('played_equal')
  })

  it('tells "played the best move" from "nothing better"', () => {
    expect(playedIsBest({ no_recommendation: 'played_best' })).toBe(true)
    expect(playedIsBest({ no_recommendation: 'played_equal' })).toBe(false)
    expect(playedIsTop({ no_recommendation: 'played_equal' })).toBe(true)
    expect(playedIsTop({ no_recommendation: 'claimed_draw' })).toBe(false)
    expect(playedIsTop(null)).toBe(false)
  })

  it('treats only ok book moves as theory', () => {
    expect(isBookOk({ label: 'ok', book: { name: 'Italian' } })).toBe(true)
    expect(isBookOk({ label: 'mistake', book: { name: 'Italian' } })).toBe(false)
    expect(isBookOk({ label: 'ok', book: null })).toBe(false)
  })
})
