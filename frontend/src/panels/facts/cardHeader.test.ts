import { describe, expect, it } from 'vitest'

import { m } from '../../i18n'
import { formatDrop, formatScore } from '../../lib/format'
import type { FactSheet } from '../../types'
import { cardHeaderOf } from './cardHeader'

function sheet(judgement: object, moverIsViewer = true): FactSheet {
  return {
    engine: { judgement, played: { san: 'Nf3', uci: 'g1f3', score: 0, mate: null }, recommended: null },
    context: { mover_is_viewer: moverIsViewer },
  } as unknown as FactSheet
}

describe('cardHeaderOf', () => {
  it('reads my mistake as its label, a drop and the before → after trail', () => {
    const head = cardHeaderOf(sheet({ label: 'mistake', drop: 1.2, score_before: 0.5, score_after: -0.7 }), true)
    expect(head.showBest).toBe(false)
    expect(head.style.label).toBe('mistake')
    expect(head.drop).toBe(formatDrop(1.2))
    expect(head.scoreTrail).toEqual({ before: formatScore(0.5, null), after: formatScore(-0.7, null) })
    expect(head.scoreName).toBe('내 평가')
    expect(head.showScoreRow).toBe(true)
  })

  it("flips the trail and prefixes the drop for the opponent's move, and names White's view when my colour is unknown", () => {
    const head = cardHeaderOf(sheet({ label: 'blunder', drop: 3, score_before: 1, score_after: -2 }, false), false)
    expect(head.moverIsViewer).toBe(false)
    // The owner is unknown, so the viewer is White and the opponent's move is Black's.
    expect(head.drop).toBe(`흑 ${formatDrop(3)}`)
    expect(head.scoreTrail).toEqual({ before: formatScore(-1, null), after: formatScore(2, null) })
    expect(head.scoreName).toBe('백 기준 평가')
    expect(cardHeaderOf(sheet({ label: 'blunder', drop: 3 }, false), true).drop).toBe(`상대 ${formatDrop(3)}`)
  })

  it("names the judgement as the pack does, not with the sheet's sentence word", () => {
    const head = cardHeaderOf(sheet({ label: 'blunder', label_text: 'blunder', drop: 3 }), true)
    expect(head.labelText).toBe(m.judgement.name.blunder)
    expect(head.labelText).toBe(head.style.name)
  })

  it('shows a move in the best-move set as best, with no drop number', () => {
    const head = cardHeaderOf(sheet({ label: 'ok', drop: 0.12, in_best_set: true }), true)
    expect(head.showBest).toBe(true)
    expect(head.labelText).toBe('최선수와 차이 없음')
    expect(head.drop).toBe(formatDrop(0))
  })

  it("names a fine theory move theory, unless the game record's theory run ended before it", () => {
    const book = { eco: 'B82', name: 'Sicilian Defense: Scheveningen Variation' }
    const judgement = { label: 'ok', drop: 0.6, score_before: 0.2, score_after: -0.4, book }
    for (const bookShown of [undefined, true]) {
      const head = cardHeaderOf(sheet(judgement), true, bookShown)
      expect(head.isBook).toBe(true)
      expect(head.style.label).toBe('book')
      expect(head.labelText).toBe(m.judgement.name.book)
    }
    const after = cardHeaderOf(sheet(judgement), true, false)
    expect(after.isBook).toBe(false)
    expect(after.style.label).toBe('ok')
    expect(after.labelText).toBe(m.judgement.name.ok)
    // Still no drop number for a move the theory rule judged.
    expect(after.drop).toBeNull()
    expect(after.showScoreRow).toBe(true)
  })

  it('shows the evals of an engine-best move that the next search rates lower, with no drop and no "no drop"', () => {
    // Tal–Larsen 19...Bb7: the engine's first move, −2.7 → −4.0 on the eval graph.
    const head = cardHeaderOf(
      sheet({ label: 'ok', drop: 1.36, score_before: -2.66, score_after: -4.02, in_best_set: true }),
      true,
    )
    expect(head.showBest).toBe(true)
    expect(head.scoreTrail).toEqual({ before: formatScore(-2.66, null), after: formatScore(-4.02, null) })
    expect(head.drop).toBeNull()
    expect(head.showScoreRow).toBe(true)
  })

  it('writes "no drop" only when the evals shown are the same', () => {
    const same = cardHeaderOf(sheet({ label: 'ok', drop: 0.02, score_before: 0.31, score_after: 0.29, in_best_set: true }), true)
    expect(same.scoreTrail).toEqual({ before: '+0.3', after: '+0.3' })
    expect(same.drop).toBe(formatDrop(0))
    // Mate distance changes the shown eval although both scores sit at the clamp.
    const mate = cardHeaderOf(
      sheet({ label: 'ok', drop: 0, score_before: 10, score_after: 10, mate_before: 1, mate_after: 11, in_best_set: false }),
      true,
    )
    expect(mate.scoreTrail).toEqual({ before: formatScore(10, 1), after: formatScore(10, 11) })
    expect(mate.drop).toBeNull()
  })

  it("gives the opponent's draw-saving move its evals and no \"opponent's no drop\"", () => {
    const head = cardHeaderOf(
      sheet({ label: 'ok', drop: -5.11, score_before: -5.11, score_after: 0, draw: 'repetition', in_best_set: false }, false),
      true,
    )
    expect(head.drop).toBeNull()
    expect(head.scoreTrail).toEqual({ before: formatScore(5.11, null), after: formatScore(0, null) })
    expect(head.showScoreRow).toBe(true)
  })

  it('gives a move left unjudged in a decided game no grade, only the evals before and after', () => {
    const head = cardHeaderOf(
      sheet({ label: 'unjudged', decided: 'losing', drop: 4, score_before: -9, score_after: -13 }),
      true,
    )
    expect(head.labelText).toBe('')
    expect(head.drop).toBeNull()
    expect(head.showScoreRow).toBe(true)
    expect(head.scoreTrail).toEqual({ before: formatScore(-9, null), after: formatScore(-13, null) })
  })
})
