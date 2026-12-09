import { describe, expect, it } from 'vitest'

import { m } from '../i18n'
import type { StyleMetric } from '../types'
import { toneBadge, toneOf, verdictSentence } from './styleCopy'

function metric(fields: Partial<StyleMetric>): StyleMetric {
  return {
    key: 'time_trouble',
    family: 'time',
    unit: 'share',
    value: 0.3,
    ci: null,
    n: 200,
    events: null,
    opp: { value: 0.22, ci: null, n: 200 },
    gap_z: 2.1,
    rel: 0.36,
    verdict: null,
    has_examples: false,
    ...fields,
  } as StyleMetric
}

describe('a gap without a verdict', () => {
  it('says only which way it leans, not why it is not listed as a strength or weakness', () => {
    for (const rel of [0.1, 0.36]) {
      const row = metric({ rel })
      expect(toneOf(row)).toBe('slight')
      expect(verdictSentence(row)).toBe('또래 상대보다 조금 자주 쫓겨요.')
    }
  })
})

describe('tone badges', () => {
  it('shows a small gap by its word alone, with no glyph of its own', () => {
    expect(toneBadge('slight')).toEqual({ glyph: null, text: m.style.tone.slight })
    expect(toneBadge('weakness')?.glyph).toBe('!')
    expect(toneBadge('strength')?.glyph).toBe('✓')
  })
})
