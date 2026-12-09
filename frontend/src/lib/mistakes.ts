/**
 * Finding "my mistakes": the inaccuracies or worse I played, from the judgement list.
 * The mover is the parity of the absolute ply (`ply + plyOffset`; odd = White). With no "my colour" the eval graph's
 * point-of-view colour (White) is used. On a variation, "where I am" is just after the nearest main-line ancestor.
 */

import { m } from '../i18n'
import type { Color, Judgement } from '../types'
import { displayLabelOf } from './palette'

/** Most severe first. `ok` and `best` are not mistakes. */
const MISTAKE_LABELS = ['blunder', 'mistake', 'inaccuracy'] as const
type MistakeLabel = (typeof MISTAKE_LABELS)[number]

export function isMistakeLabel(label: string | null | undefined): label is MistakeLabel {
  return (MISTAKE_LABELS as readonly string[]).includes(label ?? '')
}

export function moverOf(ply: number, plyOffset: number): Color {
  return (ply + plyOffset) % 2 === 1 ? 'white' : 'black'
}

export function isMoveBy(ply: number, plyOffset: number, side: Color): boolean {
  return moverOf(ply, plyOffset) === side
}

/** Plies of `side`'s moves judged inaccuracy or worse. Ascending. */
export function mistakePliesOf(judgements: readonly Judgement[], side: Color, plyOffset: number): number[] {
  return judgements
    .filter((j) => isMistakeLabel(j.label) && isMoveBy(j.ply, plyOffset, side))
    .map((j) => j.ply)
    .sort((a, b) => a - b)
}

/** Every label a judged move can show, best first (`displayLabelOf`: an ok theory move shows as `book`). */
export const MOVE_LABELS = ['best', 'ok', 'book', 'inaccuracy', 'mistake', 'blunder'] as const
type MoveLabel = (typeof MOVE_LABELS)[number]

export type MoveCounts = Record<MoveLabel, number> & { total: number }

/**
 * `side`'s judged moves per shown label. The server never stores `best`: an `ok` move in the best-move set counts as
 * best (`in_best_set`, the same rule as the card; a row without it counts the engine's first move).
 */
export function moveCountsOf(judgements: readonly Judgement[], side: Color, plyOffset: number): MoveCounts {
  const out: MoveCounts = { best: 0, ok: 0, book: 0, inaccuracy: 0, mistake: 0, blunder: 0, total: 0 }
  for (const j of judgements) {
    if (!isMoveBy(j.ply, plyOffset, side)) continue
    const shown = displayLabelOf(j)
    const label = shown === 'ok' && (j.in_best_set ?? j.played_rank === 1) ? 'best' : shown
    if (!(MOVE_LABELS as readonly string[]).includes(label ?? '')) continue
    out[label as MoveLabel] += 1
    out.total += 1
  }
  return out
}

/** The nearest mistake ply in direction `dir`, or null. `position` is the main-line ply, or branch ply + 0.5 on a variation. */
export function neighbourMistake(plies: readonly number[], position: number, dir: 1 | -1): number | null {
  if (dir > 0) {
    for (const ply of plies) if (ply > position) return ply
    return null
  }
  for (let i = plies.length - 1; i >= 0; i -= 1) if (plies[i] < position) return plies[i]
  return null
}

/** "my"/"opponent's" for my game, otherwise the point-of-view colour ("White's"). */
export function sideWords(known: boolean, side: Color): { mine: string; theirs: string } {
  const owner = m.review.owner
  if (known) return { mine: owner.me, theirs: owner.opponent }
  return side === 'white' ? { mine: owner.white, theirs: owner.black } : { mine: owner.black, theirs: owner.white }
}

/** ply -> judgement; a `find` per move is slow on long games. */
export function judgementsByPly(judgements: readonly Judgement[]): Map<number, Judgement> {
  const map = new Map<number, Judgement>()
  for (const j of judgements) map.set(j.ply, j)
  return map
}

/** Badge text for a move the point-of-view side did not play ("opponent's move"); undefined for my own. */
export function theirsMove(ply: number, plyOffset: number, side: Color, known: boolean): string | undefined {
  return isMoveBy(ply, plyOffset, side) ? undefined : m.review.theirMove(sideWords(known, side).theirs)
}
