/** The value the evaluation bar and "my evaluation" show at the current spot (my point of view). Pure. */

import { drawCapAt, drawCapChip } from '../../lib/gameFacts'
import type { Color, GameFacts, MainlineEvalPoint } from '../../types'
import type { ScoreAt } from './useEngineView'

/** A score from my point of view; the engine's line may carry no score (a mate). */
export type ShownEval = { score: number | null; mate: number | null }

/** The judgement's eval before the move, from my point of view (the mover's side flipped for the opponent's move), as
 * the card's "before" number shows it; null without a judged eval. */
export function evalBeforeMove(
  judgement: { score_before?: number | null; mate_before?: number | null } | null | undefined,
  moverIsViewer: boolean,
): ShownEval | null {
  if (!judgement || typeof judgement.score_before !== 'number') return null
  const pov = (v: number | null | undefined) => (v === null || v === undefined ? null : moverIsViewer || v === 0 ? v : -v)
  return { score: pov(judgement.score_before), mate: pov(judgement.mate_before) }
}

export function shownEvalOf({
  resultNow,
  facts,
  onMainline,
  currentPly,
  cachedEvals,
  myColor,
  myColorKnown,
  best,
}: {
  /** The result at the mainline spot where the game ended (`finalResult`), else null. */
  resultNow: ScoreAt | null
  facts: GameFacts | null | undefined
  onMainline: boolean
  currentPly: number
  cachedEvals: readonly MainlineEvalPoint[] | null
  myColor: Color
  myColorKnown: boolean
  /** The engine's top line now. */
  best: ShownEval | null
}): { capChip: string | null; shownEval: ShownEval | null } {
  // Just before the opponent's claimed draw the mainline evaluation carries the draw cap (`capped`); the bar then
  // matches the graph point and judgement. Engine lines and arrows stay.
  const capFact = onMainline ? drawCapAt(facts, currentPly) : null
  const capPoint = capFact ? (cachedEvals?.find((p) => p.ply === currentPly && p.capped) ?? null) : null
  // Before prewarm, use the game response's facts so the raw engine value does not flash.
  const capFromFacts =
    !capPoint && onMainline && capFact && currentPly === capFact.ply && capFact.capped &&
    capFact.score_white !== undefined
      ? { score: (myColor === 'white' ? capFact.score_white : -capFact.score_white) || 0, mate: null }
      : null
  const capNow = capPoint ? { score: capPoint.score, mate: capPoint.mate ?? null } : capFromFacts
  const capChip = capNow ? drawCapChip(facts, myColor, myColorKnown, capFact) : null
  // The result at the finished spot, the cap at the draw-cap spot, otherwise the engine's best line.
  const shownEval = resultNow ?? capNow ?? (best ? { score: best.score, mate: best.mate } : null)
  return { capChip, shownEval }
}
