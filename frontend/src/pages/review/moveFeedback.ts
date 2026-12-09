/**
 * The one-line board note for a failed move or an automatic branch one move back. A piece must never snap back
 * silently, so a failed drop always says why. No FEN or UCI in the text.
 */

import type { BoardView } from '@/board/viz'

import { m } from '../../i18n'
import { otherColor, type BoardMoveResolution } from '../../lib/chess'
import type { Color } from '../../types'

type IllegalMoveContext = {
  turn: Color
  view: BoardView
  /** A position one move earlier exists (not the root). */
  hasParent: boolean
  inCheck: boolean
  /** Checkmate or stalemate: don't say "protect the king first". */
  gameOver?: boolean
}

/** Illegal move -> short hint. null when there is nothing to say (empty square). */
export function illegalMoveNote(
  result: Extract<BoardMoveResolution, { kind: 'illegal' }>,
  ctx: IllegalMoveContext,
): string | null {
  const say = m.review.feedback
  if (result.reason === 'empty') return null
  if (result.reason === 'rule') {
    if (ctx.gameOver) return say.gameOver
    return ctx.inCheck ? say.ruleInCheck : say.rule
  }
  const turn = say.turn(ctx.turn)
  if (ctx.view === 'before') return `${turn} ${say.otherOnAfter(otherColor(ctx.turn))}`
  if (!ctx.hasParent) return turn
  // The move failed one move earlier too, so don't send them back. Phones have no ← key, hence the [Before] button.
  if (result.branchTried) return `${turn} ${say.notBeforeEither}`
  return `${turn} ${say.tryBefore}`
}

/** For a picked piece with nowhere to go (`stuckReason`). */
export function stuckPieceNote(reason: 'over' | 'check' | 'pin'): string {
  const say = m.review.feedback
  if (reason === 'over') return say.gameOver
  if (reason === 'check') return say.stuckCheck
  return say.stuckPin
}

/** Note for an automatic branch from one move earlier: `played` = the new move, `game` = the labelled game move. */
export function branchedNote(played: string, game: string | null): string {
  return m.review.feedback.branched(played, game)
}
