/**
 * Eval graph points from three sources, later winning: stored judgements (mover's view, flipped to mine here), the
 * prewarmed mainline evaluations (game facts applied, already mine, equal to the live stream), then this session's live
 * stream (`scoreByPly`, already mine: never flip), except at spots the game facts fixed (`fixed`).
 */

import type { EvalPoint } from '../../panels/EvalGraph'
import type { Color, Judgement, MainlineEvalPoint } from '../../types'
import type { ScoreAt } from './useEngineView'

type EvalPointsInput = {
  judgements: readonly Judgement[]
  /** Null unless their perspective colour matches the current one. */
  cached: readonly MainlineEvalPoint[] | null
  live: ReadonlyMap<number, ScoreAt>
  myColor: Color
  plyOffset: number
  /** Spots decided by the game facts (`lib/gameFacts.factPlies`); live values do not override them. */
  fixed?: ReadonlySet<number>
}

export function mergeEvalPoints({
  judgements,
  cached,
  live,
  myColor,
  plyOffset,
  fixed,
}: EvalPointsInput): EvalPoint[] {
  const iAmWhite = myColor === 'white'
  const map = new Map<number, ScoreAt>()
  for (const j of judgements) {
    const score = j.score_after
    if (typeof score !== 'number' || !Number.isFinite(score)) continue
    const mate = typeof j.mate_after === 'number' ? j.mate_after : null
    const moverIsWhite = (j.ply + plyOffset) % 2 === 1
    const moverIsMe = moverIsWhite === iAmWhite
    // Mate 0 (mate on the board) has no sign; the score carries who won.
    map.set(j.ply, moverIsMe ? { score, mate } : { score: -score, mate: mate === null || mate === 0 ? mate : -mate })
  }
  for (const p of cached ?? []) {
    if (typeof p.score !== 'number' || !Number.isFinite(p.score)) continue
    map.set(p.ply, { score: p.score, mate: typeof p.mate === 'number' ? p.mate : null })
  }
  for (const [ply, at] of live) if (!fixed?.has(ply)) map.set(ply, at)
  return [...map.entries()]
    .sort((a, b) => a[0] - b[0])
    .map(([ply, at]) => ({ ply, score: at.score, mate: at.mate }))
}
