/** Fact lines of a fact sheet (`render_fact_lines()` in `locales/<lang>/render.py`), their kinds, and pointing at them. */

import type { SceneMotif, ScenePositional } from '@/board/viz'

import { m } from '../../i18n'
import { uciSquares } from '../../lib/chess'
import { formatScore } from '../../lib/format'
import { recommendedOf } from '../../lib/judgement'
import { judgementStyleOf } from '../../lib/palette'
import type { Color, FactSheet, San, Sq, Uci } from '../../types'

/** One line of `render_fact_lines()`, carried as `fact_lines` in the fact-sheet response (else `fallbackLines()`). */
export type FactLine = {
  kind: string
  text: string
  squares: Sq[]
  moves: { san: San; uci: Uci; role: string }[]
  /** Tactic lines only (`motif`, `motif_missed`). */
  motif?: FactLineMotif
  /** Weakness/key-square lines only (`positional`). */
  positional?: FactLinePositional
}

/** The `positional` field of a weakness/key-square line (`card.select.positional_line_plans`). */
export type FactLinePositional = {
  key: string
  owner: 'me' | 'opponent'
  /** From the viewer's side; sets the glyph and the board-mark colour. */
  favours: 'me' | 'opponent'
  tag: string
  semantic: string
  basis: string | null
  marks: { square: Sq; mark: string; part?: 'pawn' | 'path' }[]
}

/** The `motif` field of a tactic line (`card.select.motif_line_plans`). */
export type FactLineMotif = {
  which: 'refutation' | 'missed'
  key: string
  name: string
  semantic: string
  base: 'after' | 'before'
  pre_uci: Uci[]
  move_uci: Uci | null
  move_san: San | null
  piece_square: Sq | null
  target_squares: Sq[]
}

export type FactHover = {
  /** Line kind; for `plan` the board draws the path as a polyline. */
  kind?: string
  squares: Sq[]
  moves: { san: San; uci: Uci; role: string }[]
  /** Tactic lines: the board goes to that scene. */
  motif?: SceneMotif | null
  /** Weakness/key-square lines: the board draws only that item's marks on the post-move board. */
  positional?: ScenePositional | null
} | null

/** Backend tactic payload → board scene input. */
function sceneMotifOf(motif: FactLineMotif | undefined): SceneMotif | null {
  if (!motif) return null
  return {
    base: motif.base,
    pre: motif.pre_uci ?? [],
    move: motif.move_uci ?? null,
    san: motif.move_san ?? null,
    semantic: motif.semantic,
    nameKo: motif.name,
    piece: motif.piece_square ?? null,
    targets: motif.target_squares ?? [],
  }
}

/** Whether the viewer played this move (`my_color` is the mover, so it cannot decide "my/opponent"). True when missing. */
export function moverIsViewerOf(sheet: FactSheet | null | undefined): boolean {
  return sheet?.context?.mover_is_viewer !== false
}

/** A side for the card's side-worded labels: 'me' or 'opponent', or its colour when the game's owner is unknown (the
 * backend's fact lines say "White"/"Black" then too). `mover`: the side that played the move, else the side replying. */
export function sideOf(
  sheet: FactSheet | null | undefined,
  myColorKnown: boolean,
  mover: boolean,
): 'me' | 'opponent' | Color {
  const mine = moverIsViewerOf(sheet) === mover
  if (myColorKnown) return mine ? 'me' : 'opponent'
  // With the owner unknown the viewer is White, so the viewer's side is White.
  return mine ? 'white' : 'black'
}

