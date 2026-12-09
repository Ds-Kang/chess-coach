/**
 * Reads the server's game facts (`facts` of `GET /games/{id}`) from the screen's point of view. Finished positions
 * (mate, stalemate, claimed draw) are never guessed from the FEN: the engine, blind to history, rates a repetition
 * draw like +6. Scores are flipped from White's view to mine once, here.
 */

import { m } from '../i18n'
import type { Color, DrawCap, GameFacts, GameSummary } from '../types'
import { formatResult, terminationFor, formatWhiteResult } from './format'

/** My point of view, pawns. Mate 0 is a mate on the board (the score carries the sign). */
type FactScore = { score: number; mate: number | null }

export function finalResult(facts: GameFacts | null | undefined, myColor: Color): (FactScore & { ply: number }) | null {
  const final = facts?.final
  if (!final || !Number.isFinite(final.score_white)) return null
  const score = myColor === 'white' ? final.score_white : -final.score_white
  return { ply: final.ply, score: score === 0 ? 0 : score, mate: final.mate }
}

/** Every draw cap of the game (`draw_caps`, else `draw_cap`). */
export function drawCapsOf(facts: GameFacts | null | undefined): DrawCap[] {
  if (facts?.draw_caps) return facts.draw_caps
  return facts?.draw_cap ? [facts.draw_cap] : []
}

/** The draw cap covering mainline ply `ply` (`ply`..`until`), or null. */
export function drawCapAt(facts: GameFacts | null | undefined, ply: number): DrawCap | null {
  return drawCapsOf(facts).find((cap) => cap.ply <= ply && ply <= (cap.until ?? cap.ply)) ?? null
}

/** Reason chip on a draw-cap position; the side that can draw is the opponent of the capped `side`. */
export function drawCapChip(
  facts: GameFacts | null | undefined,
  myColor: Color,
  myColorKnown: boolean,
  at?: DrawCap | null,
): string | null {
  const cap = at ?? facts?.draw_cap
  if (!cap) return null
  const claimer: Color = cap.side === 'white' ? 'black' : 'white'
  const who = myColorKnown ? (claimer === myColor ? 'me' : 'opponent') : claimer
  return m.review.drawCap(who, cap.rule === 'fifty' ? 'fifty' : 'repetition')
}

/** Mainline plies whose value the server set; live stream values must not overwrite them (`mergeEvalPoints`). */
export function factPlies(facts: GameFacts | null | undefined): ReadonlySet<number> {
  const out = new Set<number>()
  if (facts?.final) out.add(facts.final.ply)
  for (const cap of drawCapsOf(facts)) {
    for (let ply = cap.ply; ply <= (cap.until ?? cap.ply); ply += 1) out.add(ply)
  }
  return out
}

type GameSides = Pick<GameSummary, 'my_color' | 'white' | 'black'>

export function isMyGame(game: Pick<GameSummary, 'my_color'>): boolean {
  return game.my_color === 'white' || game.my_color === 'black'
}

export function opponentOf(game: GameSides): GameSummary['white'] {
  return game.my_color === 'white' ? game.black : game.white
}

/** Result word + reason: from my view for my games, from White's otherwise. */
export function resultOf(game: Pick<GameSummary, 'my_color' | 'result' | 'termination'>): {
  mine: boolean
  text: string
  why: string
} {
  const mine = isMyGame(game)
  const text = mine ? formatResult(game.result) : formatWhiteResult(game.result)
  return { mine, text, why: terminationFor(game.result, game.termination, mine) }
}