/** Minimal fallback when the backend carried no `fact_lines`, so the panel is never empty. Scores are the mover's. */
export function fallbackLines(sheet: FactSheet): FactLine[] {
  const lines: FactLine[] = []
  const judgement = sheet.engine?.judgement ?? null
  const played = sheet.engine?.played ?? null
  const best = recommendedOf(sheet.engine)
  const mine = moverIsViewerOf(sheet)
  const say = m.review.facts.fallback

  if (played) {
    const style = judgementStyleOf(judgement)
    const playedSq = uciSquares(played.uci)
    lines.push({
      kind: 'judgement',
      text: judgement
        ? say.judged(mine, played.san, style.name, formatScore(played.score, played.mate))
        : say.unjudged(mine, played.san),
      squares: playedSq ? [playedSq.from, playedSq.to] : [],
      moves: [{ san: played.san, uci: played.uci, role: 'played' }],
    })
  }
  if (best) {
    const bestSq = uciSquares(best.uci)
    lines.push({
      kind: 'best',
      text: say.best(mine, best.san, formatScore(best.score, best.mate)),
      squares: bestSq ? [bestSq.from, bestSq.to] : [],
      moves: [{ san: best.san, uci: best.uci, role: 'best' }],
    })
  }
  const threat = sheet.threats?.before_my_move
  if (threat && threat.opp_best_if_null?.length) {
    lines.push({
      kind: 'threat',
      text: say.threat(mine, threat.opp_best_if_null.join(' ')),
      squares: threat.targets ?? [],
      moves: [],
    })
  }
  for (const h of sheet.tactics?.hanging ?? []) {
    lines.push({ kind: 'hanging', text: say.hanging(h.square), squares: [h.square], moves: [] })
  }
  return lines
}

/** Judgements whose refutation line is called a "refutation"; otherwise it is just the best reply. */
export const BAD_LABELS = new Set(['inaccuracy', 'mistake', 'blunder'])

/** Lines the card shows itself; left out of the "details" list. */
export const CARD_KINDS = new Set(['why', 'honesty', 'judgement', 'motif', 'motif_missed', 'positional'])

/** Cap on numbered notes (tactics + weaknesses + evidence). */
export const MAX_NOTES = 4

/** Detail kinds that back up the "why" with squares, in priority order; they become notes while `MAX_NOTES` has room. */
const EVIDENCE_KINDS = ['mate_threat', 'threat_after', 'threat_allowed', 'threat', 'hanging', 'pin']

export function evidenceLines(lines: FactLine[], room: number): FactLine[] {
  if (room <= 0) return []
  const rank = (line: FactLine) => EVIDENCE_KINDS.indexOf(line.kind)
  return lines
    .filter((line) => rank(line) >= 0 && line.squares.length > 0)
    .sort((a, b) => rank(a) - rank(b))
    .slice(0, room)
}

/** Hover/focus handlers that show the line's squares and moves on the board; none when it has neither. */
export function hoverProps(line: FactLine, onHover?: (hover: FactHover) => void) {
  const hoverable = line.squares.length > 0 || line.moves.length > 0
  if (!hoverable || !onHover) return { hoverable, props: {} }
  const show = () =>
    onHover({
      kind: line.kind,
      squares: line.squares,
      moves: line.moves,
      motif: sceneMotifOf(line.motif),
      positional: line.positional
        ? { key: line.positional.key, favours: line.positional.favours, marks: line.positional.marks }
        : null,
    })
  const hide = () => onHover(null)
  return {
    hoverable,
    props: { onMouseEnter: show, onMouseLeave: hide, onFocus: show, onBlur: hide, tabIndex: 0 },
  }
}

/** Footnotes: rows numbered 1..n, repeated after the "why" sentence; pointing at either lights both. */
export type Notes = {
  /** Number of the row being pointed at. */
  active: number | null
  setActive: (n: number | null) => void
  /** Prefix for row ids (`aria-describedby` targets). */
  idBase: string
}

/** `hoverProps` plus lighting footnote `n`. A row without squares still lights its number. */
export function noteProps(line: FactLine, n: number, notes: Notes, onHover?: (hover: FactHover) => void) {
  const { hoverable, props } = hoverProps(line, onHover)
  const base = props as Partial<Record<'onMouseEnter' | 'onMouseLeave' | 'onFocus' | 'onBlur', () => void>>
  const on = () => {
    base.onMouseEnter?.()
    notes.setActive(n)
  }
  const off = () => {
    base.onMouseLeave?.()
    notes.setActive(null)
  }
  return {
    hoverable,
    active: notes.active === n,
    props: { ...props, onMouseEnter: on, onMouseLeave: off, onFocus: on, onBlur: off },
  }
}
